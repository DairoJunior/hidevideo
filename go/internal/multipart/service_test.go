package multipart

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/DairoJunior/hidevideo/go/internal/objectstore"
	"github.com/DairoJunior/hidevideo/go/internal/uploads"
)

const (
	ownerID  = "83da1ef5-5ff0-4a57-a155-9185633ec722"
	uploadID = "7c9e6679-7425-40de-944b-e07fc1f90ae7"
	partSize = 16 << 20
)

func settings() Settings {
	return Settings{
		PartSize:          partSize,
		URLTTL:            30 * time.Minute,
		MaxVideoBytes:     300 << 20,
		MaxImageBytes:     20 << 20,
		SupportedVideoExt: DefaultVideoExtensions(),
		SupportedImageExt: DefaultImageExtensions(),
	}
}

// --- fakes ----------------------------------------------------------------

type fakeCatalog struct {
	byID     map[string]uploads.Record
	byKey    map[string]string
	reserved []uploads.ReserveParams
	aborted  []string
	failWith error
}

func newCatalog() *fakeCatalog {
	return &fakeCatalog{byID: map[string]uploads.Record{}, byKey: map[string]string{}}
}

func (f *fakeCatalog) ReserveMultipart(_ context.Context, params uploads.ReserveParams) (uploads.Record, error) {
	if f.failWith != nil {
		return uploads.Record{}, f.failWith
	}
	f.reserved = append(f.reserved, params)
	record := uploads.Record{
		UploadID: params.UploadID, OwnerID: params.OwnerID, Filename: params.Filename,
		Kind: params.Kind, ExpectedSize: params.ExpectedSize, ObjectKey: params.ObjectKey,
		MultipartUploadID: params.MultipartUploadID, MultipartState: uploads.StateUploading,
		IdempotencyKey: params.IdempotencyKey, State: "missing",
	}
	f.byID[record.UploadID] = record
	f.byKey[params.IdempotencyKey] = record.UploadID
	return record, nil
}

func (f *fakeCatalog) GetOwned(_ context.Context, id, owner string) (uploads.Record, error) {
	record, ok := f.byID[id]
	if !ok || record.OwnerID != owner {
		return uploads.Record{}, uploads.ErrNotFound
	}
	return record, nil
}

func (f *fakeCatalog) GetByIdempotency(_ context.Context, _, key string) (uploads.Record, error) {
	id, ok := f.byKey[key]
	if !ok {
		return uploads.Record{}, uploads.ErrNotFound
	}
	return f.byID[id], nil
}

func (f *fakeCatalog) MarkCompleting(context.Context, string, string) (uploads.Record, error) {
	return uploads.Record{}, uploads.ErrNotFound
}
func (f *fakeCatalog) Reopen(context.Context, string, string) (uploads.Record, error) {
	return uploads.Record{}, uploads.ErrNotFound
}
func (f *fakeCatalog) MarkUploadedUnverified(context.Context, string, string, int64, map[string]string) (uploads.Record, error) {
	return uploads.Record{}, uploads.ErrNotFound
}

func (f *fakeCatalog) MarkAborted(_ context.Context, id, _ string) (bool, error) {
	record, ok := f.byID[id]
	if !ok {
		return false, nil
	}
	record.MultipartState = uploads.StateDeleted
	record.State = "deleted"
	f.byID[id] = record
	f.aborted = append(f.aborted, id)
	return true, nil
}

type fakeBucket struct {
	created       []string
	aborted       []string
	deleted       []string
	held          []objectstore.Part
	signed        []int
	createErr     error
	listErr       error
	completeErr   error
	completed     []string
	assembledSize int64
	headSize      int64
}

func (f *fakeBucket) CreateMultipart(_ context.Context, key, _ string) (string, error) {
	if f.createErr != nil {
		return "", f.createErr
	}
	f.created = append(f.created, key)
	return "bucket-upload-" + key, nil
}

func (f *fakeBucket) PresignUploadPart(key, uploadID string, number int, _ time.Duration) (string, error) {
	f.signed = append(f.signed, number)
	return "https://bucket.example/" + key + "?partNumber=" + itoa(number), nil
}

func (f *fakeBucket) ListParts(context.Context, string, string) ([]objectstore.Part, error) {
	return f.held, f.listErr
}

func (f *fakeBucket) CompleteMultipart(_ context.Context, key, _ string, parts []objectstore.Part) (*objectstore.ObjectMetadata, error) {
	if f.completeErr != nil {
		return nil, f.completeErr
	}
	f.completed = append(f.completed, key)
	return &objectstore.ObjectMetadata{Key: key, Size: f.assembledSize, ETag: "assembled"}, nil
}

