package httpapi

import (
	"encoding/json"
	"errors"
	"net/http"
	"strings"
	"testing"
	"time"

	"github.com/DairoJunior/hidevideo/go/internal/jobs"
	"github.com/DairoJunior/hidevideo/go/internal/users"
)

var (
	queuedAt    = time.Unix(1_700_000_000, 0).UTC()
	completedAt = time.Unix(1_700_000_432, 0).UTC()
)

// finishedSummary is a completed job owned by `owner`, with its media still
// present.
func finishedSummary(owner string) jobs.Summary {
	done := completedAt
	return jobs.Summary{
		ID: testJobID, OwnerID: owner, ModuleID: "hide_video_1", State: "completed",
		Percent: 100, Filename: "campanha-verao.mp4", Kind: "video",
		QueuedAt: queuedAt, CompletedAt: &done, ArtifactState: "available",
	}
}

func TestJobListReturnsTheCallersOwnJobsAndCounts(t *testing.T) {
	regular := testUser(t, regularID, "regular", users.RoleUser)
	h := newAuthHarness(t, regular)
	h.jobs.summaries = []jobs.Summary{finishedSummary(regularID)}
	h.jobs.counts = jobs.Counts{Total: 3, Active: 1, ThisMonth: 2}

	res, body := h.call(t, http.MethodGet, "/api/jobs", nil,
		withCookie("adv_session", h.token(t, regular, nil)))

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
	}

	list, _ := body["jobs"].([]any)
	if len(list) != 1 {
		t.Fatalf("jobs: got %v", body["jobs"])
	}
	first, _ := list[0].(map[string]any)
	if first["job_id"] != testJobID || first["module_id"] != "hide_video_1" {
		t.Errorf("row: got %v", first)
	}
	if first["filename"] != "campanha-verao.mp4" || first["status"] != "completed" {
		t.Errorf("row: got %v", first)
	}
	// Plain integer, unlike /api/status's Python-parity "100.0".
	if first["percent"] != 100.0 {
		t.Errorf("percent: got %v", first["percent"])
	}
	if first["expired"] != false {
		t.Errorf("an available artifact is not expired, got %v", first["expired"])
	}

	counts, _ := body["counts"].(map[string]any)
	if counts["total"] != 3.0 || counts["active"] != 1.0 || counts["this_month"] != 2.0 {
		t.Errorf("counts: got %v", counts)
	}

	// The list is always scoped to the caller, which is the whole access
	// control on this route — there is no ownership filter afterwards.
	if len(h.jobs.listCalls) != 1 || h.jobs.listCalls[0].ownerID != regularID {
		t.Errorf("List should be called with the caller's own id, got %v", h.jobs.listCalls)
	}
}

// An admin opening their history gets their own work, not everyone's. The
// whole-queue view is /api/admin/workers, a different question.
func TestJobListIsScopedToTheCallerEvenForAdmins(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)

	h.call(t, http.MethodGet, "/api/jobs", nil,
		withCookie("adv_session", h.token(t, admin, nil)))

	if len(h.jobs.listCalls) != 1 || h.jobs.listCalls[0].ownerID != adminID {
		t.Errorf("an admin's list should still be their own, got %v", h.jobs.listCalls)
	}
}

func TestJobListPaging(t *testing.T) {
	regular := testUser(t, regularID, "regular", users.RoleUser)

	for _, tc := range []struct {
		name          string
		query         string
		limit, offset int
	}{
		{"defaults when absent", "", 25, 0},
		{"passes both through", "?limit=10&offset=20", 10, 20},
		// A hand-edited URL should not be an error page; it falls back.
		{"falls back on nonsense", "?limit=abc&offset=-", 25, 0},
	} {
		t.Run(tc.name, func(t *testing.T) {
			h := newAuthHarness(t, regular)
			h.call(t, http.MethodGet, "/api/jobs"+tc.query, nil,
				withCookie("adv_session", h.token(t, regular, nil)))

			got := h.jobs.listCalls[0]
			if got.limit != tc.limit || got.offset != tc.offset {
				t.Errorf("paging: got limit=%d offset=%d, want %d/%d",
					got.limit, got.offset, tc.limit, tc.offset)
			}
		})
	}
}

func TestJobListReportsAnEmptyHistoryAsAnArray(t *testing.T) {
	regular := testUser(t, regularID, "regular", users.RoleUser)
	h := newAuthHarness(t, regular)

	raw := h.raw(t, http.MethodGet, "/api/jobs", nil,
		withCookie("adv_session", h.token(t, regular, nil)))

	// null here would make every caller guard before iterating.
	if !strings.Contains(raw, `"jobs":[]`) {
		t.Errorf("an empty history should serialise as [], got %s", raw)
	}
}

func TestJobDetailIsIDORSafe(t *testing.T) {
	regular := testUser(t, regularID, "regular", users.RoleUser)
	h := newAuthHarness(t, regular)
	// The job exists, and belongs to somebody else.
	h.jobs.detail = jobs.Detail{Summary: finishedSummary(adminID)}

	res, body := h.call(t, http.MethodGet, "/api/jobs/"+testJobID, nil,
		withCookie("adv_session", h.token(t, regular, nil)))

	if res.StatusCode != http.StatusNotFound {
		t.Fatalf("status: got %d, want 404 (%v)", res.StatusCode, body)
	}
	// The same wording a missing job gets: anything else confirms it exists.
	if body["detail"] != notFoundMessage(testJobID) {
		t.Errorf("detail: got %v", body["detail"])
	}
}

