package objectstore

import (
	"bytes"
	"context"
	"crypto/md5"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"io"
	"net/http"
	"os"
	"testing"
	"time"
)

// The vector tests prove the signer reproduces botocore's output. This proves
// the whole client actually works against a real S3 implementation: the
// signature is accepted, the XML parses, a presigned URL uploads through a
// plain HTTP client the way a browser would, and the assembled object comes
// back byte-identical.
//
// Opt-in through the environment, so it is a deliberate run against a bucket
// someone chose rather than something CI trips over:
//
//	HIDEVIDEO_TEST_S3_ENDPOINT=http://127.0.0.1:9010 \
//	HIDEVIDEO_TEST_S3_BUCKET=hidevideo-test \
//	HIDEVIDEO_TEST_S3_ACCESS_KEY=... \
//	HIDEVIDEO_TEST_S3_SECRET_KEY=... \
//	go test ./internal/objectstore -run Live -v
func liveClient(t *testing.T) *Client {
	t.Helper()
	endpoint := os.Getenv("HIDEVIDEO_TEST_S3_ENDPOINT")
	if endpoint == "" {
		t.Skip("HIDEVIDEO_TEST_S3_ENDPOINT is unset; skipping the live bucket test")
	}
	client, err := New(Config{
		Endpoint:        endpoint,
		Bucket:          os.Getenv("HIDEVIDEO_TEST_S3_BUCKET"),
		AccessKeyID:     os.Getenv("HIDEVIDEO_TEST_S3_ACCESS_KEY"),
		SecretAccessKey: os.Getenv("HIDEVIDEO_TEST_S3_SECRET_KEY"),
		Region:          "auto",
	})
	if err != nil {
		t.Fatalf("new client: %v", err)
	}
	return client
}

// minPartSize is S3's floor for every part but the last. A two-part upload has
// to clear it, and it is the reason this test moves five megabytes.
const minPartSize = 5 << 20

func TestLiveMultipartRoundTrip(t *testing.T) {
	client := liveClient(t)
	ctx := context.Background()

	// A key with a space and a plus in it: the encodings that were wrong
	// before the vectors caught them.
	const key = "uploads/live-test/my video (final)+1.bin"

	first := make([]byte, minPartSize)
	if _, err := rand.Read(first); err != nil {
		t.Fatalf("random: %v", err)
	}
	second := []byte("the tail of the object, shorter than the minimum part size")
	whole := append(append([]byte{}, first...), second...)

	uploadID, err := client.CreateMultipart(ctx, key, "application/octet-stream")
	if err != nil {
		t.Fatalf("create multipart: %v", err)
	}
	t.Cleanup(func() {
		// Abort is idempotent and a no-op once completed, so this is safe on
		// every path and stops a failed run leaving parts behind to be billed.
		_ = client.AbortMultipart(context.Background(), key, uploadID)
		_, _ = client.Delete(context.Background(), key)
	})

	// Upload each part through a presigned URL with a bare HTTP client — no
	// credentials, exactly what the browser has.
	etags := make([]Part, 0, 2)
	for i, chunk := range [][]byte{first, second} {
		number := i + 1
		signed, err := client.PresignUploadPart(key, uploadID, number, 15*time.Minute)
		if err != nil {
			t.Fatalf("presign part %d: %v", number, err)
		}
		req, err := http.NewRequestWithContext(ctx, http.MethodPut, signed, bytes.NewReader(chunk))
		if err != nil {
			t.Fatalf("build put: %v", err)
		}
		req.ContentLength = int64(len(chunk))

		res, err := http.DefaultClient.Do(req)
		if err != nil {
			t.Fatalf("put part %d: %v", number, err)
		}
		body, _ := io.ReadAll(io.LimitReader(res.Body, 4<<10))
		res.Body.Close()
		if res.StatusCode != http.StatusOK {
			t.Fatalf("put part %d: %s: %s", number, res.Status, body)
		}
		etags = append(etags, Part{PartNumber: number, ETag: res.Header.Get("ETag")})
	}

	// What the bucket says it holds has to match what was sent, which is how a
	// resumed upload knows what it still owes.
	listed, err := client.ListParts(ctx, key, uploadID)
	if err != nil {
		t.Fatalf("list parts: %v", err)
	}
	if len(listed) != 2 {
		t.Fatalf("listed %d parts, want 2", len(listed))
	}
	if listed[0].Size != minPartSize || listed[1].Size != int64(len(second)) {
		t.Errorf("part sizes: got %d and %d", listed[0].Size, listed[1].Size)
	}

	// Deliberately out of order: the client has to sort before completing, or
	// S3 rejects the list.
	metadata, err := client.CompleteMultipart(ctx, key, uploadID, []Part{etags[1], etags[0]})
	if err != nil {
		t.Fatalf("complete multipart: %v", err)
	}
	if metadata.Size != int64(len(whole)) {
		t.Errorf("assembled size: got %d, want %d", metadata.Size, len(whole))
	}

	// Read it back through a presigned GET and compare the bytes.
	signed, err := client.PresignGet(key, 5*time.Minute)
	if err != nil {
		t.Fatalf("presign get: %v", err)
	}
	res, err := http.Get(signed)
	if err != nil {
		t.Fatalf("get: %v", err)
	}
	defer res.Body.Close()
	if res.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(io.LimitReader(res.Body, 4<<10))
		t.Fatalf("get: %s: %s", res.Status, body)
	}
	downloaded, err := io.ReadAll(res.Body)
	if err != nil {
		t.Fatalf("read: %v", err)
	}
	if !bytes.Equal(downloaded, whole) {
		t.Errorf("round trip corrupted the object: got %d bytes (%s), want %d (%s)",
			len(downloaded), digest(downloaded), len(whole), digest(whole))
	}

	deleted, err := client.Delete(ctx, key)
	if err != nil {
		t.Fatalf("delete: %v", err)
	}
	if !deleted {
		t.Error("delete reported nothing to remove")
	}
	// Absence is nil, nil — the callers all ask "is it there?".
	after, err := client.Head(ctx, key)
	if err != nil {
		t.Fatalf("head after delete: %v", err)
	}
	if after != nil {
		t.Errorf("the object survived deletion: %+v", after)
	}
}