func (f *fakeBucket) Head(_ context.Context, key string) (*objectstore.ObjectMetadata, error) {
	if f.headSize == 0 {
		return nil, nil
	}
	return &objectstore.ObjectMetadata{Key: key, Size: f.headSize}, nil
}

func (f *fakeBucket) AbortMultipart(_ context.Context, key, _ string) error {
	f.aborted = append(f.aborted, key)
	return nil
}

func (f *fakeBucket) Delete(_ context.Context, key string) (bool, error) {
	f.deleted = append(f.deleted, key)
	return true, nil
}

func itoa(value int) string {
	if value == 0 {
		return "0"
	}
	var digits []byte
	for value > 0 {
		digits = append([]byte{byte('0' + value%10)}, digits...)
		value /= 10
	}
	return string(digits)
}

func newService(t *testing.T) (*Service, *fakeCatalog, *fakeBucket) {
	t.Helper()
	catalog, bucket := newCatalog(), &fakeBucket{}
	service := New(catalog, bucket, nil, settings())
	counter := 0
	service.newID = func() (string, error) {
		counter++
		return uploadID, nil
	}
	return service, catalog, bucket
}

// --- start ----------------------------------------------------------------

func TestStart(t *testing.T) {
	service, catalog, bucket := newService(t)

	view, err := service.Start(context.Background(), ownerID, "clip.mp4", 40<<20,
		"video/mp4", "video", "idem-key-12345678")
	if err != nil {
		t.Fatalf("start: %v", err)
	}

	if view.UploadID != uploadID || view.State != uploads.StateUploading {
		t.Errorf("view: %+v", view)
	}
	// 40 MiB over 16 MiB parts is three, not two: the last part is short.
	if view.ExpectedParts != 3 || view.PartSize != partSize {
		t.Errorf("expected 3 parts of %d, got %d of %d", partSize, view.ExpectedParts, view.PartSize)
	}
	// A client with nothing uploaded must see [] rather than null.
	if view.CompletedParts == nil {
		t.Error("completed parts should be an empty slice, not nil")
	}

	if len(catalog.reserved) != 1 {
		t.Fatalf("reserved %d uploads", len(catalog.reserved))
	}
	key := catalog.reserved[0].ObjectKey
	want := "uploads/" + ownerID + "/" + uploadID + "/original.mp4"
	if key != want {
		t.Errorf("object key: got %q, want %q", key, want)
	}
	// The bucket upload has to be opened against the same key that was
	// recorded, or completion later addresses a different object.
	if len(bucket.created) != 1 || bucket.created[0] != key {
		t.Errorf("bucket created %v, want [%s]", bucket.created, key)
	}
}

func TestStartRejections(t *testing.T) {
	cases := []struct {
		name                string
		filename, kind, key string
		size                int64
	}{
		{"unsupported video extension", "clip.wmv", "video", "idem-key-12345678", 1 << 20},
		{"image extension for a video", "clip.png", "video", "idem-key-12345678", 1 << 20},
		{"video extension for an image", "clip.mp4", "image", "idem-key-12345678", 1 << 20},
		{"unknown kind", "clip.mp4", "audio", "idem-key-12345678", 1 << 20},
		{"zero size", "clip.mp4", "video", "idem-key-12345678", 0},
		{"negative size", "clip.mp4", "video", "idem-key-12345678", -1},
		{"video over the limit", "clip.mp4", "video", "idem-key-12345678", 301 << 20},
		{"image over the limit", "photo.png", "image", "idem-key-12345678", 21 << 20},
		{"short idempotency key", "clip.mp4", "video", "short", 1 << 20},
		{"unsafe idempotency key", "clip.mp4", "video", "has/a/slash/in/it", 1 << 20},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			service, catalog, bucket := newService(t)

			_, err := service.Start(context.Background(), ownerID, tc.filename, tc.size,
				"video/mp4", tc.kind, tc.key)
			if err == nil {
				t.Fatal("accepted")
			}
			if len(bucket.created) != 0 {
				t.Errorf("a rejected upload opened a bucket upload: %v", bucket.created)
			}
			if len(catalog.reserved) != 0 {
				t.Errorf("a rejected upload reserved a row: %v", catalog.reserved)
			}
		})
	}
}