func TestJobDetailLetsAnAdminReadAnyJob(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)
	h.jobs.detail = jobs.Detail{Summary: finishedSummary(regularID)}

	res, body := h.call(t, http.MethodGet, "/api/jobs/"+testJobID, nil,
		withCookie("adv_session", h.token(t, admin, nil)))

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
	}
	if body["job_id"] != testJobID {
		t.Errorf("body: got %v", body)
	}
}

// The media is gone but the record is not: the row the history screen draws
// differently, because the parameters can still be reused.
func TestExpiredArtifactsAreReportedAsExpired(t *testing.T) {
	regular := testUser(t, regularID, "regular", users.RoleUser)

	for _, tc := range []struct {
		state string
		want  bool
	}{
		{"available", false},
		{"expired", true},
		{"deleted", true},
		{"missing", false},
		{"", false},
	} {
		t.Run("artifact_state="+tc.state, func(t *testing.T) {
			h := newAuthHarness(t, regular)
			summary := finishedSummary(regularID)
			summary.ArtifactState = tc.state
			h.jobs.summaries = []jobs.Summary{summary}

			_, body := h.call(t, http.MethodGet, "/api/jobs", nil,
				withCookie("adv_session", h.token(t, regular, nil)))

			list, _ := body["jobs"].([]any)
			first, _ := list[0].(map[string]any)
			if first["expired"] != tc.want {
				t.Errorf("expired: got %v, want %v", first["expired"], tc.want)
			}
		})
	}
}

// A retention deadline that has passed counts even when nothing has written
// that down yet — which is the ordinary state of an old job, since no sweeper
// flips artifact_state on expiry. The clock is the harness's, so the boundary
// is fixed rather than whatever time the suite runs at.
func TestAPastDeadlineIsReportedAsExpired(t *testing.T) {
	regular := testUser(t, regularID, "regular", users.RoleUser)
	h := newAuthHarness(t, regular)

	past := h.now.Add(-time.Hour)
	summary := finishedSummary(regularID)
	summary.ArtifactState = "available"
	summary.ExpiresAt = &past
	h.jobs.summaries = []jobs.Summary{summary}

	_, body := h.call(t, http.MethodGet, "/api/jobs", nil,
		withCookie("adv_session", h.token(t, regular, nil)))

	list, _ := body["jobs"].([]any)
	first, _ := list[0].(map[string]any)
	if first["expired"] != true {
		t.Errorf("a job past its retention deadline should read as expired, got %v", first)
	}
	// The state column is still reported as it stands: the screen shows what
	// the row says as well as what it means.
	if first["artifact_state"] != "available" {
		t.Errorf("artifact_state should be passed through unchanged, got %v", first["artifact_state"])
	}
}

// The config echo is the one place a stored free-text value reaches a screen,
// so it goes through the same masking every other payload does.
func TestJobDetailConfigMasksModelNamesForRegularUsers(t *testing.T) {
	regular := testUser(t, regularID, "regular", users.RoleUser)
	h := newAuthHarness(t, regular)
	h.jobs.detail = jobs.Detail{
		Summary: finishedSummary(regularID),
		Config:  map[string]any{"target_model": "yolo", "note": "atacando YOLOv8n com PGD"},
	}

	_, body := h.call(t, http.MethodGet, "/api/jobs/"+testJobID, nil,
		withCookie("adv_session", h.token(t, regular, nil)))

	raw, _ := json.Marshal(body)
	for _, secret := range []string{"YOLOv8n", "PGD"} {
		if strings.Contains(string(raw), secret) {
			t.Errorf("the detail payload leaked %q: %s", secret, raw)
		}
	}
}

func TestJobDetailGivesAdminsTheRealConfig(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)
	h.jobs.detail = jobs.Detail{
		Summary: finishedSummary(adminID),
		Config:  map[string]any{"note": "atacando YOLOv8n com PGD"},
	}

	_, body := h.call(t, http.MethodGet, "/api/jobs/"+testJobID, nil,
		withCookie("adv_session", h.token(t, admin, nil)))

	raw, _ := json.Marshal(body)
	if !strings.Contains(string(raw), "YOLOv8n") {
		t.Errorf("an admin should see the real names, got %s", raw)
	}
}

func TestJobHistoryRequiresAuthentication(t *testing.T) {
	h := newAuthHarness(t)

	for _, path := range []string{"/api/jobs", "/api/jobs/" + testJobID} {
		res, _ := h.call(t, http.MethodGet, path, nil)
		if res.StatusCode != http.StatusUnauthorized {
			t.Errorf("%s: got %d, want 401", path, res.StatusCode)
		}
	}
}

func TestJobHistoryHandlesAStoreFailure(t *testing.T) {
	regular := testUser(t, regularID, "regular", users.RoleUser)

	for _, path := range []string{"/api/jobs", "/api/jobs/" + testJobID} {
		h := newAuthHarness(t, regular)
		h.jobs.err = errors.New("connection refused")

		res, body := h.call(t, http.MethodGet, path, nil,
			withCookie("adv_session", h.token(t, regular, nil)))

		if res.StatusCode != http.StatusInternalServerError {
			t.Errorf("%s: got %d, want 500", path, res.StatusCode)
		}
		// The reason stays in the log, not in the response.
		if detail, _ := body["detail"].(string); strings.Contains(detail, "connection refused") {
			t.Errorf("%s: the store's error reached the client: %v", path, detail)
		}
	}
}
