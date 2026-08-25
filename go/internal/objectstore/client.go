package objectstore

import (
	"bytes"
	"context"
	"encoding/xml"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"path"
	"sort"
	"strconv"
	"strings"
	"time"
)

// Config mirrors engine/config.py::R2Settings, so one set of environment
// variables configures both stacks against the same bucket.
type Config struct {
	Endpoint        string // R2_ENDPOINT_URL
	Bucket          string // R2_BUCKET
	AccessKeyID     string // R2_ACCESS_KEY_ID
	SecretAccessKey string // R2_SECRET_ACCESS_KEY
	Region          string // R2_REGION, "auto" for R2

	// PublicEndpoint is where a *browser* reaches the bucket, when that is not
	// where this process reaches it. Empty means they are the same, which is
	// the production case: R2 has one public address and both the API and the
	// client use it.
	//
	// It exists for the local stack, where the bucket is a MinIO container on
	// the compose network and is deliberately not published — the API talks to
	// it as `local-object-store:9000`, a name no browser can resolve. Every
	// presigned URL is handed to a browser, so signing them against a name
	// only the API can reach makes the direct-upload and redirect-download
	// paths impossible to exercise from the real UI.
	//
	// This changes what is signed, not just where the request goes: SigV4
	// covers the Host header, so the host in the signed URL is the host the
	// bucket must see. Whatever serves this address has to forward the Host
	// through unchanged.
	PublicEndpoint string // R2_PUBLIC_ENDPOINT_URL
}

// Client performs the bucket operations the control plane needs.
//
// Path-style addressing (endpoint/bucket/key) rather than virtual-host: it is
// what R2 documents, what MinIO serves locally, and what boto3 already uses
// against a custom endpoint_url — so a key signed here resolves to the same
// object the Python side wrote.
type Client struct {
	endpoint *url.URL
	// Used only for presigning; equal to endpoint unless PublicEndpoint is set.
	publicEndpoint *url.URL
	bucket         string
	signer         *Signer
	http           *http.Client
	now            func() time.Time
}

// ObjectMetadata mirrors the Python dataclass of the same name.
type ObjectMetadata struct {
	Key  string
	Size int64
	ETag string
}

// Part is one piece of a multipart upload.
type Part struct {
	PartNumber int
	ETag       string
	Size       int64
}

var (
	// ErrInvalidKey marks a key that fails the path-escape guard.
	ErrInvalidKey = errors.New("objectstore: unsafe object key")
	// ErrNotFound means the object is not there. Distinguished so a caller can
	// answer 404 rather than 500.
	ErrNotFound = errors.New("objectstore: object not found")
)

// requestTimeout bounds a single call to the bucket. Generous, because
// CompleteMultipartUpload can legitimately take tens of seconds while S3
// assembles a large object, but bounded so a hung bucket cannot pin a request
// goroutine indefinitely.
const requestTimeout = 60 * time.Second

func New(cfg Config) (*Client, error) {
	if strings.TrimSpace(cfg.Bucket) == "" {
		return nil, errors.New("objectstore: bucket is required")
	}
	if cfg.AccessKeyID == "" || cfg.SecretAccessKey == "" {
		return nil, errors.New("objectstore: credentials are required")
	}
	endpoint, err := url.Parse(strings.TrimSuffix(cfg.Endpoint, "/"))
	if err != nil || endpoint.Host == "" {
		return nil, fmt.Errorf("objectstore: invalid endpoint %q", cfg.Endpoint)
	}

	// Validated rather than silently ignored: a typo here produces signed URLs
	// that fail in the browser only, which is the hardest place to debug them.
	publicEndpoint := endpoint
	if trimmed := strings.TrimSuffix(strings.TrimSpace(cfg.PublicEndpoint), "/"); trimmed != "" {
		parsed, err := url.Parse(trimmed)
		if err != nil || parsed.Host == "" {
			return nil, fmt.Errorf("objectstore: invalid public endpoint %q", cfg.PublicEndpoint)
		}
		publicEndpoint = parsed
	}

	return &Client{
		endpoint:       endpoint,
		publicEndpoint: publicEndpoint,
		bucket:         cfg.Bucket,
		signer: NewSigner(Credentials{
			AccessKeyID:     cfg.AccessKeyID,
			SecretAccessKey: cfg.SecretAccessKey,
		}, cfg.Region),
		http: &http.Client{Timeout: requestTimeout},
		now:  func() time.Time { return time.Now().UTC() },
	}, nil
}