// A hostile filename is accepted — Python accepts it too, and it is only
// metadata — but it must not be able to steer where the bytes land. The key is
// built from the owner and upload ids plus the *extension*, so the filename
// never reaches the path at all. This test is what keeps that true if someone
// later decides the key should be more readable.
func TestTheFilenameCannotSteerTheObjectKey(t *testing.T) {
	hostile := []string{
		"../../etc/passwd.mp4",
		"..%2F..%2Fescape.mp4",
		"/absolute/path.mp4",
		"a/b/c.mp4",
		"....//....//escape.mp4",
	}
	for _, filename := range hostile {
		t.Run(filename, func(t *testing.T) {
			service, catalog, _ := newService(t)

			if _, err := service.Start(context.Background(), ownerID, filename, 1<<20,
				"video/mp4", "video", "idem-key-12345678"); err != nil {
				t.Fatalf("start: %v", err)
			}
			want := "uploads/" + ownerID + "/" + uploadID + "/original.mp4"
			if got := catalog.reserved[0].ObjectKey; got != want {
				t.Errorf("object key: got %q, want %q", got, want)
			}
		})
	}
}

// The point of the key: a client retrying a timed-out request gets its
// original upload back rather than a second one.
func TestStartIsIdempotent(t *testing.T) {
	service, catalog, bucket := newService(t)
	ctx := context.Background()

	first, err := service.Start(ctx, ownerID, "clip.mp4", 40<<20, "video/mp4", "video", "idem-key-12345678")
	if err != nil {
		t.Fatalf("first start: %v", err)
	}
	second, err := service.Start(ctx, ownerID, "clip.mp4", 40<<20, "video/mp4", "video", "idem-key-12345678")
	if err != nil {
		t.Fatalf("second start: %v", err)
	}

	if first.UploadID != second.UploadID {
		t.Errorf("retry produced a different upload: %s then %s", first.UploadID, second.UploadID)
	}
	if len(catalog.reserved) != 1 {
		t.Errorf("retry reserved a second row: %d", len(catalog.reserved))
	}
	// And crucially it did not open a second multipart upload that would have
	// to be aborted — or worse, left behind.
	if len(bucket.created) != 1 {
		t.Errorf("retry opened %d bucket uploads, want 1", len(bucket.created))
	}
}

func TestStartRejectsAReusedKeyForADifferentFile(t *testing.T) {
	service, _, _ := newService(t)
	ctx := context.Background()

	if _, err := service.Start(ctx, ownerID, "clip.mp4", 40<<20, "video/mp4", "video", "idem-key-12345678"); err != nil {
		t.Fatalf("first start: %v", err)
	}
	_, err := service.Start(ctx, ownerID, "other.mp4", 40<<20, "video/mp4", "video", "idem-key-12345678")
	if !errors.Is(err, uploads.ErrIdempotencyConflict) {
		t.Errorf("got %v, want an idempotency conflict", err)
	}
}

// A reservation that fails after the bucket upload was opened must not leave
// parts behind — nothing points at them and they are billed until expiry.
func TestStartReleasesTheBucketUploadWhenReservationFails(t *testing.T) {
	service, catalog, bucket := newService(t)
	catalog.failWith = uploads.ErrStorageQuota

	_, err := service.Start(context.Background(), ownerID, "clip.mp4", 40<<20,
		"video/mp4", "video", "idem-key-12345678")
	if !errors.Is(err, uploads.ErrStorageQuota) {
		t.Fatalf("got %v, want a storage quota error", err)
	}
	if len(bucket.aborted) != 1 {
		t.Errorf("the orphaned bucket upload was not aborted: %v", bucket.aborted)
	}
}

// --- signing --------------------------------------------------------------

func startFixture(t *testing.T) (*Service, *fakeCatalog, *fakeBucket) {
	t.Helper()
	service, catalog, bucket := newService(t)
	if _, err := service.Start(context.Background(), ownerID, "clip.mp4", 40<<20,
		"video/mp4", "video", "idem-key-12345678"); err != nil {
		t.Fatalf("start: %v", err)
	}
	return service, catalog, bucket
}

func TestSignPartsSkipsWhatTheBucketAlreadyHolds(t *testing.T) {
	service, _, bucket := startFixture(t)
	// A resumed upload: part 1 landed before the connection dropped.
	bucket.held = []objectstore.Part{{PartNumber: 1, ETag: "aaa", Size: partSize}}

	signed, err := service.SignParts(context.Background(), uploadID, ownerID, []int{1, 2, 3})
	if err != nil {
		t.Fatalf("sign: %v", err)
	}
	if len(signed) != 2 {
		t.Fatalf("signed %d parts, want 2", len(signed))
	}
	for _, part := range signed {
		if part.PartNumber == 1 {
			t.Error("re-signed a part the bucket already holds")
		}
		if part.ExpiresIn != 1800 {
			t.Errorf("expires_in: got %d", part.ExpiresIn)
		}
	}
}

func TestSignPartsRejectsPartsOutsideTheDeclaration(t *testing.T) {
	service, _, _ := startFixture(t)

	// 40 MiB over 16 MiB parts is three; a fourth is not part of this file.
	for _, numbers := range [][]int{{0}, {4}, {1, 4}, {-1}} {
		if _, err := service.SignParts(context.Background(), uploadID, ownerID, numbers); err == nil {
			t.Errorf("accepted parts %v", numbers)
		}
	}
}

