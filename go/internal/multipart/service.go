// Package multipart orchestrates a direct browser-to-bucket upload.
//
// A port of backend/storage/multipart_upload.py. The API never sees the file
// bytes: it admits the upload, opens a multipart upload against the bucket,
// hands out presigned URLs for each part, and assembles them at the end. That
// is what lets the always-on API instance stay small while a multi-gigabyte
// video is uploaded, and it is why this is the primary upload path rather than
// a fallback.
package multipart

import (
	"context"
	"errors"
	"fmt"
	"path"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/DairoJunior/hidevideo/go/internal/ids"
	"github.com/DairoJunior/hidevideo/go/internal/objectstore"
	"github.com/DairoJunior/hidevideo/go/internal/uploads"
)

// Settings mirror the HIDEVIDEO_MULTIPART_* environment the Python service
// reads, so a part size agreed with one stack is honoured by the other.
type Settings struct {
	PartSize          int64
	URLTTL            time.Duration
	MaxVideoBytes     int64
	MaxImageBytes     int64
	SupportedVideoExt map[string]bool
	SupportedImageExt map[string]bool
}

// Bucket is the object-store surface this needs. An interface so the service
// can be tested without a bucket — the state machine is the interesting part
// and it is independent of S3.
type Bucket interface {
	CreateMultipart(ctx context.Context, key, contentType string) (string, error)
	PresignUploadPart(key, uploadID string, partNumber int, expires time.Duration) (string, error)
	ListParts(ctx context.Context, key, uploadID string) ([]objectstore.Part, error)
	CompleteMultipart(ctx context.Context, key, uploadID string, parts []objectstore.Part) (*objectstore.ObjectMetadata, error)
	AbortMultipart(ctx context.Context, key, uploadID string) error
	Head(ctx context.Context, key string) (*objectstore.ObjectMetadata, error)
	Delete(ctx context.Context, key string) (bool, error)
}

// Validator hands the assembled object to a worker that can actually look at
// it. Optional: without one, completion stops at uploaded_unverified and the
// upload waits — which is what the reconciler's sweep is for.
type Validator interface {
	Validate(ctx context.Context, upload uploads.Record) error
}

// Catalog is the upload-row surface.
type Catalog interface {
	ReserveMultipart(ctx context.Context, params uploads.ReserveParams) (uploads.Record, error)
	GetOwned(ctx context.Context, uploadID, ownerID string) (uploads.Record, error)
	GetByIdempotency(ctx context.Context, ownerID, key string) (uploads.Record, error)
	MarkCompleting(ctx context.Context, uploadID, ownerID string) (uploads.Record, error)
	Reopen(ctx context.Context, uploadID, ownerID string) (uploads.Record, error)
	MarkUploadedUnverified(ctx context.Context, uploadID, ownerID string, size int64, parts map[string]string) (uploads.Record, error)
	MarkAborted(ctx context.Context, uploadID, ownerID string) (bool, error)
}

// Errors the HTTP layer maps to status codes. Split by what the caller should
// do about them rather than by where they came from.
var (
	// ErrRejected marks a bad request: an unsupported type, an oversized file,
	// a malformed key. Match on it with errors.Is; the message a client sees
	// comes from the RejectedError that wraps it.
	ErrRejected = errors.New("upload rejected")

	// ErrNotUploadable means the upload exists but is not in a state that
	// accepts this operation. Rendered to the user, so no package prefix.
	ErrNotUploadable = errors.New("Multipart upload is not in an uploadable state")
)

// RejectedError carries the user-facing reason.
//
// A plain fmt.Errorf("%w: ...", ErrRejected) would render as
// "upload rejected: ..." in the browser; this keeps the message exactly what
// the Python route returns while still matching errors.Is(err, ErrRejected).
type RejectedError struct{ Message string }

func (e *RejectedError) Error() string        { return e.Message }
func (e *RejectedError) Is(target error) bool { return target == ErrRejected }

func rejected(format string, args ...any) error {
	return &RejectedError{Message: fmt.Sprintf(format, args...)}
}