// ValidateKey ports engine/storage/object_store.py::_validate_key.
//
// The guard matters because keys are assembled from user-controlled pieces
// (an owner id, a job id, a filename). A key containing ".." would let one
// user's upload land on, or read, another's object.
func ValidateKey(key string) error {
	if key == "" || strings.HasPrefix(key, "/") || strings.Contains(key, "//") {
		return fmt.Errorf("%w: must be a non-empty relative path", ErrInvalidKey)
	}
	for _, segment := range strings.Split(key, "/") {
		switch segment {
		case "", ".", "..":
			return fmt.Errorf("%w: unsafe path segment", ErrInvalidKey)
		}
	}
	// A backslash is not a separator here, but an object store that later
	// normalises one would reopen the traversal this guard closes.
	if strings.Contains(key, "\\") {
		return fmt.Errorf("%w: unsafe path segment", ErrInvalidKey)
	}
	return nil
}

// objectURL builds the request URL for a key. Each path segment is escaped so
// a key containing a space or a "+" addresses the object it names.
func (c *Client) objectURL(key string) *url.URL {
	return c.objectURLAt(c.endpoint, key)
}

// presignURL is objectURL against the address a browser uses. Every presigned
// URL goes through here, because the host it is built with is the host the
// signature commits to.
func (c *Client) presignURL(key string) *url.URL {
	return c.objectURLAt(c.publicEndpoint, key)
}

func (c *Client) objectURLAt(endpoint *url.URL, key string) *url.URL {
	target := *endpoint
	// Joined against "/" so the path is always absolute: an endpoint with no
	// path of its own would otherwise produce "bucket/key", and the canonical
	// request would be signed without its leading slash — which reads as a
	// valid URL and fails only as SignatureDoesNotMatch.
	full := path.Join("/", endpoint.Path, c.bucket, key)

	target.Path = full
	// RawPath carries the escaped form, which is what String() emits. Set
	// explicitly to SigV4's encoding rather than left for net/url to derive:
	// Go leaves "+", "=" and "&" literal in a path because they are legal
	// there, but a URL handed to a browser with a bare "&" in its path invites
	// an intermediary to mangle it. botocore percent-encodes them, and the
	// signature already commits to that form.
	target.RawPath = uriEncode(full, false)
	target.RawQuery = ""
	return &target
}

// --- presigning -----------------------------------------------------------

// PresignUploadPart returns a URL the browser PUTs one part to.
//
// The upload never touches the API: that is what lets the Fly instance stay
// small and stateless while a multi-gigabyte video is uploaded.
func (c *Client) PresignUploadPart(key, uploadID string, partNumber int, expires time.Duration) (string, error) {
	if err := ValidateKey(key); err != nil {
		return "", err
	}
	if partNumber < 1 || partNumber > 10000 {
		return "", errors.New("objectstore: part number must be between 1 and 10000")
	}
	if uploadID == "" {
		return "", errors.New("objectstore: upload id is required")
	}

	target := c.presignURL(key)
	query := url.Values{}
	query.Set("partNumber", strconv.Itoa(partNumber))
	query.Set("uploadId", uploadID)
	target.RawQuery = query.Encode()

	req := &http.Request{Method: http.MethodPut, URL: target, Host: target.Host}
	return c.signer.Presign(req, expires, c.now())
}

// PresignGet returns a URL for downloading an object directly, used by the
// export and stream routes so result media does not proxy through the API.
func (c *Client) PresignGet(key string, expires time.Duration) (string, error) {
	return c.PresignGetAs(key, expires, "", "")
}

