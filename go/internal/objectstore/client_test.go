package objectstore

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"testing"
	"time"
)

// Keys are assembled from user-controlled pieces — an owner id, a job id, a
// filename — so this guard is what stops one account's upload from landing on
// or reading another's object.
func TestValidateKey(t *testing.T) {
	valid := []string{
		"uploads/83da1ef5/source.mp4",
		"results/owner/job/attempt-1/output.mp4",
		"a",
		"with space/and (parens).png",
		"unicode/vídeo.mp4",
	}
	for _, key := range valid {
		if err := ValidateKey(key); err != nil {
			t.Errorf("rejected a legitimate key %q: %v", key, err)
		}
	}

	unsafe := []string{
		"",                         // empty
		"/leading/slash.mp4",       // absolute
		"double//slash.mp4",        // empty segment
		"..",                       // parent
		"../escape.mp4",            // traversal
		"uploads/../../etc/passwd", // traversal mid-key
		"uploads/./source.mp4",     // current-directory segment
		"trailing/",                // empty final segment
		"uploads\\..\\escape.mp4",  // backslash separator
	}
	for _, key := range unsafe {
		if err := ValidateKey(key); !errors.Is(err, ErrInvalidKey) {
			t.Errorf("accepted an unsafe key %q (err=%v)", key, err)
		}
	}
}

// Every entry point validates, not just the ones that reach the network — a
// presigned URL for "../" would be handed straight to a browser.
func TestEveryOperationValidatesTheKey(t *testing.T) {
	client := clientFor(t, load(t))
	ctx := context.Background()
	const unsafe = "../escape.mp4"

	if _, err := client.PresignGet(unsafe, time.Minute); !errors.Is(err, ErrInvalidKey) {
		t.Errorf("PresignGet: %v", err)
	}
	if _, err := client.PresignUploadPart(unsafe, "u", 1, time.Minute); !errors.Is(err, ErrInvalidKey) {
		t.Errorf("PresignUploadPart: %v", err)
	}
	if _, err := client.CreateMultipart(ctx, unsafe, ""); !errors.Is(err, ErrInvalidKey) {
		t.Errorf("CreateMultipart: %v", err)
	}
	if _, err := client.CompleteMultipart(ctx, unsafe, "u", []Part{{PartNumber: 1, ETag: "x"}}); !errors.Is(err, ErrInvalidKey) {
		t.Errorf("CompleteMultipart: %v", err)
	}
	if err := client.AbortMultipart(ctx, unsafe, "u"); !errors.Is(err, ErrInvalidKey) {
		t.Errorf("AbortMultipart: %v", err)
	}
	if _, err := client.ListParts(ctx, unsafe, "u"); !errors.Is(err, ErrInvalidKey) {
		t.Errorf("ListParts: %v", err)
	}
	if _, err := client.Head(ctx, unsafe); !errors.Is(err, ErrInvalidKey) {
		t.Errorf("Head: %v", err)
	}
}

// A path signed without its leading slash reads as a valid URL and fails only
// as SignatureDoesNotMatch against the bucket — found exactly that way.
func TestObjectURLIsAlwaysAbsolute(t *testing.T) {
	for _, endpoint := range []string{
		"http://local-object-store:9000",
		"http://local-object-store:9000/",
		"https://account.r2.cloudflarestorage.com",
	} {
		client, err := New(Config{
			Endpoint: endpoint, Bucket: "bucket",
			AccessKeyID: "a", SecretAccessKey: "s",
		})
		if err != nil {
			t.Fatalf("new client (%s): %v", endpoint, err)
		}
		target := client.objectURL("uploads/x/source.mp4")
		if !strings.HasPrefix(target.EscapedPath(), "/bucket/") {
			t.Errorf("%s: path is %q, want it to start with /bucket/", endpoint, target.EscapedPath())
		}
	}
}

func TestPresignExpiryBounds(t *testing.T) {
	client := clientFor(t, load(t))

	for _, expires := range []time.Duration{0, -time.Second, 8 * 24 * time.Hour} {
		if _, err := client.PresignGet("uploads/x.mp4", expires); !errors.Is(err, ErrPresignExpiry) {
			t.Errorf("accepted a %v lifetime: %v", expires, err)
		}
	}
	// The SigV4 ceiling itself is allowed.
	if _, err := client.PresignGet("uploads/x.mp4", 7*24*time.Hour); err != nil {
		t.Errorf("rejected the maximum lifetime: %v", err)
	}
}

