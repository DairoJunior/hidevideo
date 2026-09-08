package jobs

import (
	"testing"
	"time"
)

// The ceiling is the point: an unbounded limit arriving from a query string is
// a way to make the database do arbitrary work per request.
func TestPageBoundsClampsToASafeRange(t *testing.T) {
	for _, tc := range []struct {
		name                  string
		limit, offset         int
		wantLimit, wantOffset int
	}{
		{"a usable page passes through", 10, 20, 10, 20},
		{"the ceiling itself is allowed", MaxPageSize, 0, MaxPageSize, 0},
		{"above the ceiling falls back", MaxPageSize + 1, 0, DefaultPageSize, 0},
		{"a huge limit falls back", 1_000_000, 0, DefaultPageSize, 0},
		{"zero means unspecified", 0, 0, DefaultPageSize, 0},
		{"negative is not a page size", -5, 0, DefaultPageSize, 0},
		{"a negative offset is the first page", 10, -1, 10, 0},
	} {
		t.Run(tc.name, func(t *testing.T) {
			limit, offset := pageBounds(tc.limit, tc.offset)
			if limit != tc.wantLimit || offset != tc.wantOffset {
				t.Errorf("pageBounds(%d, %d) = %d, %d; want %d, %d",
					tc.limit, tc.offset, limit, offset, tc.wantLimit, tc.wantOffset)
			}
		})
	}
}

// "The media is gone" is decided here so that each screen does not have to
// know which artifact states mean that — and so that a deadline that has
// passed counts even though nothing has got around to writing it down.
func TestExpiredCoversBothWaysTheMediaGoes(t *testing.T) {
	now := time.Date(2026, 9, 7, 12, 0, 0, 0, time.UTC)
	past := now.Add(-time.Hour)
	future := now.Add(time.Hour)

	for _, tc := range []struct {
		name      string
		state     string
		expiresAt *time.Time
		want      bool
	}{
		{"available and well within retention", "available", &future, false},
		// The case the local stack is full of: nothing sweeps these, so the row
		// still says available long after the object was due to be collected.
		{"available but past its deadline", "available", &past, true},
		{"explicitly expired", "expired", &future, true},
		{"deleted", "deleted", &future, true},
		// A fault rather than a retention outcome: the row says there should be
		// an object and there is not, which is worth reporting differently from
		// "it aged out as designed".
		{"missing", "missing", &future, false},
		// A local run keeps nothing in a bucket, so it has no retention clock.
		{"no deadline at all", "available", nil, false},
		// No result row yet — the job has not finished.
		{"no result row", "", nil, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			summary := Summary{ArtifactState: tc.state, ExpiresAt: tc.expiresAt}
			if got := summary.Expired(now); got != tc.want {
				t.Errorf("Expired() = %v, want %v", got, tc.want)
			}
		})
	}
}

// The boundary is exact rather than fuzzy: a job is gone once its deadline has
// passed, not once it is comfortably past.
func TestExpiryBoundaryIsTheDeadlineItself(t *testing.T) {
	deadline := time.Date(2026, 9, 7, 12, 0, 0, 0, time.UTC)
	summary := Summary{ArtifactState: "available", ExpiresAt: &deadline}

	if summary.Expired(deadline) {
		t.Error("at the deadline the media is still there")
	}
	if !summary.Expired(deadline.Add(time.Nanosecond)) {
		t.Error("a moment after the deadline it is not")
	}
}

// The caller must answer 404 rather than 403 when this is false; a 403 would
// confirm the job exists, which is enough to enumerate other people's work.
func TestSummaryVisibleTo(t *testing.T) {
	const owner, stranger = "owner-id", "stranger-id"
	summary := Summary{OwnerID: owner}

	if !summary.VisibleTo(owner, false) {
		t.Error("an owner should see their own job")
	}
	if summary.VisibleTo(stranger, false) {
		t.Error("a stranger must not see someone else's job")
	}
	if !summary.VisibleTo(stranger, true) {
		t.Error("an admin should see any job")
	}
}