// PresignGetAs is PresignGet with the response headers the bucket should send.
//
// S3 lets a signed GET override Content-Type and Content-Disposition through
// query parameters, which is the only way a *redirect* can still produce a
// download with the right filename — the API never sees the response, so it
// cannot set the header itself. They are part of what is signed, so a client
// cannot rename someone else's file by editing the URL.
func (c *Client) PresignGetAs(key string, expires time.Duration, contentType, disposition string) (string, error) {
	if err := ValidateKey(key); err != nil {
		return "", err
	}
	target := c.presignURL(key)

	query := url.Values{}
	if contentType != "" {
		query.Set("response-content-type", contentType)
	}
	if disposition != "" {
		query.Set("response-content-disposition", disposition)
	}
	target.RawQuery = query.Encode()

	req := &http.Request{Method: http.MethodGet, URL: target, Host: target.Host}
	return c.signer.Presign(req, expires, c.now())
}

// --- multipart ------------------------------------------------------------

type createMultipartResult struct {
	UploadID string `xml:"UploadId"`
}

// CreateMultipart opens a multipart upload and returns its id.
func (c *Client) CreateMultipart(ctx context.Context, key, contentType string) (string, error) {
	if err := ValidateKey(key); err != nil {
		return "", err
	}
	if contentType == "" {
		contentType = "application/octet-stream"
	}

	target := c.objectURL(key)
	target.RawQuery = "uploads="

	header := http.Header{"Content-Type": []string{contentType}}
	body, err := c.do(ctx, http.MethodPost, target, header, nil)
	if err != nil {
		return "", err
	}

	var result createMultipartResult
	if err := xml.Unmarshal(body, &result); err != nil {
		return "", fmt.Errorf("objectstore: create multipart response: %w", err)
	}
	if strings.TrimSpace(result.UploadID) == "" {
		return "", errors.New("objectstore: bucket did not return a multipart upload id")
	}
	return result.UploadID, nil
}

type completeMultipartRequest struct {
	XMLName xml.Name            `xml:"CompleteMultipartUpload"`
	Parts   []completeMultipart `xml:"Part"`
}

type completeMultipart struct {
	PartNumber int    `xml:"PartNumber"`
	ETag       string `xml:"ETag"`
}

// CompleteMultipart assembles the uploaded parts into one object.
//
// Normalisation matches the Python implementation exactly — parts sorted, tags
// unquoted, duplicates refused — because the two stacks complete uploads
// against the same bucket and S3 rejects a list that is out of order.
func (c *Client) CompleteMultipart(ctx context.Context, key, uploadID string, parts []Part) (*ObjectMetadata, error) {
	if err := ValidateKey(key); err != nil {
		return nil, err
	}
	if len(parts) == 0 {
		return nil, errors.New("objectstore: multipart completion requires at least one part")
	}

	seen := make(map[int]bool, len(parts))
	normalized := make([]completeMultipart, 0, len(parts))
	for _, part := range parts {
		if part.PartNumber < 1 || part.PartNumber > 10000 {
			return nil, errors.New("objectstore: part number must be between 1 and 10000")
		}
		if seen[part.PartNumber] {
			return nil, errors.New("objectstore: multipart completion contains a duplicate part number")
		}
		etag := strings.Trim(strings.TrimSpace(part.ETag), `"`)
		if etag == "" {
			return nil, errors.New("objectstore: multipart ETag cannot be empty")
		}
		seen[part.PartNumber] = true
		normalized = append(normalized, completeMultipart{PartNumber: part.PartNumber, ETag: etag})
	}
	sort.Slice(normalized, func(i, j int) bool {
		return normalized[i].PartNumber < normalized[j].PartNumber
	})

	payload, err := xml.Marshal(completeMultipartRequest{Parts: normalized})
	if err != nil {
		return nil, err
	}

	target := c.objectURL(key)
	target.RawQuery = "uploadId=" + url.QueryEscape(uploadID)

	header := http.Header{"Content-Type": []string{"application/xml"}}
	if _, err := c.do(ctx, http.MethodPost, target, header, payload); err != nil {
		return nil, err
	}

	metadata, err := c.Head(ctx, key)
	if err != nil {
		return nil, err
	}
	if metadata == nil {
		return nil, errors.New("objectstore: multipart completed but the object is not readable")
	}
	return metadata, nil
}

