package jobs

import "testing"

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
// know which artifact states mean that.
func TestExpiredCoversTheStatesWhereTheMediaIsGone(t *testing.T) {
	expired := map[string]bool{
		"expired": true,
		"deleted": true,

		"available": false,
		// Missing is a fault, not a retention outcome: the row says there
		// should be an object and there is not, which is worth surfacing
		// differently from "it aged out as designed".
		"missing": false,
		// No result row yet — the job has not finished.
		"": false,
	}

	for state, want := range expired {
		if got := (Summary{ArtifactState: state}).Expired(); got != want {
			t.Errorf("Summary{ArtifactState: %q}.Expired() = %v, want %v", state, got, want)
		}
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
