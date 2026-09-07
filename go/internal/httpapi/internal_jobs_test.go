package httpapi

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/DairoJunior/hidevideo/go/internal/config"
	"github.com/DairoJunior/hidevideo/go/internal/db"
	"github.com/DairoJunior/hidevideo/go/internal/jobs"
)

type recordedCall struct {
	Kind     string
	JobID    string
	WorkerID string
	Percent  int
	Stage    string
	Result   jobs.Result
	Reason   string
}

type fakeJobWriter struct {
	calls   []recordedCall
	outcome jobs.Outcome
	err     error
}

func (f *fakeJobWriter) RecordProgress(_ context.Context, jobID, workerID string, percent int, stage string) (jobs.Outcome, error) {
	f.calls = append(f.calls, recordedCall{Kind: "progress", JobID: jobID, WorkerID: workerID, Percent: percent, Stage: stage})
	return f.outcome, f.err
}

func (f *fakeJobWriter) Complete(_ context.Context, jobID, workerID string, result jobs.Result) (jobs.Outcome, error) {
	f.calls = append(f.calls, recordedCall{Kind: "complete", JobID: jobID, WorkerID: workerID, Result: result})
	return f.outcome, f.err
}

func (f *fakeJobWriter) Fail(_ context.Context, jobID, workerID, reason string) (jobs.Outcome, error) {
	f.calls = append(f.calls, recordedCall{Kind: "fail", JobID: jobID, WorkerID: workerID, Reason: reason})
	return f.outcome, f.err
}

const testToken = "internal-token-for-tests"

// internalServer mounts the callback surface with whichever store the caller
// under test needs behind it. One constructor for the whole /internal family:
// each of those routes is registered only when its own store is present, so a
// test that built its own server would be asserting against a router assembled
// differently from the one the others exercise — which is how "the route is not
// mounted" and "the route is mounted and refuses" stop being told apart.
//
// Readiness and the logger are filled in here because every one of these tests
// wants the same thing from them: a database that is up, on the revision this
// build expects, and no output.
func internalServer(t *testing.T, token string, deps Deps) http.Handler {
	t.Helper()
	deps.Log = slog.New(slog.NewTextHandler(io.Discard, nil))
	deps.Readiness = fakeReadiness{db.Readiness{
		Ready: true, Reason: db.ReasonReady, Revision: config.ExpectedRevision,
	}}
	return New(config.Config{InternalToken: token, ObjectStorageBackend: "s3-local"}, deps).Handler()
}

func post(t *testing.T, handler http.Handler, path, token, body string) *httptest.ResponseRecorder {
	t.Helper()
	req := httptest.NewRequest(http.MethodPost, path, bytes.NewBufferString(body))
	if token != "" {
		req.Header.Set("Authorization", "Bearer "+token)
	}
	rec := httptest.NewRecorder()
	handler.ServeHTTP(rec, req)
	return rec
}

// The exact bodies engine/worker_tasks.py sends. If these stop lining up, the
// worker silently loses its ability to report anything.
func TestCallbacksAcceptTheBeamWorkerPayloads(t *testing.T) {
	writer := &fakeJobWriter{outcome: jobs.Outcome{Applied: true, State: "processing", Progress: 42}}
	handler := internalServer(t, testToken, Deps{Jobs: writer})

	rec := post(t, handler, "/internal/jobs/job-1/progress", testToken,
		`{"worker_id":"beam-cuda-1","percent":42.5,"stage":"Perturbing frames"}`)
	if rec.Code != http.StatusOK {
		t.Fatalf("progress: got %d, body %s", rec.Code, rec.Body)
	}

	writer.outcome = jobs.Outcome{Applied: true, State: "completed", Progress: 100}
	rec = post(t, handler, "/internal/jobs/job-1/complete", testToken,
		`{"worker_id":"beam-cuda-1","object_key":"results/o/j/attempt-0/output.mp4",`+
			`"byte_size":1234,"checksum":"deadbeef","payload":{"schema_version":1}}`)
	if rec.Code != http.StatusOK {
		t.Fatalf("complete: got %d, body %s", rec.Code, rec.Body)
	}

	writer.outcome = jobs.Outcome{Applied: true, State: "failed"}
	rec = post(t, handler, "/internal/jobs/job-2/fail", testToken,
		`{"worker_id":"beam-cpu-1","error":"boom"}`)
	if rec.Code != http.StatusOK {
		t.Fatalf("fail: got %d, body %s", rec.Code, rec.Body)
	}

	if len(writer.calls) != 3 {
		t.Fatalf("expected 3 calls, got %d", len(writer.calls))
	}
	// A fractional percent must truncate the way Python's int() does, not round.
	if writer.calls[0].Percent != 42 {
		t.Errorf("percent: got %d, want 42 (truncated from 42.5)", writer.calls[0].Percent)
	}
	if writer.calls[0].Stage != "Perturbing frames" {
		t.Errorf("stage: got %q", writer.calls[0].Stage)
	}
	// The worker does not choose the storage label; the control plane does.
	if writer.calls[1].Result.StorageBackend != "s3-local" {
		t.Errorf("storage backend: got %q, want the server's configured value",
			writer.calls[1].Result.StorageBackend)
	}
	if writer.calls[1].Result.ByteSize != 1234 {
		t.Errorf("byte size: got %d", writer.calls[1].Result.ByteSize)
	}
	if writer.calls[2].Reason != "boom" {
		t.Errorf("reason: got %q", writer.calls[2].Reason)
	}
}

