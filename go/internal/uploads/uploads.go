// Package uploads is the catalog side of an upload: the row that tracks a file
// from the moment it is declared to the moment it is ready to process.
//
// A port of the multipart half of backend/storage/upload_repository.py. Both
// stacks read and write the same rows during the cutover, so the state machine
// and the guards on each transition have to agree exactly — a transition one
// stack allows and the other does not is an upload that gets stuck.
package uploads

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/DairoJunior/hidevideo/go/internal/ids"
)

// Multipart states, in the order an upload moves through them. The database
// enforces the set (ck_uploads_multipart_state); these are the subset the
// control plane drives.
const (
	StateUploading  = "multipart_uploading"
	StateCompleting = "multipart_completing"
	StateUnverified = "uploaded_unverified"
	StateAvailable  = "available"
	StateRejected   = "rejected"
	StateDeleted    = "deleted"
)

var (
	// ErrNotFound means no upload with that id belongs to that owner. The two
	// are deliberately indistinguishable: an owner mismatch must not be
	// reportable, or upload ids become enumerable.
	ErrNotFound = errors.New("uploads: upload not found")

	// The three admission failures below are rendered straight to the user, so
	// their text is Python's verbatim rather than the conventional
	// "package: reason" — a prefix would be visible in the browser.
	//
	// ErrIdempotencyConflict means the key has already been used for a
	// different file. Reusing it for the same declaration is the point of the
	// key; reusing it for a different one is a client bug worth reporting.
	ErrIdempotencyConflict = errors.New("Idempotency key conflicts with another upload declaration")
	ErrTooManyIncomplete   = errors.New("Too many incomplete uploads for this account")
	ErrStorageQuota        = errors.New("Storage quota exceeded")
)

// reserveLock is the advisory lock the Python repository takes around the
// quota check and the insert. Same number, because the two stacks have to
// serialise against each other, not just against themselves — otherwise two
// concurrent reservations, one per stack, both see the quota as free.
const reserveLock = 884213

// Record is the projection every caller works with, matching the dict
// backend/storage/upload_repository.py::_record builds.
type Record struct {
	UploadID       string
	OwnerID        string
	Filename       string
	MediaType      string
	Path           string
	ObjectKey      string
	StorageBackend string
	Kind           string
	State          string

	Size         int64
	ExpectedSize int64
	ReceivedSize int64

	IdempotencyKey    string
	MultipartUploadID string
	MultipartState    string
	MultipartParts    map[string]string
	ValidationError   string
	MediaFacts        map[string]any
}

// Declaration is what a client said it was going to upload. An idempotency key
// only reuses a reservation when the declaration matches.
type Declaration struct {
	Filename     string
	ExpectedSize int64
	Kind         string
}

func (r Record) Declaration() Declaration {
	return Declaration{Filename: r.Filename, ExpectedSize: r.ExpectedSize, Kind: r.Kind}
}

// Limits are the admission controls, read from the same environment the Python
// app reads so the two agree on what they will accept.
type Limits struct {
	MaxIncompletePerUser int
	MaxTotalStorageBytes int64
	Retention            time.Duration
}

// Store performs the catalog reads and writes.
type Store struct {
	pool           *pgxpool.Pool
	limits         Limits
	storageBackend string
	now            func() time.Time
}

func NewStore(pool *pgxpool.Pool, limits Limits, storageBackend string) *Store {
	return &Store{
		pool:           pool,
		limits:         limits,
		storageBackend: storageBackend,
		now:            func() time.Time { return time.Now().UTC() },
	}
}

// columns is shared by every read so one scanner serves them all.
const columns = `id, owner_id, original_filename, media_type, storage_path, object_key,
                 storage_backend, kind, state, byte_size, expected_size, received_size,
                 idempotency_key, multipart_upload_id, multipart_state, multipart_parts,
                 validation_error, media_facts`

type scanner interface{ Scan(dest ...any) error }

