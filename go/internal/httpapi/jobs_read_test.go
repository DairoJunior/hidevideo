package httpapi

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"strings"
	"sync"
	"testing"

	"github.com/DairoJunior/hidevideo/go/internal/jobs"
	"github.com/DairoJunior/hidevideo/go/internal/users"
)

// fakeJobReader stands in for the store. Guarded by a mutex because the stream
// tests mutate it from the test goroutine while a handler reads it.
type fakeJobReader struct {
	mu       sync.Mutex
	snapshot jobs.Snapshot
	err      error
	reads    int

	// The history side. Separate fields from `snapshot` because the two views
	// are populated independently by the tests that use them.
	summaries []jobs.Summary
	counts    jobs.Counts
	detail    jobs.Detail
	listCalls []listCall
}

// listCall records the paging arguments, which is the half of List worth
// asserting on: a handler that silently ignored `limit` would still pass a
// test that only looked at the rows coming back.
type listCall struct {
	ownerID string
	limit   int
	offset  int
}

func (f *fakeJobReader) Get(context.Context, string) (jobs.Snapshot, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.reads++
	if f.err != nil {
		return jobs.Snapshot{}, f.err
	}
	return f.snapshot, nil
}

func (f *fakeJobReader) List(_ context.Context, ownerID string, limit, offset int) ([]jobs.Summary, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.listCalls = append(f.listCalls, listCall{ownerID: ownerID, limit: limit, offset: offset})
	if f.err != nil {
		return nil, f.err
	}
	return f.summaries, nil
}

func (f *fakeJobReader) CountFor(context.Context, string) (jobs.Counts, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	if f.err != nil {
		return jobs.Counts{}, f.err
	}
	return f.counts, nil
}

func (f *fakeJobReader) GetDetail(context.Context, string) (jobs.Detail, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.reads++
	if f.err != nil {
		return jobs.Detail{}, f.err
	}
	return f.detail, nil
}

func (f *fakeJobReader) set(mutate func(*jobs.Snapshot)) {
	f.mu.Lock()
	defer f.mu.Unlock()
	mutate(&f.snapshot)
}

func (f *fakeJobReader) fail(err error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.err = err
}

const testJobID = "7c9e6679-7425-40de-944b-e07fc1f90ae7"

func runningJob(ownerID string) jobs.Snapshot {
	return jobs.Snapshot{
		ID: testJobID, OwnerID: ownerID, UploadID: "upload-1", State: "processing",
		Percent: 40, Stage: "PGD step 4/20", Message: "atacando YOLOv8n",
		ProcessedFrames: 8, TotalFrames: 20,
	}
}

func strptr(value string) *string { return &value }

// --- /api/status ----------------------------------------------------------

func TestStatusForAnAdminCarriesTheRealStage(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)
	h.jobs.set(func(s *jobs.Snapshot) { *s = runningJob(regularID) })

	res, body := h.call(t, http.MethodGet, "/api/status/"+testJobID, nil,
		withCookie("adv_session", h.token(t, admin, nil)))

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
	}
	progress, _ := body["progress"].(map[string]any)
	if progress["stage"] != "PGD step 4/20" || progress["message"] != "atacando YOLOv8n" {
		t.Errorf("an admin should see the real stage, got %v", progress)
	}
	if progress["frame_current"] != 8.0 || progress["frame_total"] != 20.0 {
		t.Errorf("frames: got %v", progress)
	}
	// An admin may read any job, not only their own.
	if body["job_id"] != testJobID || body["status"] != "processing" {
		t.Errorf("body: got %v", body)
	}
}

// The masking is the product's confidentiality boundary, so it is asserted on
// the wire rather than only on the labels package.
func TestStatusMasksTheStageForRegularUsers(t *testing.T) {
	regular := testUser(t, regularID, "regular", users.RoleUser)
	h := newAuthHarness(t, regular)
	h.jobs.set(func(s *jobs.Snapshot) { *s = runningJob(regularID) })

	res, body := h.call(t, http.MethodGet, "/api/status/"+testJobID, nil,
		withCookie("adv_session", h.token(t, regular, nil)))

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
	}
	progress, _ := body["progress"].(map[string]any)
	if progress["stage"] != "Inserindo elementos de proteção" {
		t.Errorf("stage: got %v", progress["stage"])
	}
	if progress["message"] != progress["stage"] {
		t.Errorf("message should match the generic stage, got %v", progress["message"])
	}
	raw, _ := json.Marshal(body)
	for _, secret := range []string{"PGD", "YOLO"} {
		if strings.Contains(string(raw), secret) {
			t.Errorf("the status payload leaked %q: %s", secret, raw)
		}
	}
}

// Python casts progress_percent to a float, so an operator diffing the two
// stacks during the cutover should see 40.0 on both.
func TestStatusPercentIsSerialisedAsAFloat(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)
	h.jobs.set(func(s *jobs.Snapshot) { *s = runningJob(adminID) })

	rec := h.raw(t, http.MethodGet, "/api/status/"+testJobID, nil,
		withCookie("adv_session", h.token(t, admin, nil)))

	if !strings.Contains(rec, `"percent":40.0`) {
		t.Errorf("percent should serialise as 40.0, got %s", rec)
	}
}