func TestPresignUploadPartRejectsBadPartNumbers(t *testing.T) {
	client := clientFor(t, load(t))

	for _, number := range []int{0, -1, 10001} {
		if _, err := client.PresignUploadPart("uploads/x.mp4", "u", number, time.Minute); err == nil {
			t.Errorf("accepted part number %d", number)
		}
	}
	if _, err := client.PresignUploadPart("uploads/x.mp4", "", 1, time.Minute); err == nil {
		t.Error("accepted an empty upload id")
	}
}

// completeRecorder captures the body the client sends, so the normalisation
// can be asserted without a bucket.
type completeRecorder struct {
	body   string
	status int
	reply  string
}

func (r *completeRecorder) serve(t *testing.T) *Client {
	t.Helper()
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		if req.Method == http.MethodHead {
			w.Header().Set("Content-Length", "42")
			w.Header().Set("ETag", `"abc-2"`)
			w.WriteHeader(http.StatusOK)
			return
		}
		buf := make([]byte, 4096)
		n, _ := req.Body.Read(buf)
		r.body = string(buf[:n])
		status := r.status
		if status == 0 {
			status = http.StatusOK
		}
		w.WriteHeader(status)
		_, _ = w.Write([]byte(r.reply))
	}))
	t.Cleanup(server.Close)

	client, err := New(Config{
		Endpoint: server.URL, Bucket: "bucket",
		AccessKeyID: "a", SecretAccessKey: "s",
	})
	if err != nil {
		t.Fatalf("new client: %v", err)
	}
	return client
}

// S3 rejects a part list that is out of order, and the two stacks complete
// uploads against the same bucket, so the normalisation has to match Python's.
func TestCompleteMultipartNormalisesParts(t *testing.T) {
	recorder := &completeRecorder{}
	client := recorder.serve(t)

	_, err := client.CompleteMultipart(context.Background(), "uploads/x.mp4", "u", []Part{
		{PartNumber: 3, ETag: `"ccc"`},
		{PartNumber: 1, ETag: "aaa"},
		{PartNumber: 2, ETag: `  "bbb"  `},
	})
	if err != nil {
		t.Fatalf("complete: %v", err)
	}

	want := "<CompleteMultipartUpload>" +
		"<Part><PartNumber>1</PartNumber><ETag>aaa</ETag></Part>" +
		"<Part><PartNumber>2</PartNumber><ETag>bbb</ETag></Part>" +
		"<Part><PartNumber>3</PartNumber><ETag>ccc</ETag></Part>" +
		"</CompleteMultipartUpload>"
	if recorder.body != want {
		t.Errorf("body\n got  %s\n want %s", recorder.body, want)
	}
}