func scanRecord(row scanner) (Record, error) {
	var (
		record         Record
		objectKey      *string
		storageBackend *string
		expectedSize   *int64
		idempotency    *string
		multipartID    *string
		multipartState *string
		validationErr  *string
		parts          []byte
		facts          []byte
	)
	if err := row.Scan(
		&record.UploadID, &record.OwnerID, &record.Filename, &record.MediaType,
		&record.Path, &objectKey, &storageBackend, &record.Kind, &record.State,
		&record.Size, &expectedSize, &record.ReceivedSize, &idempotency,
		&multipartID, &multipartState, &parts, &validationErr, &facts,
	); err != nil {
		return Record{}, err
	}

	record.ObjectKey = deref(objectKey)
	record.StorageBackend = deref(storageBackend)
	record.IdempotencyKey = deref(idempotency)
	record.MultipartUploadID = deref(multipartID)
	record.MultipartState = deref(multipartState)
	record.ValidationError = deref(validationErr)
	if expectedSize != nil {
		record.ExpectedSize = *expectedSize
	}

	// multipart_parts is a JSONB map of part number (as a string key, which is
	// what JSON requires) to ETag.
	record.MultipartParts = map[string]string{}
	if len(parts) > 0 {
		if err := json.Unmarshal(parts, &record.MultipartParts); err != nil {
			return Record{}, fmt.Errorf("uploads: multipart_parts is not a string map: %w", err)
		}
	}
	record.MediaFacts = map[string]any{}
	if len(facts) > 0 {
		if err := json.Unmarshal(facts, &record.MediaFacts); err != nil {
			return Record{}, fmt.Errorf("uploads: media_facts is not an object: %w", err)
		}
	}
	return record, nil
}

// ReserveParams is what ReserveMultipart needs to create the row.
type ReserveParams struct {
	UploadID          string
	OwnerID           string
	Filename          string
	MediaType         string
	Kind              string
	ExpectedSize      int64
	IdempotencyKey    string
	ObjectKey         string
	MultipartUploadID string
}