// idempotencyPattern matches Python's _IDEMPOTENCY_RE. The key is stored and
// compared, so the character set is bounded rather than free text.
var idempotencyPattern = regexp.MustCompile(`^[A-Za-z0-9._:-]{8,128}$`)

type Service struct {
	catalog   Catalog
	bucket    Bucket
	validator Validator
	settings  Settings
	newID     func() (string, error)
}

func New(catalog Catalog, bucket Bucket, validator Validator, settings Settings) *Service {
	return &Service{
		catalog: catalog, bucket: bucket, validator: validator,
		settings: settings, newID: ids.New,
	}
}

// View is what a client is told about an upload in progress.
type View struct {
	UploadID       string
	PartSize       int64
	ExpectedParts  int
	CompletedParts []objectstore.Part
	State          string

	// Filled in once a worker has inspected the object. The client polls this
	// endpoint after completion, so the verdict has to be readable from it:
	// MediaFacts on success, ValidationError on rejection.
	MediaFacts      map[string]any
	ValidationError string
}

// Start admits an upload and opens it against the bucket.
func (s *Service) Start(ctx context.Context, ownerID, filename string, size int64, mediaType, kind, idempotencyKey string) (View, error) {
	if !idempotencyPattern.MatchString(idempotencyKey) {
		return View{}, rejected("Idempotency key must contain 8 to 128 safe characters")
	}
	extension := strings.ToLower(path.Ext(filename))
	allowed := s.settings.SupportedVideoExt
	maximum := s.settings.MaxVideoBytes
	if kind == "image" {
		allowed = s.settings.SupportedImageExt
		maximum = s.settings.MaxImageBytes
	}
	if (kind != "image" && kind != "video") || !allowed[extension] {
		return View{}, rejected("Unsupported media type for multipart upload")
	}
	if size <= 0 || size > maximum {
		return View{}, rejected("File exceeds the %d MiB limit", maximum/(1024*1024))
	}
	if mediaType == "" {
		mediaType = "application/octet-stream"
	}

	// Check the key before touching the bucket. ReserveMultipart would catch a
	// repeat anyway, but only after a multipart upload had already been opened
	// and then had to be aborted — and a client retrying a timed-out request
	// is the normal case, not an edge one.
	existing, err := s.catalog.GetByIdempotency(ctx, ownerID, idempotencyKey)
	switch {
	case err == nil:
		if existing.Declaration() != (uploads.Declaration{
			Filename: filename, ExpectedSize: size, Kind: kind,
		}) {
			return View{}, uploads.ErrIdempotencyConflict
		}
		return s.view(ctx, existing)
	case errors.Is(err, uploads.ErrNotFound):
	default:
		return View{}, err
	}

	uploadID, err := s.newID()
	if err != nil {
		return View{}, err
	}
	objectKey := fmt.Sprintf("uploads/%s/%s/original%s", ownerID, uploadID, extension)
	if err := objectstore.ValidateKey(objectKey); err != nil {
		return View{}, rejected("Unsupported media type for multipart upload")
	}

	bucketUploadID, err := s.bucket.CreateMultipart(ctx, objectKey, mediaType)
	if err != nil {
		return View{}, err
	}

	record, err := s.catalog.ReserveMultipart(ctx, uploads.ReserveParams{
		UploadID: uploadID, OwnerID: ownerID, Filename: filename, MediaType: mediaType,
		Kind: kind, ExpectedSize: size, IdempotencyKey: idempotencyKey,
		ObjectKey: objectKey, MultipartUploadID: bucketUploadID,
	})
	if err != nil {
		// The bucket upload was opened but nothing points at it. Abandoning it
		// would keep being billed for the parts, so close it explicitly.
		_ = s.bucket.AbortMultipart(ctx, objectKey, bucketUploadID)
		return View{}, err
	}
	if record.UploadID != uploadID {
		// The idempotency key matched an earlier reservation, so this call's
		// bucket upload is redundant.
		_ = s.bucket.AbortMultipart(ctx, objectKey, bucketUploadID)
	}
	return s.view(ctx, record)
}

// Status reports where an upload has got to, including which parts the bucket
// already holds — which is what lets an interrupted upload resume.
func (s *Service) Status(ctx context.Context, uploadID, ownerID string) (View, error) {
	record, err := s.catalog.GetOwned(ctx, uploadID, ownerID)
	if err != nil {
		return View{}, err
	}
	return s.view(ctx, record)
}