// AbortMultipart discards an unfinished upload and its parts, so an abandoned
// one does not keep being billed for storage.
func (c *Client) AbortMultipart(ctx context.Context, key, uploadID string) error {
	if err := ValidateKey(key); err != nil {
		return err
	}
	target := c.objectURL(key)
	target.RawQuery = "uploadId=" + url.QueryEscape(uploadID)

	_, err := c.do(ctx, http.MethodDelete, target, nil, nil)
	if errors.Is(err, ErrNotFound) {
		// Already gone: aborting twice is not a failure.
		return nil
	}
	return err
}

type listPartsResult struct {
	IsTruncated          bool `xml:"IsTruncated"`
	NextPartNumberMarker int  `xml:"NextPartNumberMarker"`
	Parts                []struct {
		PartNumber int    `xml:"PartNumber"`
		ETag       string `xml:"ETag"`
		Size       int64  `xml:"Size"`
	} `xml:"Part"`
}

// ListParts reports which parts the bucket has actually received, which is how
// a resumed upload learns what it still owes.
func (c *Client) ListParts(ctx context.Context, key, uploadID string) ([]Part, error) {
	if err := ValidateKey(key); err != nil {
		return nil, err
	}

	var parts []Part
	marker := 0
	for {
		target := c.objectURL(key)
		query := url.Values{}
		query.Set("uploadId", uploadID)
		if marker > 0 {
			query.Set("part-number-marker", strconv.Itoa(marker))
		}
		target.RawQuery = query.Encode()

		body, err := c.do(ctx, http.MethodGet, target, nil, nil)
		if err != nil {
			return nil, err
		}
		var result listPartsResult
		if err := xml.Unmarshal(body, &result); err != nil {
			return nil, fmt.Errorf("objectstore: list parts response: %w", err)
		}
		for _, part := range result.Parts {
			parts = append(parts, Part{
				PartNumber: part.PartNumber,
				ETag:       strings.Trim(part.ETag, `"`),
				Size:       part.Size,
			})
		}
		if !result.IsTruncated {
			break
		}
		if result.NextPartNumberMarker <= marker {
			// Without a marker that advances, following the pagination would
			// loop forever.
			return nil, errors.New("objectstore: part listing was truncated without a usable continuation marker")
		}
		marker = result.NextPartNumberMarker
	}

	sort.Slice(parts, func(i, j int) bool { return parts[i].PartNumber < parts[j].PartNumber })
	return parts, nil
}

// --- plain objects --------------------------------------------------------

// Head returns an object's metadata, or nil when it does not exist.
//
// Absence is a nil result rather than an error, matching the Python store: the
// callers all ask "is it there?" and a sentinel error would make every one of
// them unwrap it.
func (c *Client) Head(ctx context.Context, key string) (*ObjectMetadata, error) {
	if err := ValidateKey(key); err != nil {
		return nil, err
	}
	target := c.objectURL(key)

	req, err := c.newRequest(ctx, http.MethodHead, target, nil, nil)
	if err != nil {
		return nil, err
	}
	res, err := c.http.Do(req)
	if err != nil {
		return nil, fmt.Errorf("objectstore: head %s: %w", key, err)
	}
	defer drain(res)

	if res.StatusCode == http.StatusNotFound {
		return nil, nil
	}
	if res.StatusCode >= 300 {
		// A HEAD carries no body to read a code out of, so the status is all
		// there is to report.
		return nil, fmt.Errorf("objectstore: head %s: unexpected status %s", key, res.Status)
	}

	size, err := strconv.ParseInt(res.Header.Get("Content-Length"), 10, 64)
	if err != nil {
		return nil, fmt.Errorf("objectstore: head %s: unreadable Content-Length", key)
	}
	return &ObjectMetadata{
		Key:  key,
		Size: size,
		ETag: strings.Trim(res.Header.Get("ETag"), `"`),
	}, nil
}