// A wrong signature has to fail loudly. This is the whole safety argument for
// writing the signer: it cannot be subtly wrong.
func TestLiveRejectsATamperedSignature(t *testing.T) {
	client := liveClient(t)

	signed, err := client.PresignGet("uploads/live-test/whatever.bin", time.Minute)
	if err != nil {
		t.Fatalf("presign: %v", err)
	}
	tampered := signed[:len(signed)-4] + "0000"

	res, err := http.Get(tampered)
	if err != nil {
		t.Fatalf("get: %v", err)
	}
	defer res.Body.Close()
	if res.StatusCode == http.StatusOK {
		t.Fatal("the bucket accepted a URL whose signature had been altered")
	}
}

func TestLiveHeadOfAMissingObject(t *testing.T) {
	client := liveClient(t)

	metadata, err := client.Head(context.Background(), "uploads/live-test/definitely-absent.bin")
	if err != nil {
		t.Fatalf("head: %v", err)
	}
	if metadata != nil {
		t.Errorf("expected nil for a missing object, got %+v", metadata)
	}
}

// An abort has to actually release the parts, or an abandoned upload keeps
// being billed for storage.
func TestLiveAbortMultipart(t *testing.T) {
	client := liveClient(t)
	ctx := context.Background()
	const key = "uploads/live-test/aborted.bin"

	uploadID, err := client.CreateMultipart(ctx, key, "application/octet-stream")
	if err != nil {
		t.Fatalf("create multipart: %v", err)
	}
	if err := client.AbortMultipart(ctx, key, uploadID); err != nil {
		t.Fatalf("abort: %v", err)
	}
	// Aborting twice is normal on a retry and must not be an error.
	if err := client.AbortMultipart(ctx, key, uploadID); err != nil {
		t.Fatalf("second abort: %v", err)
	}
	if _, err := client.ListParts(ctx, key, uploadID); !errors.Is(err, ErrNotFound) {
		t.Errorf("the upload survived the abort: %v", err)
	}
}

func digest(data []byte) string {
	sum := md5.Sum(data)
	return hex.EncodeToString(sum[:])
}