// A job that exists but belongs to someone else must be indistinguishable from
// one that does not exist — otherwise ids can be probed for other users' work.
func TestJobReadsAreIDORSafe(t *testing.T) {
	regular := testUser(t, regularID, "regular", users.RoleUser)

	for _, path := range []string{"/api/status/", "/api/results/", "/api/progress/", "/ws/progress/"} {
		t.Run(path, func(t *testing.T) {
			target := path + testJobID
			if path == "/api/progress/" {
				target += "/events"
			}

			// Someone else's job.
			owned := newAuthHarness(t, regular)
			owned.jobs.set(func(s *jobs.Snapshot) { *s = runningJob("99999999-9999-4999-8999-999999999999") })
			foreignRes, foreignBody := owned.call(t, http.MethodGet, target, nil,
				withCookie("adv_session", owned.token(t, regular, nil)))

			// A job that genuinely does not exist.
			missing := newAuthHarness(t, regular)
			missing.jobs.fail(jobs.ErrNotFound)
			missingRes, missingBody := missing.call(t, http.MethodGet, target, nil,
				withCookie("adv_session", missing.token(t, regular, nil)))

			if foreignRes.StatusCode != http.StatusNotFound {
				t.Fatalf("another user's job: got %d, want 404 (%v)", foreignRes.StatusCode, foreignBody)
			}
			if missingRes.StatusCode != http.StatusNotFound {
				t.Fatalf("missing job: got %d, want 404 (%v)", missingRes.StatusCode, missingBody)
			}
			// Identical down to the wording.
			if foreignBody["detail"] != missingBody["detail"] {
				t.Errorf("the two 404s differ: %q vs %q", foreignBody["detail"], missingBody["detail"])
			}
			if want := "Job " + testJobID + " not found"; foreignBody["detail"] != want {
				t.Errorf("detail: got %v, want %q", foreignBody["detail"], want)
			}
		})
	}
}

func TestJobReadsRequireAuthentication(t *testing.T) {
	h := newAuthHarness(t)
	for _, path := range []string{
		"/api/status/" + testJobID,
		"/api/results/" + testJobID,
		"/api/progress/" + testJobID + "/events",
		"/ws/progress/" + testJobID,
	} {
		res, body := h.call(t, http.MethodGet, path, nil)
		if res.StatusCode != http.StatusUnauthorized {
			t.Errorf("%s: got %d, want 401 (%v)", path, res.StatusCode, body)
		}
	}
}

// --- /api/results ---------------------------------------------------------

func TestResultsMasksModelNamesForRegularUsers(t *testing.T) {
	regular := testUser(t, regularID, "regular", users.RoleUser)
	h := newAuthHarness(t, regular)
	h.jobs.set(func(s *jobs.Snapshot) {
		*s = runningJob(regularID)
		s.State = "completed"
		s.Percent = 100
		s.Results = map[string]any{
			"attack":    "PGD",
			"models":    []any{"YOLOv8n", "CLIP ViT-B/32"},
			"per_model": map[string]any{"YOLOv8n": map[string]any{"confidence": 0.12}},
		}
	})

	res, body := h.call(t, http.MethodGet, "/api/results/"+testJobID, nil,
		withCookie("adv_session", h.token(t, regular, nil)))

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
	}
	raw, _ := json.Marshal(body)
	for _, secret := range []string{"PGD", "YOLOv8n", "CLIP", "ViT-B/32"} {
		if strings.Contains(string(raw), secret) {
			t.Fatalf("the results payload leaked %q: %s", secret, raw)
		}
	}
	// Masked, not emptied — the user still needs a usable report.
	if !strings.Contains(string(raw), "Modelo A") || !strings.Contains(string(raw), "Método 1") {
		t.Errorf("expected generic labels in the payload: %s", raw)
	}
	// Keys are masked too, not just values.
	results, _ := body["results"].(map[string]any)
	perModel, _ := results["per_model"].(map[string]any)
	if _, ok := perModel["Modelo A"]; !ok {
		t.Errorf("object keys should be masked as well, got %v", perModel)
	}
}

func TestResultsGivesAdminsTheRealNames(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)
	h.jobs.set(func(s *jobs.Snapshot) {
		*s = runningJob(adminID)
		s.State = "completed"
		s.Results = map[string]any{"attack": "PGD", "model": "YOLOv8n"}
	})

	_, body := h.call(t, http.MethodGet, "/api/results/"+testJobID, nil,
		withCookie("adv_session", h.token(t, admin, nil)))

	results, _ := body["results"].(map[string]any)
	if results["attack"] != "PGD" || results["model"] != "YOLOv8n" {
		t.Errorf("an admin should see the real names, got %v", results)
	}
}