// Delete removes an object, reporting whether one was there to remove.
func (c *Client) Delete(ctx context.Context, key string) (bool, error) {
	metadata, err := c.Head(ctx, key)
	if err != nil {
		return false, err
	}
	if metadata == nil {
		return false, nil
	}
	if _, err := c.do(ctx, http.MethodDelete, c.objectURL(key), nil, nil); err != nil {
		return false, err
	}
	return true, nil
}

// --- transport ------------------------------------------------------------

func (c *Client) newRequest(ctx context.Context, method string, target *url.URL, header http.Header, payload []byte) (*http.Request, error) {
	var body io.Reader
	if payload != nil {
		body = bytes.NewReader(payload)
	}
	req, err := http.NewRequestWithContext(ctx, method, target.String(), body)
	if err != nil {
		return nil, err
	}
	for name, values := range header {
		for _, value := range values {
			req.Header.Add(name, value)
		}
	}
	if payload != nil {
		req.ContentLength = int64(len(payload))
	}

	hash := EmptyPayload
	if payload != nil {
		hash = hashHex(payload)
	}
	if err := c.signer.SignHeaders(req, hash, c.now()); err != nil {
		return nil, err
	}
	return req, nil
}

// s3Error is the XML body S3 returns for a failure.
type s3Error struct {
	XMLName xml.Name `xml:"Error"`
	Code    string   `xml:"Code"`
	Message string   `xml:"Message"`
}

func (e *s3Error) Error() string {
	return fmt.Sprintf("objectstore: %s: %s", e.Code, e.Message)
}

// do performs a signed request and returns the body.
func (c *Client) do(ctx context.Context, method string, target *url.URL, header http.Header, payload []byte) ([]byte, error) {
	req, err := c.newRequest(ctx, method, target, header, payload)
	if err != nil {
		return nil, err
	}
	res, err := c.http.Do(req)
	if err != nil {
		return nil, fmt.Errorf("objectstore: %s %s: %w", method, target.Path, err)
	}
	defer res.Body.Close()

	// Bounded: an error body is small, and a listing is at most a few hundred
	// KiB. Reading unbounded would let a misbehaving endpoint exhaust memory.
	body, err := io.ReadAll(io.LimitReader(res.Body, 8<<20))
	if err != nil {
		return nil, fmt.Errorf("objectstore: %s %s: %w", method, target.Path, err)
	}

	if res.StatusCode == http.StatusNotFound {
		return nil, ErrNotFound
	}
	if res.StatusCode >= 300 {
		return nil, statusError(method, target, res.Status, body)
	}

	// CompleteMultipartUpload is the trap here: S3 answers 200 and *then*
	// streams whitespace while it assembles the object, and reports a failure
	// in the body rather than the status. Treating 200 as success would
	// silently record a completed upload that does not exist.
	if failure := parseS3Error(body); failure != nil {
		return nil, failure
	}
	return body, nil
}

func statusError(method string, target *url.URL, status string, body []byte) error {
	if failure := parseS3Error(body); failure != nil {
		return failure
	}
	return fmt.Errorf("objectstore: %s %s: %s", method, target.Path, status)
}

func parseS3Error(body []byte) error {
	if !bytes.Contains(body, []byte("<Error")) {
		return nil
	}
	var failure s3Error
	if err := xml.Unmarshal(body, &failure); err != nil || failure.Code == "" {
		return nil
	}
	return &failure
}

// drain releases a connection back to the pool. A HEAD has no body, but not
// closing it still leaks the connection.
func drain(res *http.Response) {
	_, _ = io.Copy(io.Discard, io.LimitReader(res.Body, 4<<10))
	_ = res.Body.Close()
}
