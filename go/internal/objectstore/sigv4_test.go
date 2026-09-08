package objectstore

import (
	"encoding/json"
	"net/http"
	"net/url"
	"os"
	"testing"
	"time"
)

// vectors mirrors testdata/vectors.json, emitted from botocore. Regenerate the
// fixture rather than loosening a test: botocore is the reference, and a
// divergence here is a signature a live bucket will reject.
type vectors struct {
	AccessKeyID     string `json:"access_key_id"`
	SecretAccessKey string `json:"secret_access_key"`
	Endpoint        string `json:"endpoint"`
	Bucket          string `json:"bucket"`
	Region          string `json:"region"`

	Presign []struct {
		Operation  string `json:"operation"`
		Key        string `json:"key"`
		UploadID   string `json:"upload_id"`
		PartNumber int    `json:"part_number"`
		Expires    int    `json:"expires"`
		URL        string `json:"url"`
	} `json:"presign"`

	HeaderSigned []struct {
		Method        string `json:"method"`
		URL           string `json:"url"`
		Body          string `json:"body"`
		ContentType   string `json:"content_type"`
		Authorization string `json:"authorization"`
		AmzDate       string `json:"amz_date"`
		ContentSHA256 string `json:"content_sha256"`
	} `json:"header_signed"`
}

func load(t *testing.T) vectors {
	t.Helper()
	raw, err := os.ReadFile("testdata/vectors.json")
	if err != nil {
		t.Fatalf("read vectors: %v", err)
	}
	var v vectors
	if err := json.Unmarshal(raw, &v); err != nil {
		t.Fatalf("parse vectors: %v", err)
	}
	if len(v.Presign) == 0 || len(v.HeaderSigned) == 0 {
		t.Fatal("fixture carries no cases")
	}
	return v
}

func clientFor(t *testing.T, v vectors) *Client {
	t.Helper()
	client, err := New(Config{
		Endpoint: v.Endpoint, Bucket: v.Bucket,
		AccessKeyID: v.AccessKeyID, SecretAccessKey: v.SecretAccessKey, Region: v.Region,
	})
	if err != nil {
		t.Fatalf("new client: %v", err)
	}
	return client
}

// The signer exists instead of the AWS SDK, so this is the test that earns
// that decision: every URL the browser will be handed has to be one botocore
// would have produced. A mismatch is every upload failing at once.
func TestPresignMatchesBotocore(t *testing.T) {
	v := load(t)
	client := clientFor(t, v)

	for _, tc := range v.Presign {
		t.Run(tc.Operation+" "+tc.Key, func(t *testing.T) {
			// Sign at the instant botocore did, so the comparison is of the
			// algorithm and not of two clocks.
			at := amzDateFrom(t, tc.URL)
			client.now = func() time.Time { return at }

			var (
				mine string
				err  error
			)
			switch tc.Operation {
			case "upload_part":
				mine, err = client.PresignUploadPart(
					tc.Key, tc.UploadID, tc.PartNumber, time.Duration(tc.Expires)*time.Second)
			case "get_object":
				mine, err = client.PresignGet(tc.Key, time.Duration(tc.Expires)*time.Second)
			default:
				t.Fatalf("unknown operation %q in the fixture", tc.Operation)
			}
			if err != nil {
				t.Fatalf("presign: %v", err)
			}
			compareURLs(t, tc.Operation, mine, tc.URL)
		})
	}
}

// Server-to-server calls sign differently from presigned URLs: the credential
// travels in a header and the body is hashed, so the canonical request is a
// different shape and needs its own pinning.
func TestSignHeadersMatchesBotocore(t *testing.T) {
	v := load(t)
	signer := NewSigner(Credentials{v.AccessKeyID, v.SecretAccessKey}, v.Region)

	for _, tc := range v.HeaderSigned {
		t.Run(tc.Method+" "+tc.URL, func(t *testing.T) {
			at, err := time.Parse(amzDateFormat, tc.AmzDate)
			if err != nil {
				t.Fatalf("parse fixture timestamp %q: %v", tc.AmzDate, err)
			}
			target, err := url.Parse(tc.URL)
			if err != nil {
				t.Fatalf("parse target: %v", err)
			}

			req := &http.Request{
				Method: tc.Method, URL: target, Host: target.Host, Header: http.Header{},
			}
			if tc.ContentType != "" {
				req.Header.Set("Content-Type", tc.ContentType)
			}
			hash := EmptyPayload
			if tc.Body != "" {
				hash = hashHex([]byte(tc.Body))
			}
			if err := signer.SignHeaders(req, hash, at); err != nil {
				t.Fatalf("sign: %v", err)
			}

			if got := req.Header.Get("Authorization"); got != tc.Authorization {
				t.Errorf("Authorization differs\n go       %s\n botocore %s", got, tc.Authorization)
			}
			// S3 checks the body against this header, so a mismatch here is a
			// rejected request even when the signature itself is right.
			if tc.ContentSHA256 != "" {
				if got := req.Header.Get("X-Amz-Content-Sha256"); got != tc.ContentSHA256 {
					t.Errorf("content hash: got %s, want %s", got, tc.ContentSHA256)
				}
			}
		})
	}
}

// compareURLs reports every way two signed URLs differ rather than just that
// they do — "not equal" on a 400-character URL says nothing useful.
//
// Compared by component, not as strings: query parameter order is not
// significant to S3, and a difference in canonicalisation shows up in the
// signature regardless.
func compareURLs(t *testing.T, label, mine, theirs string) {
	t.Helper()
	a, err := url.Parse(mine)
	if err != nil {
		t.Fatalf("%s: go produced an unparseable URL %q: %v", label, mine, err)
	}
	b, err := url.Parse(theirs)
	if err != nil {
		t.Fatalf("%s: the fixture URL is unparseable %q: %v", label, theirs, err)
	}

	if a.Host != b.Host || a.EscapedPath() != b.EscapedPath() {
		t.Errorf("%s: addressing differs\n go       %s%s\n botocore %s%s",
			label, a.Host, a.EscapedPath(), b.Host, b.EscapedPath())
	}

	mineQuery, theirsQuery := a.Query(), b.Query()
	for name := range theirsQuery {
		got, want := mineQuery.Get(name), theirsQuery.Get(name)
		if got == want {
			continue
		}
		if name == "X-Amz-Signature" {
			// The signature differing means the canonical request differed:
			// the header set, the path encoding, or the query ordering.
			t.Errorf("%s: signature differs — the canonical request is not the same", label)
			continue
		}
		t.Errorf("%s: %s\n go       %s\n botocore %s", label, name, got, want)
	}
	for name := range mineQuery {
		if _, ok := theirsQuery[name]; !ok {
			t.Errorf("%s: go added a parameter botocore does not send: %s", label, name)
		}
	}
}

// amzDateFrom reads the timestamp back out of a signed URL.
func amzDateFrom(t *testing.T, signed string) time.Time {
	t.Helper()
	parsed, err := url.Parse(signed)
	if err != nil {
		t.Fatalf("parse %q: %v", signed, err)
	}
	stamp := parsed.Query().Get("X-Amz-Date")
	at, err := time.Parse(amzDateFormat, stamp)
	if err != nil {
		t.Fatalf("parse X-Amz-Date %q: %v", stamp, err)
	}
	return at
}
