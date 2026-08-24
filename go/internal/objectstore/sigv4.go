// Package objectstore talks to the S3-compatible bucket (Cloudflare R2 in
// production, MinIO locally) that holds uploads and results.
//
// The AWS Signature Version 4 implementation here is deliberate rather than a
// dependency. The control plane needs six operations — head, create/complete/
// abort a multipart upload, list its parts, and sign URLs the browser uses
// directly — and the AWS SDK brings roughly fifteen modules to provide them.
// SigV4 is a short, fully specified algorithm, it fails loudly and
// unambiguously when it is wrong ("SignatureDoesNotMatch", never silent
// corruption), and the signer is pinned byte-for-byte against botocore's own
// output so "wrong" is caught in CI rather than in production. The same
// reasoning that produced internal/authcrypto applies.
package objectstore

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"sort"
	"strconv"
	"strings"
	"time"
)

// Credentials are the bucket's access key pair. Held as values and never
// logged; the secret only ever leaves this package as an HMAC.
type Credentials struct {
	AccessKeyID     string
	SecretAccessKey string
}

// Signer produces SigV4 signatures for one region and credential pair.
type Signer struct {
	creds  Credentials
	region string
}

// Constants from the SigV4 spec. The service is always "s3" — R2 and MinIO
// both sign as S3, which is what makes one implementation serve both.
const (
	algorithm       = "AWS4-HMAC-SHA256"
	service         = "s3"
	terminator      = "aws4_request"
	amzDateFormat   = "20060102T150405Z"
	scopeDateFormat = "20060102"

	// UnsignedPayload is what a presigned URL commits to instead of a body
	// hash: the server signs the URL without knowing what the browser will
	// send through it. EmptyPayload is sha256 of no bytes, for requests that
	// genuinely have none.
	UnsignedPayload = "UNSIGNED-PAYLOAD"
	EmptyPayload    = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"

	// maxPresignExpiry is the SigV4 ceiling — seven days.
	maxPresignExpiry = 7 * 24 * time.Hour
)

// ErrPresignExpiry marks a lifetime outside what SigV4 permits.
var ErrPresignExpiry = errors.New("objectstore: presigned URL lifetime must be between 1s and 7 days")

func NewSigner(creds Credentials, region string) *Signer {
	if region == "" {
		// R2 accepts and expects "auto"; it still has to appear in the scope.
		region = "auto"
	}
	return &Signer{creds: creds, region: region}
}

// SignHeaders signs a request in place, the way a server-to-server call is
// signed: the credential goes in an Authorization header and the body is
// hashed.
//
// payloadHash must be the hex sha256 of the body that will actually be sent.
// S3 requires it in x-amz-content-sha256 as well as in the canonical request,
// which is what stops a signed request from having its body swapped.
func (s *Signer) SignHeaders(req *http.Request, payloadHash string, now time.Time) error {
	now = now.UTC()
	amzDate := now.Format(amzDateFormat)

	req.Header.Set("X-Amz-Date", amzDate)
	req.Header.Set("X-Amz-Content-Sha256", payloadHash)
	// Host travels in the request line, not the header map, so it has to be
	// put back for canonicalisation — and it is always a signed header.
	if req.Host == "" {
		req.Host = req.URL.Host
	}

	signedHeaders, canonicalHeaders := canonicalizeHeaders(req)
	canonicalRequest := buildCanonicalRequest(
		req.Method, req.URL, canonicalHeaders, signedHeaders, payloadHash)

	scope := credentialScope(now, s.region)
	signature := s.sign(canonicalRequest, scope, amzDate)

	req.Header.Set("Authorization", fmt.Sprintf(
		"%s Credential=%s/%s, SignedHeaders=%s, Signature=%s",
		algorithm, s.creds.AccessKeyID, scope, signedHeaders, signature))
	return nil
}

// Presign returns a URL that carries its own authorisation in the query
// string, for a browser to use directly.
//
// The point of these is that large uploads never pass through the API: the
// browser PUTs each part straight to the bucket. Only `host` is signed, so the
// browser is free to add whatever else it likes — and the URL is scoped to one
// method, one key and one expiry, which is what keeps that safe.
func (s *Signer) Presign(req *http.Request, expires time.Duration, now time.Time) (string, error) {
	if expires <= 0 || expires > maxPresignExpiry {
		return "", ErrPresignExpiry
	}
	now = now.UTC()
	amzDate := now.Format(amzDateFormat)
	scope := credentialScope(now, s.region)

	if req.Host == "" {
		req.Host = req.URL.Host
	}
	// Only host: everything else would have to be reproduced exactly by the
	// browser, and it cannot be made to.
	const signedHeaders = "host"
	canonicalHeaders := "host:" + hostHeader(req) + "\n"

	query := req.URL.Query()
	query.Set("X-Amz-Algorithm", algorithm)
	query.Set("X-Amz-Credential", s.creds.AccessKeyID+"/"+scope)
	query.Set("X-Amz-Date", amzDate)
	query.Set("X-Amz-Expires", strconv.Itoa(int(expires.Seconds())))
	query.Set("X-Amz-SignedHeaders", signedHeaders)

	signing := *req.URL
	signing.RawQuery = canonicalQuery(query)
	canonicalRequest := buildCanonicalRequest(
		req.Method, &signing, canonicalHeaders, signedHeaders, UnsignedPayload)

	signature := s.sign(canonicalRequest, scope, amzDate)

	// Appended last and never part of what was signed.
	return signing.String() + "&X-Amz-Signature=" + signature, nil
}