// Three shapes, matching routes_results.py: running, failed, and everything
// else.
func TestResultsShapes(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)

	t.Run("processing reports only progress", func(t *testing.T) {
		h := newAuthHarness(t, admin)
		h.jobs.set(func(s *jobs.Snapshot) { *s = runningJob(adminID) })

		_, body := h.call(t, http.MethodGet, "/api/results/"+testJobID, nil,
			withCookie("adv_session", h.token(t, admin, nil)))

		if body["status"] != "processing" {
			t.Fatalf("body: got %v", body)
		}
		if _, leaked := body["results"]; leaked {
			t.Error("a running job must not carry a results key")
		}
		progress, _ := body["progress"].(map[string]any)
		if progress["percent"] != 40.0 || progress["stage"] != "PGD step 4/20" {
			t.Errorf("progress: got %v", progress)
		}
		// The running shape carries only percent and stage.
		if len(progress) != 2 {
			t.Errorf("progress should have exactly percent and stage, got %v", progress)
		}
	})

	t.Run("failed reports the error", func(t *testing.T) {
		h := newAuthHarness(t, admin)
		h.jobs.set(func(s *jobs.Snapshot) {
			*s = runningJob(adminID)
			s.State = "failed"
			s.Error = strptr("model_artifact_missing:yolov8n.pt")
		})

		_, body := h.call(t, http.MethodGet, "/api/results/"+testJobID, nil,
			withCookie("adv_session", h.token(t, admin, nil)))

		if body["status"] != "failed" || body["error"] != "model_artifact_missing:yolov8n.pt" {
			t.Errorf("body: got %v", body)
		}
	})

	t.Run("a pending job reports null results", func(t *testing.T) {
		h := newAuthHarness(t, admin)
		h.jobs.set(func(s *jobs.Snapshot) {
			*s = runningJob(adminID)
			s.State = "pending"
			s.Percent = 0
			s.Results = nil
		})

		_, body := h.call(t, http.MethodGet, "/api/results/"+testJobID, nil,
			withCookie("adv_session", h.token(t, admin, nil)))

		if body["status"] != "pending" {
			t.Fatalf("body: got %v", body)
		}
		value, present := body["results"]
		if !present || value != nil {
			t.Errorf("results should be present and null, got %v (present=%v)", value, present)
		}
	})
}

func TestJobReadHandlesAStoreFailure(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)
	h.jobs.fail(errors.New("connection reset"))

	res, body := h.call(t, http.MethodGet, "/api/status/"+testJobID, nil,
		withCookie("adv_session", h.token(t, admin, nil)))

	// A real failure is a 500, distinct from the 404 a missing job gets.
	if res.StatusCode != http.StatusInternalServerError {
		t.Fatalf("status: got %d, want 500 (%v)", res.StatusCode, body)
	}
	if strings.Contains(body["detail"].(string), "connection reset") {
		t.Errorf("the internal error leaked to the client: %v", body["detail"])
	}
}

// The failure reason is the one field the Python app never masks, and a real
// one from this pipeline reads "model_artifact_missing:yolov8n.pt". Leaving it
// alone would hand a non-admin the exact model name that every other field goes
// to lengths to hide.
func TestFailureReasonIsMaskedForRegularUsers(t *testing.T) {
	const reason = "model_artifact_missing:yolov8n.pt (PGD contra CLIP ViT-B/32)"

	for _, path := range []string{"/api/status/", "/api/results/"} {
		t.Run(path, func(t *testing.T) {
			regular := testUser(t, regularID, "regular", users.RoleUser)
			h := newAuthHarness(t, regular)
			h.jobs.set(func(s *jobs.Snapshot) {
				*s = runningJob(regularID)
				s.State = "failed"
				s.Error = strptr(reason)
			})

			body := h.raw(t, http.MethodGet, path+testJobID, nil,
				withCookie("adv_session", h.token(t, regular, nil)))

			for _, secret := range []string{"yolov8n", "PGD", "CLIP", "ViT-B/32"} {
				if strings.Contains(body, secret) {
					t.Errorf("the failure reason leaked %q: %s", secret, body)
				}
			}
			// Withheld, not merely masked. Masking would leave
			// "model_artifact_missing: Modelo A", and the shape of a reason is
			// informative on its own — the set of failures a system emits is a
			// map of how it works. Python's error_for_user made this call; the
			// two stacks answer the same routes during the cutover, so a user
			// must not learn more from one than from the other.
			if strings.Contains(body, "model_artifact_missing") {
				t.Errorf("the reason itself reached a regular user: %s", body)
			}
			if !strings.Contains(body, "Não foi possível concluir o processamento.") {
				t.Errorf("no generic failure message was sent, got %s", body)
			}
		})
	}
}

func TestFailureReasonIsUntouchedForAdmins(t *testing.T) {
	const reason = "model_artifact_missing:yolov8n.pt"
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)
	h.jobs.set(func(s *jobs.Snapshot) {
		*s = runningJob(adminID)
		s.State = "failed"
		s.Error = strptr(reason)
	})

	_, body := h.call(t, http.MethodGet, "/api/status/"+testJobID, nil,
		withCookie("adv_session", h.token(t, admin, nil)))

	if body["error"] != reason {
		t.Errorf("an admin should see the real reason, got %v", body["error"])
	}
}