// Job state is writable through these routes, so an unauthenticated caller
// must get nowhere.
func TestCallbacksRequireTheSharedSecret(t *testing.T) {
	writer := &fakeJobWriter{outcome: jobs.Outcome{Applied: true}}
	handler := internalServer(t, testToken, Deps{Jobs: writer})

	for _, tc := range []struct{ name, token string }{
		{"no token", ""},
		{"wrong token", "not-the-token"},
		{"prefix of the real token", testToken[:len(testToken)-1]},
	} {
		t.Run(tc.name, func(t *testing.T) {
			rec := post(t, handler, "/internal/jobs/job-1/progress", tc.token,
				`{"worker_id":"w","percent":10,"stage":"s"}`)
			if rec.Code != http.StatusUnauthorized {
				t.Errorf("got %d, want 401", rec.Code)
			}
			if len(writer.calls) != 0 {
				t.Error("an unauthenticated request reached the store")
			}
		})
	}
}

// A deployment that forgot the secret must not expose an open write path.
func TestCallbacksFailClosedWithoutAConfiguredToken(t *testing.T) {
	writer := &fakeJobWriter{outcome: jobs.Outcome{Applied: true}}
	handler := internalServer(t, "", Deps{Jobs: writer})

	rec := post(t, handler, "/internal/jobs/job-1/progress", "anything",
		`{"worker_id":"w","percent":10,"stage":"s"}`)
	if rec.Code != http.StatusServiceUnavailable {
		t.Errorf("got %d, want 503", rec.Code)
	}
	if len(writer.calls) != 0 {
		t.Error("a request was written despite no token being configured")
	}
}

// Beam retries tasks, so a callback for an already-finished job is expected.
// It must read as handled (200, applied=false), not as an error the worker
// would keep retrying.
func TestLateCallbackForFinishedJobIsNotAnError(t *testing.T) {
	writer := &fakeJobWriter{outcome: jobs.Outcome{Applied: false, State: "completed", Progress: 100}}
	handler := internalServer(t, testToken, Deps{Jobs: writer})

	rec := post(t, handler, "/internal/jobs/job-1/progress", testToken,
		`{"worker_id":"w","percent":50,"stage":"late"}`)
	if rec.Code != http.StatusOK {
		t.Fatalf("got %d, want 200", rec.Code)
	}
	var body outcomeResponse
	if err := json.NewDecoder(rec.Body).Decode(&body); err != nil {
		t.Fatalf("decode: %v", err)
	}
	if body.Applied {
		t.Error("applied should be false for a finished job")
	}
	if body.State != "completed" {
		t.Errorf("state: got %q, want completed", body.State)
	}
}

func TestUnknownJobIs404(t *testing.T) {
	writer := &fakeJobWriter{err: jobs.ErrNotFound}
	handler := internalServer(t, testToken, Deps{Jobs: writer})

	rec := post(t, handler, "/internal/jobs/does-not-exist/progress", testToken,
		`{"worker_id":"w","percent":1,"stage":"s"}`)
	if rec.Code != http.StatusNotFound {
		t.Errorf("got %d, want 404", rec.Code)
	}
}

func TestMalformedAndOversizedBodiesAreRejected(t *testing.T) {
	writer := &fakeJobWriter{outcome: jobs.Outcome{Applied: true}}
	handler := internalServer(t, testToken, Deps{Jobs: writer})

	for _, tc := range []struct{ name, body string }{
		{"not json", `not json at all`},
		{"truncated", `{"worker_id":`},
		// A field this server does not know about means the worker and the
		// control plane disagree; that should be loud, not silently dropped.
		{"unknown field", `{"worker_id":"w","percent":1,"stage":"s","surprise":true}`},
		{"oversized", `{"worker_id":"` + strings.Repeat("x", 600<<10) + `"}`},
	} {
		t.Run(tc.name, func(t *testing.T) {
			rec := post(t, handler, "/internal/jobs/job-1/progress", testToken, tc.body)
			if rec.Code != http.StatusBadRequest {
				t.Errorf("got %d, want 400", rec.Code)
			}
		})
	}
	if len(writer.calls) != 0 {
		t.Error("a malformed request reached the store")
	}
}

// GET on a POST-only callback must not be routed.
func TestCallbacksArePostOnly(t *testing.T) {
	handler := internalServer(t, testToken, Deps{Jobs: &fakeJobWriter{}})
	req := httptest.NewRequest(http.MethodGet, "/internal/jobs/job-1/progress", nil)
	req.Header.Set("Authorization", "Bearer "+testToken)
	rec := httptest.NewRecorder()
	handler.ServeHTTP(rec, req)
	if rec.Code == http.StatusOK {
		t.Error("GET should not be served on a callback route")
	}
}

func jobsOutcomeApplied() jobs.Outcome {
	return jobs.Outcome{Applied: true, State: "processing", Progress: 1}
}