func TestSignPartsDeduplicates(t *testing.T) {
	service, _, bucket := startFixture(t)

	signed, err := service.SignParts(context.Background(), uploadID, ownerID, []int{2, 1, 2, 1})
	if err != nil {
		t.Fatalf("sign: %v", err)
	}
	if len(signed) != 2 {
		t.Fatalf("signed %d parts, want 2 after deduplication", len(signed))
	}
	if signed[0].PartNumber != 1 || signed[1].PartNumber != 2 {
		t.Errorf("parts should come back in order, got %d then %d",
			signed[0].PartNumber, signed[1].PartNumber)
	}
	if len(bucket.signed) != 2 {
		t.Errorf("presigned %d URLs, want 2", len(bucket.signed))
	}
}

func TestSignPartsRefusesAnUploadThatIsNotOpen(t *testing.T) {
	service, catalog, _ := startFixture(t)
	record := catalog.byID[uploadID]
	record.MultipartState = uploads.StateUnverified
	catalog.byID[uploadID] = record

	if _, err := service.SignParts(context.Background(), uploadID, ownerID, []int{1}); !errors.Is(err, ErrNotUploadable) {
		t.Errorf("got %v, want ErrNotUploadable", err)
	}
}

// Another user's upload is indistinguishable from one that does not exist.
func TestOperationsAreScopedToTheOwner(t *testing.T) {
	service, _, _ := startFixture(t)
	const other = "11111111-2222-4333-8444-555555555555"
	ctx := context.Background()

	if _, err := service.Status(ctx, uploadID, other); !errors.Is(err, uploads.ErrNotFound) {
		t.Errorf("Status: %v", err)
	}
	if _, err := service.SignParts(ctx, uploadID, other, []int{1}); !errors.Is(err, uploads.ErrNotFound) {
		t.Errorf("SignParts: %v", err)
	}
	if _, err := service.Abort(ctx, uploadID, other); !errors.Is(err, uploads.ErrNotFound) {
		t.Errorf("Abort: %v", err)
	}
}

// --- abort ----------------------------------------------------------------

func TestAbortReleasesTheBucketUpload(t *testing.T) {
	service, catalog, bucket := startFixture(t)

	ok, err := service.Abort(context.Background(), uploadID, ownerID)
	if err != nil || !ok {
		t.Fatalf("abort: %v (ok=%v)", err, ok)
	}
	if len(bucket.aborted) != 1 {
		t.Errorf("the bucket upload was not released: %v", bucket.aborted)
	}
	if len(catalog.aborted) != 1 {
		t.Errorf("the row was not marked deleted: %v", catalog.aborted)
	}
}

// Aborting an already-aborted upload is normal on a retry and must not error
// or touch the bucket again.
func TestAbortIsIdempotent(t *testing.T) {
	service, _, bucket := startFixture(t)
	ctx := context.Background()

	if _, err := service.Abort(ctx, uploadID, ownerID); err != nil {
		t.Fatalf("first abort: %v", err)
	}
	before := len(bucket.aborted)
	ok, err := service.Abort(ctx, uploadID, ownerID)
	if err != nil || !ok {
		t.Fatalf("second abort: %v (ok=%v)", err, ok)
	}
	if len(bucket.aborted) != before {
		t.Errorf("the second abort touched the bucket again: %v", bucket.aborted)
	}
}

// Once assembled there is no multipart upload to abort — the object itself has
// to be deleted instead.
func TestAbortDeletesAnAssembledObject(t *testing.T) {
	service, catalog, bucket := startFixture(t)
	record := catalog.byID[uploadID]
	record.MultipartState = uploads.StateUnverified
	catalog.byID[uploadID] = record

	if _, err := service.Abort(context.Background(), uploadID, ownerID); err != nil {
		t.Fatalf("abort: %v", err)
	}
	if len(bucket.deleted) != 1 {
		t.Errorf("the assembled object was not deleted: %v", bucket.deleted)
	}
	if len(bucket.aborted) != 0 {
		t.Errorf("an assembled upload has no multipart to abort: %v", bucket.aborted)
	}
}

func TestExpectedParts(t *testing.T) {
	cases := map[int64]int{
		0: 0, 1: 1, partSize: 1, partSize + 1: 2, 40 << 20: 3, 300 << 20: 19,
	}
	for size, want := range cases {
		if got := expectedParts(size, partSize); got != want {
			t.Errorf("expectedParts(%d) = %d, want %d", size, got, want)
		}
	}
}