// sign turns a canonical request into the final hex signature.
func (s *Signer) sign(canonicalRequest, scope, amzDate string) string {
	stringToSign := strings.Join([]string{
		algorithm,
		amzDate,
		scope,
		hashHex([]byte(canonicalRequest)),
	}, "\n")

	// The derived key chain: the secret never signs anything directly, so a
	// leaked signature cannot be replayed outside its date, region or service.
	key := hmacSHA256([]byte("AWS4"+s.creds.SecretAccessKey), scope[:8])
	for _, part := range []string{s.region, service, terminator} {
		key = hmacSHA256(key, part)
	}
	return hex.EncodeToString(hmacSHA256(key, stringToSign))
}

func buildCanonicalRequest(method string, target *url.URL, canonicalHeaders, signedHeaders, payloadHash string) string {
	return strings.Join([]string{
		method,
		canonicalPath(target.EscapedPath()),
		target.RawQuery,
		canonicalHeaders,
		signedHeaders,
		payloadHash,
	}, "\n")
}

func credentialScope(now time.Time, region string) string {
	return strings.Join([]string{
		now.Format(scopeDateFormat), region, service, terminator,
	}, "/")
}

// canonicalizeHeaders returns the signed-header list and the canonical block.
//
// Every header on the request is signed, not a chosen subset: anything left
// out could be changed in flight without invalidating the signature.
func canonicalizeHeaders(req *http.Request) (string, string) {
	names := make([]string, 0, len(req.Header)+1)
	values := make(map[string]string, len(req.Header)+1)

	names = append(names, "host")
	values["host"] = hostHeader(req)

	for name, headerValues := range req.Header {
		lower := strings.ToLower(name)
		if lower == "authorization" || lower == "host" {
			continue
		}
		names = append(names, lower)
		trimmed := make([]string, len(headerValues))
		for i, value := range headerValues {
			trimmed[i] = trimHeaderValue(value)
		}
		values[lower] = strings.Join(trimmed, ",")
	}
	sort.Strings(names)

	var block strings.Builder
	for _, name := range names {
		block.WriteString(name)
		block.WriteByte(':')
		block.WriteString(values[name])
		block.WriteByte('\n')
	}
	return strings.Join(names, ";"), block.String()
}

// hostHeader is what goes in the canonical `host` line. The default port for
// the scheme is omitted, because a client that reaches the same endpoint
// without writing the port would otherwise compute a different signature.
func hostHeader(req *http.Request) string {
	host := req.Host
	if host == "" {
		host = req.URL.Host
	}
	if req.URL.Scheme == "https" {
		host = strings.TrimSuffix(host, ":443")
	}
	if req.URL.Scheme == "http" {
		host = strings.TrimSuffix(host, ":80")
	}
	return host
}

// trimHeaderValue strips surrounding space and collapses runs of internal
// whitespace to one, as the spec requires.
func trimHeaderValue(value string) string {
	return strings.Join(strings.Fields(value), " ")
}

// canonicalPath normalises the already-escaped path.
//
// S3 is the exception among AWS services: it signs the path *singly* encoded,
// where everything else double-encodes. Go's EscapedPath leaves some
// characters S3 expects encoded — and encodes some it does not — so the path
// is re-encoded from the decoded form to get exactly the spec's rules.
func canonicalPath(escaped string) string {
	if escaped == "" {
		return "/"
	}
	decoded, err := url.PathUnescape(escaped)
	if err != nil {
		// Not decodable means not something this code produced; sign it as-is
		// rather than guessing.
		return escaped
	}
	return uriEncode(decoded, false)
}

// canonicalQuery renders query parameters the way the canonical request wants
// them: sorted by encoded name then encoded value, with SigV4's encoding rules
// rather than Go's (which writes a space as "+").
func canonicalQuery(query url.Values) string {
	type pair struct{ name, value string }
	pairs := make([]pair, 0, len(query))
	for name, values := range query {
		for _, value := range values {
			pairs = append(pairs, pair{uriEncode(name, true), uriEncode(value, true)})
		}
	}
	sort.Slice(pairs, func(i, j int) bool {
		if pairs[i].name != pairs[j].name {
			return pairs[i].name < pairs[j].name
		}
		return pairs[i].value < pairs[j].value
	})

	parts := make([]string, len(pairs))
	for i, p := range pairs {
		// A valueless parameter still signs as "name=".
		parts[i] = p.name + "=" + p.value
	}
	return strings.Join(parts, "&")
}

// uriEncode implements the spec's UriEncode(): percent-encode every byte
// except the unreserved set, with uppercase hex, and optionally leave "/"
// alone (paths keep their separators, query components do not).
//
// Not url.QueryEscape, which writes a space as "+" and would produce a
// different signature for any key containing one.
func uriEncode(value string, encodeSlash bool) string {
	var out strings.Builder
	out.Grow(len(value))
	for i := range len(value) {
		c := value[i]
		switch {
		case c >= 'A' && c <= 'Z', c >= 'a' && c <= 'z', c >= '0' && c <= '9',
			c == '-', c == '_', c == '.', c == '~':
			out.WriteByte(c)
		case c == '/' && !encodeSlash:
			out.WriteByte('/')
		default:
			out.WriteByte('%')
			out.WriteByte(upperHex[c>>4])
			out.WriteByte(upperHex[c&0x0f])
		}
	}
	return out.String()
}

const upperHex = "0123456789ABCDEF"

func hmacSHA256(key []byte, data string) []byte {
	mac := hmac.New(sha256.New, key)
	mac.Write([]byte(data))
	return mac.Sum(nil)
}

func hashHex(data []byte) string {
	sum := sha256.Sum256(data)
	return hex.EncodeToString(sum[:])
}