// SignedPart is one presigned URL handed to the browser.
type SignedPart struct {
	PartNumber int
	URL        string
	ExpiresIn  int
}

// SignParts issues upload URLs for the requested parts.
//
// Parts the bucket already holds are filtered out rather than re-signed: a
// resumed upload asks for everything it has not confirmed, and re-uploading
// what already landed would waste the client's bandwidth.
func (s *Service) SignParts(ctx context.Context, uploadID, ownerID string, partNumbers []int) ([]SignedPart, error) {
	record, err := s.catalog.GetOwned(ctx, uploadID, ownerID)
	if err != nil {
		return nil, err
	}
	if record.MultipartState != uploads.StateUploading {
		return nil, ErrNotUploadable
	}

	expected := expectedParts(record.ExpectedSize, s.settings.PartSize)
	requested := make([]int, 0, len(partNumbers))
	seen := make(map[int]bool, len(partNumbers))
	for _, number := range partNumbers {
		if number < 1 || number > expected {
			return nil, rejected("Requested multipart part is outside the declared file")
		}
		if !seen[number] {
			seen[number] = true
			requested = append(requested, number)
		}
	}
	if len(requested) == 0 {
		return nil, rejected("Requested multipart part is outside the declared file")
	}
	sort.Ints(requested)

	held, err := s.bucket.ListParts(ctx, record.ObjectKey, record.MultipartUploadID)
	if err != nil {
		return nil, err
	}
	uploaded := make(map[int]bool, len(held))
	for _, part := range held {
		uploaded[part.PartNumber] = true
	}

	signed := make([]SignedPart, 0, len(requested))
	for _, number := range requested {
		if uploaded[number] {
			continue
		}
		url, err := s.bucket.PresignUploadPart(
			record.ObjectKey, record.MultipartUploadID, number, s.settings.URLTTL)
		if err != nil {
			return nil, err
		}
		signed = append(signed, SignedPart{
			PartNumber: number, URL: url,
			ExpiresIn: int(s.settings.URLTTL.Seconds()),
		})
	}
	return signed, nil
}

// Complete assembles the uploaded parts into one object and hands it off for
// validation.
//
// Assembly is control plane and belongs here. Looking at the bytes is not: the
// probe reads frame counts through the same OpenCV the pipeline uses, and
// those numbers have to be the ones the pipeline will see. So the object is
// assembled, the row moves to uploaded_unverified, and a worker is asked for a
// verdict — which arrives later, on a callback.
func (s *Service) Complete(ctx context.Context, uploadID, ownerID string, parts []objectstore.Part) (uploads.Record, error) {
	record, err := s.catalog.MarkCompleting(ctx, uploadID, ownerID)
	if errors.Is(err, uploads.ErrNotFound) {
		// Distinguish "no such upload" from "not completable", which the
		// claim's state guard cannot tell apart on its own.
		if _, missing := s.catalog.GetOwned(ctx, uploadID, ownerID); missing != nil {
			return uploads.Record{}, missing
		}
		return uploads.Record{}, ErrNotUploadable
	}
	if err != nil {
		return uploads.Record{}, err
	}

	metadata, err := s.bucket.CompleteMultipart(ctx, record.ObjectKey, record.MultipartUploadID, parts)
	if err != nil {
		// A completion that timed out may still have assembled the object, so
		// ask before assuming the worst — otherwise a slow bucket costs the
		// client every part it uploaded.
		metadata, _ = s.bucket.Head(ctx, record.ObjectKey)
		if metadata == nil || metadata.Size != record.ExpectedSize {
			if _, reopenErr := s.catalog.Reopen(ctx, uploadID, ownerID); reopenErr != nil {
				return uploads.Record{}, reopenErr
			}
			return uploads.Record{}, err
		}
	}

	if metadata.Size != record.ExpectedSize {
		// The assembled object is not the file that was declared. Nothing may
		// read it, so it goes.
		if _, err := s.bucket.Delete(ctx, record.ObjectKey); err != nil {
			return uploads.Record{}, err
		}
		if _, err := s.catalog.MarkAborted(ctx, uploadID, ownerID); err != nil {
			return uploads.Record{}, err
		}
		return uploads.Record{}, rejected("Completed object size does not match the upload declaration")
	}

	assembled := make(map[string]string, len(parts))
	for _, part := range parts {
		assembled[strconv.Itoa(part.PartNumber)] = strings.Trim(part.ETag, `"`)
	}
	stored, err := s.catalog.MarkUploadedUnverified(ctx, uploadID, ownerID, metadata.Size, assembled)
	if err != nil {
		return uploads.Record{}, err
	}

	if s.validator != nil {
		if err := s.validator.Validate(ctx, stored); err != nil {
			// The object is assembled and the row records that. A validation
			// that never started is what the reconciler sweeps for, so this is
			// reported and left rather than failed.
			return stored, ErrValidationNotStarted
		}
	}
	return stored, nil
}