// ReserveMultipart admits an upload and records it.
//
// The whole body runs under an advisory lock, matching Python: the quota is
// read and the row written in one transaction, so two concurrent reservations
// cannot both see room for the last megabyte. The idempotency check is inside
// the lock for the same reason — two retries of the same request must produce
// one row, not two.
func (s *Store) ReserveMultipart(ctx context.Context, params ReserveParams) (Record, error) {
	if !ids.IsUUID(params.OwnerID) || !ids.IsUUID(params.UploadID) {
		return Record{}, ErrNotFound
	}
	now := s.now()

	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return Record{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()

	if _, err := tx.Exec(ctx, `select pg_advisory_xact_lock($1)`, reserveLock); err != nil {
		return Record{}, err
	}

	existing, err := scanRecord(tx.QueryRow(ctx, `
		select `+columns+`
		  from hidevideo.uploads
		 where owner_id = $1 and idempotency_key = $2`,
		params.OwnerID, params.IdempotencyKey))
	switch {
	case err == nil:
		// A retry. Same declaration means the same reservation; a different
		// one means the client reused a key it should not have.
		if existing.Declaration() != (Declaration{
			Filename: params.Filename, ExpectedSize: params.ExpectedSize, Kind: params.Kind,
		}) {
			return Record{}, ErrIdempotencyConflict
		}
		return existing, tx.Commit(ctx)
	case errors.Is(err, pgx.ErrNoRows):
	default:
		return Record{}, err
	}

	// Reserved bytes count an in-flight upload at what it *declared*, not at
	// what has arrived — otherwise a user could start unlimited uploads that
	// each look free until they land.
	//
	// Both quotas ignore anything already past its retention window. Without
	// that, a row the sweeps cannot see is charged for forever: three of them
	// and the account is refused every further upload with a message about
	// incomplete uploads, permanently and with nothing a user can do about it.
	// This is defence in depth against a stranding this package has not thought
	// of yet, and it is deliberately independent of any particular sweep
	// actually running.
	var reserved int64
	if err := tx.QueryRow(ctx, `
		select coalesce(sum(case when state = 'missing' then expected_size else byte_size end), 0)
		  from hidevideo.uploads
		 where state in ('missing', 'available')
		   and (expires_at is null or expires_at > $1)`, now).Scan(&reserved); err != nil {
		return Record{}, err
	}
	var incomplete int
	if err := tx.QueryRow(ctx, `
		select count(*) from hidevideo.uploads
		 where owner_id = $1 and state = 'missing'
		   and (expires_at is null or expires_at > $2)`,
		params.OwnerID, now).Scan(&incomplete); err != nil {
		return Record{}, err
	}
	if incomplete >= s.limits.MaxIncompletePerUser {
		return Record{}, ErrTooManyIncomplete
	}
	if reserved+params.ExpectedSize > s.limits.MaxTotalStorageBytes {
		return Record{}, ErrStorageQuota
	}

	record, err := scanRecord(tx.QueryRow(ctx, `
		insert into hidevideo.uploads
			(id, owner_id, kind, original_filename, media_type, storage_path, object_key,
			 storage_backend, byte_size, expected_size, received_size, content_hash,
			 media_facts, state, idempotency_key, multipart_upload_id, multipart_state,
			 multipart_parts, created_at, updated_at, expires_at)
		values ($1, $2, $3, $4, $5, $6, $7, $8, 0, $9, 0, $10, '{}'::jsonb, 'missing',
		        $11, $12, $13, '{}'::jsonb, $14, $14, $15)
		returning `+columns,
		params.UploadID, params.OwnerID, params.Kind, params.Filename, params.MediaType,
		// storage_path is NOT NULL and unique; the Python repository writes
		// this "r2:<key>" form for a direct upload, which has no local file.
		"r2:"+params.ObjectKey, params.ObjectKey, s.storageBackend, params.ExpectedSize,
		// content_hash is NOT NULL and only known after validation.
		zeroDigest, params.IdempotencyKey, params.MultipartUploadID, StateUploading,
		now, now.Add(s.limits.Retention)))
	if err != nil {
		return Record{}, err
	}
	return record, tx.Commit(ctx)
}

// zeroDigest is the placeholder content_hash for a row whose bytes have not
// arrived yet. The column is NOT NULL and sized for a sha256.
const zeroDigest = "0000000000000000000000000000000000000000000000000000000000000000"

// GetAny reads an upload without an owner check.
//
// Only for the admin path in POST /api/process, which mirrors Python's
// "admins may process anyone's upload". Every other caller must use GetOwned —
// this one is why that distinction is worth keeping explicit.
func (s *Store) GetAny(ctx context.Context, uploadID string) (Record, error) {
	if !ids.IsUUID(uploadID) {
		return Record{}, ErrNotFound
	}
	record, err := scanRecord(s.pool.QueryRow(ctx, `
		select `+columns+`
		  from hidevideo.uploads
		 where id = $1`, uploadID))
	if errors.Is(err, pgx.ErrNoRows) {
		return Record{}, ErrNotFound
	}
	return record, err
}

// GetByIdempotency finds an earlier reservation made with the same key, so a
// retried request returns the original upload instead of starting a second.
func (s *Store) GetByIdempotency(ctx context.Context, ownerID, key string) (Record, error) {
	if !ids.IsUUID(ownerID) || key == "" {
		return Record{}, ErrNotFound
	}
	record, err := scanRecord(s.pool.QueryRow(ctx, `
		select `+columns+`
		  from hidevideo.uploads
		 where owner_id = $1 and idempotency_key = $2`, ownerID, key))
	if errors.Is(err, pgx.ErrNoRows) {
		return Record{}, ErrNotFound
	}
	return record, err
}

// GetOwned reads an upload that belongs to the caller.
func (s *Store) GetOwned(ctx context.Context, uploadID, ownerID string) (Record, error) {
	if !ids.IsUUID(uploadID) || !ids.IsUUID(ownerID) {
		return Record{}, ErrNotFound
	}
	record, err := scanRecord(s.pool.QueryRow(ctx, `
		select `+columns+`
		  from hidevideo.uploads
		 where id = $1 and owner_id = $2`, uploadID, ownerID))
	if errors.Is(err, pgx.ErrNoRows) {
		return Record{}, ErrNotFound
	}
	return record, err
}

// transition applies a state change that is only legal from one prior state.
//
// The guard is in the WHERE clause rather than checked first: two concurrent
// completions would otherwise both read "uploading" and both proceed.
func (s *Store) transition(ctx context.Context, uploadID, ownerID, from, to string, extra string, args ...any) (Record, error) {
	if !ids.IsUUID(uploadID) || !ids.IsUUID(ownerID) {
		return Record{}, ErrNotFound
	}
	params := append([]any{uploadID, ownerID, from, to, s.now()}, args...)
	record, err := scanRecord(s.pool.QueryRow(ctx, `
		update hidevideo.uploads
		   set multipart_state = $4, updated_at = $5`+extra+`
		 where id = $1 and owner_id = $2 and multipart_state = $3
		returning `+columns, params...))
	if errors.Is(err, pgx.ErrNoRows) {
		return Record{}, ErrNotFound
	}
	return record, err
}

// MarkCompleting claims the upload for completion. Returns ErrNotFound when it
// is not in the uploading state, which the caller turns into "not completable"
// after checking the upload exists at all.
func (s *Store) MarkCompleting(ctx context.Context, uploadID, ownerID string) (Record, error) {
	return s.transition(ctx, uploadID, ownerID, StateUploading, StateCompleting, "")
}

// Reopen puts a failed completion back, so the client can retry rather than
// losing the parts it already uploaded.
func (s *Store) Reopen(ctx context.Context, uploadID, ownerID string) (Record, error) {
	return s.transition(ctx, uploadID, ownerID, StateCompleting, StateUploading, "")
}

// MarkUploadedUnverified records the assembled object.
//
// The two columns answer two different questions and this sets both. `state`
// says whether the bytes exist and may be read: they do, so it becomes
// 'available'. `multipart_state` says whether anyone has opened the file: no
// one has, so it stays 'uploaded_unverified' until a worker's verdict lands.
//
// `state` used to be left at 'missing' here, which was simply false — an
// assembled object is not missing — and it was load-bearing in two ways that
// had nothing to do with validation. ReserveMultipart counts 'missing' rows
// against MaxIncompletePerUser and sums their expected_size against the
// storage cap, and none of the retention sweeps in
// backend/storage/upload_repository.py match this row shape. So an upload
// whose verdict never arrived consumed one of the account's three slots
// forever, with nothing in the system able to reclaim it. Callers that need
// the verdict check multipart_state; see readableUpload and POST /api/process.
func (s *Store) MarkUploadedUnverified(ctx context.Context, uploadID, ownerID string, size int64, parts map[string]string) (Record, error) {
	encoded, err := json.Marshal(parts)
	if err != nil {
		return Record{}, err
	}
	return s.transition(ctx, uploadID, ownerID, StateCompleting, StateUnverified,
		`, state = 'available', byte_size = $6, received_size = $6,
		   multipart_parts = $7, upload_completed_at = $5`,
		size, encoded)
}

// MarkAborted tears the upload down from whatever state it is in.
func (s *Store) MarkAborted(ctx context.Context, uploadID, ownerID string) (bool, error) {
	if !ids.IsUUID(uploadID) || !ids.IsUUID(ownerID) {
		return false, nil
	}
	tag, err := s.pool.Exec(ctx, `
		update hidevideo.uploads
		   set state = 'deleted', multipart_state = $3, updated_at = $4
		 where id = $1 and owner_id = $2`,
		uploadID, ownerID, StateDeleted, s.now())
	if err != nil {
		return false, err
	}
	return tag.RowsAffected() == 1, nil
}

func deref(value *string) string {
	if value == nil {
		return ""
	}
	return *value
}
