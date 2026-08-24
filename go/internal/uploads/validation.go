package uploads

import (
	"context"
	"encoding/json"
	"time"

	"github.com/DairoJunior/hidevideo/go/internal/ids"
)

// Verdict is what a validation worker reports back.
type Verdict struct {
	ByteSize   int64
	Checksum   string
	MediaFacts map[string]any
}

// MarkAvailable records a passed validation and opens the upload for use.
//
// Guarded on uploaded_unverified so a repeated verdict — Beam retries a task
// whose callback did not land — is a no-op rather than a second write. Reports
// whether it applied, so the callback can answer honestly without treating a
// retry as an error.
func (s *Store) MarkAvailable(ctx context.Context, uploadID string, verdict Verdict) (bool, error) {
	if !ids.IsUUID(uploadID) {
		return false, ErrNotFound
	}
	facts, err := json.Marshal(orEmpty(verdict.MediaFacts))
	if err != nil {
		return false, err
	}
	now := s.now()

	tag, err := s.pool.Exec(ctx, `
		update hidevideo.uploads
		   set state = 'available',
		       multipart_state = $2,
		       byte_size = $3,
		       received_size = $3,
		       content_hash = $4,
		       media_facts = $5,
		       validation_error = null,
		       updated_at = $6
		 where id = $1 and multipart_state = $7`,
		uploadID, StateAvailable, verdict.ByteSize, verdict.Checksum, facts, now, StateUnverified)
	if err != nil {
		return false, err
	}
	return tag.RowsAffected() == 1, nil
}

// MarkValidationFailed records a rejected upload.
//
// The bytes failed validation, so the row is closed as well as marked: nothing
// may read them, and the worker has already deleted the object.
func (s *Store) MarkValidationFailed(ctx context.Context, uploadID, reason string) (bool, error) {
	if !ids.IsUUID(uploadID) {
		return false, ErrNotFound
	}
	if len(reason) > 500 {
		reason = reason[:500]
	}
	now := s.now()

	tag, err := s.pool.Exec(ctx, `
		update hidevideo.uploads
		   set state = 'deleted',
		       multipart_state = $2,
		       validation_error = $3,
		       updated_at = $4
		 where id = $1 and multipart_state = $5`,
		uploadID, StateRejected, reason, now, StateUnverified)
	if err != nil {
		return false, err
	}
	return tag.RowsAffected() == 1, nil
}

// Unvalidated is an upload whose verdict never arrived.
type Unvalidated struct {
	UploadID     string
	OwnerID      string
	ObjectKey    string
	Kind         string
	ExpectedSize int64
	Seen         time.Time
}

// FindUnvalidated returns uploads that have been sitting assembled but
// unverified for longer than the cutoff.
//
// A lost validation verdict is the one failure that strands an upload
// permanently: the bytes are in the bucket, the row says unverified, and
// nothing will ever move it. The sweep is the same backstop the jobs get.
func (s *Store) FindUnvalidated(ctx context.Context, before time.Time, limit int) ([]Unvalidated, error) {
	rows, err := s.pool.Query(ctx, `
		select id, owner_id, coalesce(object_key, ''), kind, coalesce(expected_size, 0), updated_at
		  from hidevideo.uploads
		 where multipart_state = $1 and updated_at < $2
		 order by updated_at
		 limit $3`, StateUnverified, before, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var out []Unvalidated
	for rows.Next() {
		var item Unvalidated
		if err := rows.Scan(&item.UploadID, &item.OwnerID, &item.ObjectKey,
			&item.Kind, &item.ExpectedSize, &item.Seen); err != nil {
			return nil, err
		}
		out = append(out, item)
	}
	return out, rows.Err()
}

// TouchValidation bumps updated_at so a re-dispatched validation is not swept
// again on the very next pass. Conditional on the row not having moved, so a
// verdict that arrived in the meantime wins.
func (s *Store) TouchValidation(ctx context.Context, uploadID string, seen time.Time) (bool, error) {
	tag, err := s.pool.Exec(ctx, `
		update hidevideo.uploads set updated_at = $3
		 where id = $1 and multipart_state = $2 and updated_at = $4`,
		uploadID, StateUnverified, s.now(), seen)
	if err != nil {
		return false, err
	}
	return tag.RowsAffected() == 1, nil
}

func orEmpty(facts map[string]any) map[string]any {
	if facts == nil {
		return map[string]any{}
	}
	return facts
}