// ErrValidationNotStarted means the object is assembled but no worker was
// asked to look at it. The upload is not lost — it is waiting for the sweep.
var ErrValidationNotStarted = errors.New("multipart: validation could not be started")

// Abort tears the upload down and releases the parts.
func (s *Service) Abort(ctx context.Context, uploadID, ownerID string) (bool, error) {
	record, err := s.catalog.GetOwned(ctx, uploadID, ownerID)
	if err != nil {
		return false, err
	}
	// Already gone: aborting twice is normal on a retry.
	if record.MultipartState == uploads.StateDeleted {
		return true, nil
	}

	switch record.MultipartState {
	case uploads.StateUploading, uploads.StateCompleting:
		// Still open against the bucket, so the parts have to be released or
		// they keep being billed.
		if err := s.bucket.AbortMultipart(ctx, record.ObjectKey, record.MultipartUploadID); err != nil {
			return false, err
		}
	default:
		if record.ObjectKey != "" {
			if _, err := s.bucket.Delete(ctx, record.ObjectKey); err != nil {
				return false, err
			}
		}
	}
	return s.catalog.MarkAborted(ctx, uploadID, ownerID)
}

// view fills in the derived fields a client needs.
func (s *Service) view(ctx context.Context, record uploads.Record) (View, error) {
	view := View{
		UploadID:      record.UploadID,
		PartSize:      s.settings.PartSize,
		ExpectedParts: expectedParts(record.ExpectedSize, s.settings.PartSize),
		State:         record.MultipartState,
		// Non-nil so an upload with nothing uploaded yet serialises as [].
		CompletedParts:  []objectstore.Part{},
		MediaFacts:      record.MediaFacts,
		ValidationError: record.ValidationError,
	}
	if view.State == "" {
		view.State = uploads.StateUploading
	}

	// Only worth asking the bucket while the upload is open; once it is
	// assembled or gone the answer is not meaningful.
	if record.MultipartUploadID == "" ||
		(record.MultipartState != uploads.StateUploading &&
			record.MultipartState != uploads.StateCompleting) {
		return view, nil
	}
	held, err := s.bucket.ListParts(ctx, record.ObjectKey, record.MultipartUploadID)
	if err != nil {
		return View{}, err
	}
	if held != nil {
		view.CompletedParts = held
	}
	return view, nil
}

// expectedParts is ceil(size / partSize), matching Python's math.ceil.
func expectedParts(size, partSize int64) int {
	if size <= 0 || partSize <= 0 {
		return 0
	}
	return int((size + partSize - 1) / partSize)
}

// DefaultVideoExtensions mirrors engine/config.py::SUPPORTED_FORMATS and
// DefaultImageExtensions mirrors _IMAGE_EXTENSIONS in
// backend/storage/multipart_upload.py. Declared here rather than read from the
// environment because the pipeline can only process these — an operator
// widening the list would produce uploads nothing can run.
func DefaultVideoExtensions() map[string]bool {
	return map[string]bool{".mp4": true, ".avi": true, ".mov": true, ".mkv": true}
}

func DefaultImageExtensions() map[string]bool {
	return map[string]bool{".jpg": true, ".jpeg": true, ".png": true}
}