func TestCompleteMultipartRejectsBadPartLists(t *testing.T) {
	client := clientFor(t, load(t))
	ctx := context.Background()

	cases := map[string][]Part{
		"empty":            {},
		"duplicate number": {{PartNumber: 1, ETag: "a"}, {PartNumber: 1, ETag: "b"}},
		"blank etag":       {{PartNumber: 1, ETag: `  ""  `}},
		"part number zero": {{PartNumber: 0, ETag: "a"}},
		"part number high": {{PartNumber: 10001, ETag: "a"}},
	}
	for name, parts := range cases {
		if _, err := client.CompleteMultipart(ctx, "uploads/x.mp4", "u", parts); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
}

// The trap that makes CompleteMultipartUpload different from every other call:
// S3 answers 200, streams whitespace while it assembles the object, and
// reports failure in the body. Treating the status as the answer would record
// a completed upload that does not exist.
func TestErrorInABodyWithA200IsStillAnError(t *testing.T) {
	recorder := &completeRecorder{
		status: http.StatusOK,
		reply: "\n\n  \n" + `<?xml version="1.0" encoding="UTF-8"?>` +
			`<Error><Code>InternalError</Code>` +
			`<Message>We encountered an internal error. Please try again.</Message></Error>`,
	}
	client := recorder.serve(t)

	_, err := client.CompleteMultipart(context.Background(), "uploads/x.mp4", "u",
		[]Part{{PartNumber: 1, ETag: "a"}})
	if err == nil {
		t.Fatal("a failure reported in the body of a 200 was treated as success")
	}
	if !strings.Contains(err.Error(), "InternalError") {
		t.Errorf("the error should name the bucket's code, got %v", err)
	}
}

func TestNewRejectsIncompleteConfig(t *testing.T) {
	cases := map[string]Config{
		"no bucket":      {Endpoint: "http://x:9000", AccessKeyID: "a", SecretAccessKey: "s"},
		"blank bucket":   {Endpoint: "http://x:9000", Bucket: "  ", AccessKeyID: "a", SecretAccessKey: "s"},
		"no credentials": {Endpoint: "http://x:9000", Bucket: "b"},
		"no secret":      {Endpoint: "http://x:9000", Bucket: "b", AccessKeyID: "a"},
		"bad endpoint":   {Endpoint: "not a url", Bucket: "b", AccessKeyID: "a", SecretAccessKey: "s"},
		"no endpoint":    {Bucket: "b", AccessKeyID: "a", SecretAccessKey: "s"},
	}
	for name, cfg := range cases {
		if _, err := New(cfg); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
}

// SigV4's UriEncode is not Go's: a space is %20 rather than "+", and the
// unreserved set is narrower than url.QueryEscape's.
func TestURIEncode(t *testing.T) {
	cases := []struct {
		value       string
		encodeSlash bool
		want        string
	}{
		{"simple", true, "simple"},
		{"with space", true, "with%20space"},
		{"a+b", true, "a%2Bb"},
		{"a/b", false, "a/b"},
		{"a/b", true, "a%2Fb"},
		{"~-_.", true, "~-_."},
		{"100%", true, "100%25"},
		{"ç", true, "%C3%A7"},
		{"a=b&c", true, "a%3Db%26c"},
	}
	for _, tc := range cases {
		if got := uriEncode(tc.value, tc.encodeSlash); got != tc.want {
			t.Errorf("uriEncode(%q, %v) = %q, want %q", tc.value, tc.encodeSlash, got, tc.want)
		}
	}
}

// Canonical query ordering is by encoded name then encoded value, and a
// valueless parameter still signs as "name=".
func TestCanonicalQuery(t *testing.T) {
	query := url.Values{
		"uploadId":           {"abc"},
		"partNumber":         {"3"},
		"X-Amz-Date":         {"20260824T000000Z"},
		"uploads":            {""},
		"part-number-marker": {"2"},
	}
	want := "X-Amz-Date=20260824T000000Z&part-number-marker=2&partNumber=3&uploadId=abc&uploads="
	if got := canonicalQuery(query); got != want {
		t.Errorf("canonicalQuery\n got  %s\n want %s", got, want)
	}
}

// The default port for the scheme is omitted, or a client that reached the
// same endpoint without writing it would compute a different signature.
func TestHostHeaderDropsDefaultPorts(t *testing.T) {
	cases := map[string]string{
		"https://bucket.example:443/x": "bucket.example",
		"http://bucket.example:80/x":   "bucket.example",
		"http://bucket.example:9000/x": "bucket.example:9000",
		"https://bucket.example/x":     "bucket.example",
	}
	for raw, want := range cases {
		target, err := url.Parse(raw)
		if err != nil {
			t.Fatalf("parse %q: %v", raw, err)
		}
		req := &http.Request{URL: target, Host: target.Host}
		if got := hostHeader(req); got != want {
			t.Errorf("hostHeader(%s) = %q, want %q", raw, got, want)
		}
	}
}

// A redirect cannot set a download header — the API never sees the response —
// so the filename and media type have to travel inside the signed URL, where
// they are covered by the signature and cannot be edited by the client.
func TestPresignGetAsCarriesTheResponseHeaders(t *testing.T) {
	client := clientFor(t, load(t))

	signed, err := client.PresignGetAs("results/o/j/output.mp4", 15*time.Minute,
		"video/mp4", `attachment; filename="approved_clip.mp4"`)
	if err != nil {
		t.Fatalf("presign: %v", err)
	}
	parsed, err := url.Parse(signed)
	if err != nil {
		t.Fatalf("parse: %v", err)
	}
	query := parsed.Query()

	if got := query.Get("response-content-type"); got != "video/mp4" {
		t.Errorf("response-content-type: %q", got)
	}
	if got := query.Get("response-content-disposition"); got != `attachment; filename="approved_clip.mp4"` {
		t.Errorf("response-content-disposition: %q", got)
	}
	// Signed, not merely appended: editing either would invalidate the URL.
	if !strings.Contains(query.Get("X-Amz-SignedHeaders"), "host") {
		t.Errorf("signed headers: %q", query.Get("X-Amz-SignedHeaders"))
	}
	if query.Get("X-Amz-Signature") == "" {
		t.Error("no signature")
	}

	// Changing a response header must break the signature, or a client could
	// rename someone else's download.
	tampered := *parsed
	values := tampered.Query()
	values.Set("response-content-disposition", `attachment; filename="other.mp4"`)
	tampered.RawQuery = values.Encode()

	fresh, err := client.PresignGetAs("results/o/j/output.mp4", 15*time.Minute,
		"video/mp4", `attachment; filename="other.mp4"`)
	if err != nil {
		t.Fatalf("presign: %v", err)
	}
	if freshParsed, _ := url.Parse(fresh); freshParsed.Query().Get("X-Amz-Signature") ==
		query.Get("X-Amz-Signature") {
		t.Error("two different dispositions produced the same signature")
	}
}

// The plain form stays as it was: no response overrides, nothing extra signed.
func TestPresignGetHasNoResponseOverrides(t *testing.T) {
	client := clientFor(t, load(t))

	signed, err := client.PresignGet("results/o/j/output.mp4", time.Minute)
	if err != nil {
		t.Fatalf("presign: %v", err)
	}
	parsed, _ := url.Parse(signed)
	for _, name := range []string{"response-content-type", "response-content-disposition"} {
		if parsed.Query().Has(name) {
			t.Errorf("%s should be absent, got %q", name, parsed.Query().Get(name))
		}
	}
}

// The bucket a browser can reach is not always the one this process reaches.
// Locally it never is: MinIO sits on the compose network as
// `local-object-store:9000`, a name no browser resolves. Presigned URLs are
// handed to browsers, so they have to carry the public address — and because
// SigV4 covers the Host header, that address is part of what is signed rather
// than a detail of where the request goes.
func TestPublicEndpointOnlyChangesPresignedURLs(t *testing.T) {
	client, err := New(Config{
		Endpoint:       "http://local-object-store:9000",
		PublicEndpoint: "http://127.0.0.1:9000/",
		Bucket:         "hidevideo-local",
		AccessKeyID:    "a", SecretAccessKey: "s",
	})
	if err != nil {
		t.Fatalf("new client: %v", err)
	}

	// Server-side calls keep using the address this process can actually
	// reach; pointing them at the public one would break every bucket
	// operation the API performs.
	if got := client.objectURL("uploads/x.mp4").Host; got != "local-object-store:9000" {
		t.Errorf("objectURL host is %q, want the internal address", got)
	}

	for name, presign := range map[string]func() (string, error){
		"upload part": func() (string, error) {
			return client.PresignUploadPart("uploads/x.mp4", "upload-1", 1, time.Hour)
		},
		"get": func() (string, error) { return client.PresignGet("uploads/x.mp4", time.Hour) },
	} {
		signed, err := presign()
		if err != nil {
			t.Fatalf("%s: %v", name, err)
		}
		parsed, err := url.Parse(signed)
		if err != nil {
			t.Fatalf("%s: %v", name, err)
		}
		if parsed.Host != "127.0.0.1:9000" {
			t.Errorf("%s: signed host is %q, want the public address", name, parsed.Host)
		}
		// The trailing slash on the configured endpoint must not survive into
		// the path, or the signature covers //hidevideo-local/...
		if !strings.HasPrefix(parsed.EscapedPath(), "/hidevideo-local/uploads/") {
			t.Errorf("%s: path is %q", name, parsed.EscapedPath())
		}
		// SigV4 signs the host, so the signature must be over the public one.
		if !strings.Contains(signed, "X-Amz-SignedHeaders=host") {
			t.Errorf("%s: host is not among the signed headers: %s", name, signed)
		}
	}
}

// Unset is the production case: one address serves everyone.
func TestPublicEndpointDefaultsToTheEndpoint(t *testing.T) {
	client, err := New(Config{
		Endpoint: "https://account.r2.cloudflarestorage.com", Bucket: "b",
		AccessKeyID: "a", SecretAccessKey: "s",
	})
	if err != nil {
		t.Fatalf("new client: %v", err)
	}
	if client.publicEndpoint != client.endpoint {
		t.Errorf("public endpoint is %v, want it to be the endpoint itself", client.publicEndpoint)
	}
}

// A typo here produces URLs that fail in the browser and nowhere else, which
// is the hardest place to notice them.
func TestInvalidPublicEndpointIsRejected(t *testing.T) {
	for _, value := range []string{"not a url", "/just-a-path"} {
		_, err := New(Config{
			Endpoint: "http://local-object-store:9000", PublicEndpoint: value,
			Bucket: "b", AccessKeyID: "a", SecretAccessKey: "s",
		})
		if err == nil {
			t.Errorf("accepted public endpoint %q", value)
		}
	}
}
