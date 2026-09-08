package httpapi

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/DairoJunior/hidevideo/go/internal/admin"
)

// fakeWorkerInventory stands in for the table, keyed exactly as
// uq_worker_model_inventory keys it — (worker_id, model_key). The upsert itself
// is one statement in admin.RecordWorkerModels and needs a database; what the
// tests here can pin is that the route hands it a key that makes the upsert
// apply, and never a second one for the same pair.
type fakeWorkerInventory struct {
	rows      map[string]admin.WorkerModelReport
	releases  map[string]bool
	calls     int
	workerIDs []string
	releaseIn []string
	err       error
}

func newFakeWorkerInventory(release string, active bool) *fakeWorkerInventory {
	return &fakeWorkerInventory{
		rows:     map[string]admin.WorkerModelReport{},
		releases: map[string]bool{release: active},
	}
}

func (f *fakeWorkerInventory) RecordWorkerModels(_ context.Context, workerID, release string, reports []admin.WorkerModelReport) (admin.WorkerModelOutcome, error) {
	f.calls++
	f.workerIDs = append(f.workerIDs, workerID)
	f.releaseIn = append(f.releaseIn, release)
	if f.err != nil {
		return admin.WorkerModelOutcome{}, f.err
	}
	active, known := f.releases[release]
	if !known {
		return admin.WorkerModelOutcome{}, admin.ErrNotFound
	}
	for _, report := range reports {
		f.rows[workerID+"\x00"+report.ModelKey] = report
	}
	return admin.WorkerModelOutcome{Recorded: len(reports), ReleaseActive: active}, nil
}

const reportedRelease = "2026.08.22.1"

func reportBody(release string, artifacts ...string) string {
	return `{"release":"` + release + `","artifacts":[` + strings.Join(artifacts, ",") + `]}`
}

// The warming line a cuda container sends for one artifact on its way up.
var warmingArtifact = `{"model_key":"open-nsfw-weights","version":"2026.08.22.1",` +
	`"state":"warming","message":"","observed_sha256":"` + strings.Repeat("a", 64) + `","verified":false}`

// The report engine/models/readiness_reporter.py actually sends, field for
// field. If this stops lining up, a Beam container's readiness silently stops
// being recorded and the operator panel goes back to showing nothing.
func TestAWorkerModelReportReachesTheInventory(t *testing.T) {
	inventory := newFakeWorkerInventory(reportedRelease, true)
	handler := internalServer(t, testToken, Deps{WorkerModels: inventory})

	rec := post(t, handler, "/internal/workers/beam-cuda-1/models", testToken,
		reportBody(reportedRelease, warmingArtifact))
	if rec.Code != http.StatusOK {
		t.Fatalf("status: got %d, body %s", rec.Code, rec.Body)
	}

	var body workerModelsResponse
	if err := json.NewDecoder(rec.Body).Decode(&body); err != nil {
		t.Fatalf("decode: %v", err)
	}
	if body.Recorded != 1 || !body.ReleaseActive {
		t.Errorf("response: got %+v, want one row against the active release", body)
	}
	if inventory.workerIDs[0] != "beam-cuda-1" {
		t.Errorf("worker id: got %q, want the one in the path", inventory.workerIDs[0])
	}
	if inventory.releaseIn[0] != reportedRelease {
		t.Errorf("release: got %q, want %q", inventory.releaseIn[0], reportedRelease)
	}
	row, ok := inventory.rows["beam-cuda-1\x00open-nsfw-weights"]
	if !ok {
		t.Fatalf("nothing was written for the artifact: %v", inventory.rows)
	}
	if row.State != "warming" || row.Version != "2026.08.22.1" || row.Verified {
		t.Errorf("row: got %+v", row)
	}
	if row.ObservedSHA256 != strings.Repeat("a", 64) {
		t.Errorf("observed_sha256: got %q, want the digest as sent", row.ObservedSHA256)
	}
}

// Python's record_worker_state clamps before it writes, and this table is read
// by an operator panel that cannot tell which stack wrote a row. A Go-side
// report that overflowed a column would be a 500 where Python silently
// records; one that clamped by bytes would disagree with Python on any
// accented message.
func TestAWorkerModelReportIsBoundedTheWayPythonBoundsIt(t *testing.T) {
	inventory := newFakeWorkerInventory(reportedRelease, true)
	handler := internalServer(t, testToken, Deps{WorkerModels: inventory})

	longWorker := strings.Repeat("w", 200)
	longKey := strings.Repeat("k", 200)
	// Accented, so a byte-wise clamp would both cut at the wrong place and be
	// able to leave an invalid UTF-8 sequence behind.
	longMessage := strings.Repeat("é", 900)
	rec := post(t, handler, "/internal/workers/"+longWorker+"/models", testToken,
		reportBody(reportedRelease, `{"model_key":"`+longKey+`","version":"`+strings.Repeat("v", 100)+`",`+
			`"state":"degraded","message":"`+longMessage+`","observed_sha256":"","verified":false}`))
	if rec.Code != http.StatusOK {
		t.Fatalf("status: got %d, body %s", rec.Code, rec.Body)
	}

	if got := inventory.workerIDs[0]; got != strings.Repeat("w", 128) {
		t.Errorf("worker id: got %d characters, want 128", len([]rune(got)))
	}
	row, ok := inventory.rows[strings.Repeat("w", 128)+"\x00"+strings.Repeat("k", 96)]
	if !ok {
		t.Fatalf("the model key was not clamped to 96: %v", keysOf(inventory.rows))
	}
	if len([]rune(row.Version)) != 64 {
		t.Errorf("version: got %d characters, want 64", len([]rune(row.Version)))
	}
	if len([]rune(row.Message)) != 500 {
		t.Errorf("message: got %d characters, want 500", len([]rune(row.Message)))
	}
	if row.Message != strings.Repeat("é", 500) {
		t.Error("the message was clamped by bytes, not by characters")
	}
}

// A container restarts and reports again; Beam re-runs a task whose on_start
// already ran. Both must move the row the worker already owns — a second row
// for the same (worker, artifact) pair makes every count on the panel a lie.
func TestARepeatedWorkerModelReportUpsertsRatherThanAddingARow(t *testing.T) {
	inventory := newFakeWorkerInventory(reportedRelease, true)
	handler := internalServer(t, testToken, Deps{WorkerModels: inventory})

	if rec := post(t, handler, "/internal/workers/beam-cuda-1/models", testToken,
		reportBody(reportedRelease, warmingArtifact)); rec.Code != http.StatusOK {
		t.Fatalf("first report: got %d, body %s", rec.Code, rec.Body)
	}
	rec := post(t, handler, "/internal/workers/beam-cuda-1/models", testToken,
		reportBody(reportedRelease, `{"model_key":"open-nsfw-weights","version":"2026.08.22.1",`+
			`"state":"ready","message":"","observed_sha256":"","verified":true}`))
	if rec.Code != http.StatusOK {
		t.Fatalf("second report: got %d, body %s", rec.Code, rec.Body)
	}

	if len(inventory.rows) != 1 {
		t.Fatalf("rows: got %d, want one per (worker, artifact): %v", len(inventory.rows), keysOf(inventory.rows))
	}
	row := inventory.rows["beam-cuda-1\x00open-nsfw-weights"]
	if row.State != "ready" || !row.Verified {
		t.Errorf("row: got %+v, want the second report's state", row)
	}
}

// Two lines for one artifact carry two states for it, and the upsert cannot
// touch the same row twice in one statement. Refusing it here names the
// mistake instead of surfacing a Postgres error as a 500.
func TestAWorkerModelReportRefusesADuplicateArtifact(t *testing.T) {
	inventory := newFakeWorkerInventory(reportedRelease, true)
	handler := internalServer(t, testToken, Deps{WorkerModels: inventory})

	rec := post(t, handler, "/internal/workers/beam-cuda-1/models", testToken,
		reportBody(reportedRelease, warmingArtifact, warmingArtifact))
	if rec.Code != http.StatusBadRequest {
		t.Errorf("got %d, want 400", rec.Code)
	}
	if inventory.calls != 0 {
		t.Error("a duplicated artifact reached the store")
	}
}

// This route decides what the operator panel says about every worker in the
// fleet, so an unauthenticated caller must get nowhere.
func TestAWorkerModelReportRequiresTheSharedSecret(t *testing.T) {
	inventory := newFakeWorkerInventory(reportedRelease, true)
	handler := internalServer(t, testToken, Deps{WorkerModels: inventory})

	for _, tc := range []struct{ name, token string }{
		{"no token", ""},
		{"wrong token", "not-the-token"},
		{"prefix of the real token", testToken[:len(testToken)-1]},
	} {
		t.Run(tc.name, func(t *testing.T) {
			rec := post(t, handler, "/internal/workers/beam-cuda-1/models", tc.token,
				reportBody(reportedRelease, warmingArtifact))
			if rec.Code != http.StatusUnauthorized {
				t.Errorf("got %d, want 401", rec.Code)
			}
			if inventory.calls != 0 {
				t.Error("an unauthenticated report reached the store")
			}
		})
	}
}

// A deployment that forgot the secret must not expose an open write path into
// what the panel believes.
func TestAWorkerModelReportFailsClosedWithoutAConfiguredToken(t *testing.T) {
	inventory := newFakeWorkerInventory(reportedRelease, true)
	handler := internalServer(t, "", Deps{WorkerModels: inventory})

	rec := post(t, handler, "/internal/workers/beam-cuda-1/models", "anything",
		reportBody(reportedRelease, warmingArtifact))
	if rec.Code != http.StatusServiceUnavailable {
		t.Errorf("got %d, want 503", rec.Code)
	}
	if inventory.calls != 0 {
		t.Error("a report was written despite no token being configured")
	}
}

func TestAMalformedWorkerModelReportIsRefused(t *testing.T) {
	oneArtifact := func(state string) string {
		return reportBody(reportedRelease, `{"model_key":"k","version":"v","state":"`+state+`",`+
			`"message":"","observed_sha256":"","verified":false}`)
	}
	many := make([]string, 65)
	for i := range many {
		many[i] = `{"model_key":"k` + string(rune('a'+i%26)) + string(rune('a'+i/26)) +
			`","version":"v","state":"ready","message":"","observed_sha256":"","verified":true}`
	}

	for _, tc := range []struct{ name, body string }{
		{"not json", `not json at all`},
		// A field this server does not know about means the worker and the
		// control plane disagree about the report's shape; that should be loud.
		{"unknown field", `{"release":"r","artifacts":[],"surprise":true}`},
		{"no release", reportBody("", warmingArtifact)},
		// Longer than model_releases.release is wide, so it cannot name a
		// release that exists.
		{"release too long", reportBody(strings.Repeat("r", 65), warmingArtifact)},
		{"no artifacts", reportBody(reportedRelease)},
		{"too many artifacts", reportBody(reportedRelease, many...)},
		{"unknown state", oneArtifact("thinking-about-it")},
		{"empty state", oneArtifact("")},
		// A digest is 64 hex characters or it is not a digest; storing a
		// truncated one would look like a real observation of the bytes.
		{"short checksum", reportBody(reportedRelease, `{"model_key":"k","version":"v","state":"ready",`+
			`"message":"","observed_sha256":"abc","verified":true}`)},
		{"non-hex checksum", reportBody(reportedRelease, `{"model_key":"k","version":"v","state":"ready",`+
			`"message":"","observed_sha256":"`+strings.Repeat("z", 64)+`","verified":true}`)},
		{"no model key", reportBody(reportedRelease, `{"model_key":"","version":"v","state":"ready",`+
			`"message":"","observed_sha256":"","verified":true}`)},
	} {
		t.Run(tc.name, func(t *testing.T) {
			inventory := newFakeWorkerInventory(reportedRelease, true)
			handler := internalServer(t, testToken, Deps{WorkerModels: inventory})
			rec := post(t, handler, "/internal/workers/beam-cuda-1/models", testToken, tc.body)
			if rec.Code != http.StatusBadRequest {
				t.Errorf("got %d, want 400 (body %s)", rec.Code, rec.Body)
			}
			if inventory.calls != 0 {
				t.Error("a malformed report reached the store")
			}
		})
	}
}

// The point of the table: a container running weights the control plane has
// retired must be visible as exactly that. Its report is recorded, and it is
// told the release is not active so it can stay out of the queue.
func TestAReportAgainstARetiredReleaseIsRecordedAndSaidSo(t *testing.T) {
	inventory := newFakeWorkerInventory("2026.01.01.1", false)
	handler := internalServer(t, testToken, Deps{WorkerModels: inventory})

	rec := post(t, handler, "/internal/workers/beam-cuda-1/models", testToken,
		reportBody("2026.01.01.1", warmingArtifact))
	if rec.Code != http.StatusOK {
		t.Fatalf("status: got %d, body %s", rec.Code, rec.Body)
	}
	var body workerModelsResponse
	if err := json.NewDecoder(rec.Body).Decode(&body); err != nil {
		t.Fatalf("decode: %v", err)
	}
	if body.ReleaseActive {
		t.Error("release_active must be false for a release that is not the active one")
	}
	if len(inventory.rows) != 1 {
		t.Error("the report must be recorded anyway, or the panel cannot see the wrong-weights container")
	}
}

// There is no row to hang a report on for a release nobody seeded, so the
// worker is told so rather than given a 500 to retry against.
func TestAReportForAnUnknownReleaseIsNotFound(t *testing.T) {
	inventory := newFakeWorkerInventory(reportedRelease, true)
	handler := internalServer(t, testToken, Deps{WorkerModels: inventory})

	rec := post(t, handler, "/internal/workers/beam-cuda-1/models", testToken,
		reportBody("2099.12.31.9", warmingArtifact))
	if rec.Code != http.StatusNotFound {
		t.Errorf("got %d, want 404 (body %s)", rec.Code, rec.Body)
	}
}

// Without a store the route is not mounted at all, which is a stronger default
// than mounting it and having every report fail.
func TestTheWorkerModelRouteIsAbsentWithoutAStore(t *testing.T) {
	handler := internalServer(t, testToken, Deps{})

	rec := post(t, handler, "/internal/workers/beam-cuda-1/models", testToken,
		reportBody(reportedRelease, warmingArtifact))
	if rec.Code != http.StatusNotFound {
		t.Errorf("got %d, want 404", rec.Code)
	}
}

// GET on a POST-only callback must not be routed.
func TestTheWorkerModelRouteIsPostOnly(t *testing.T) {
	handler := internalServer(t, testToken, Deps{WorkerModels: newFakeWorkerInventory(reportedRelease, true)})
	req := httptest.NewRequest(http.MethodGet, "/internal/workers/beam-cuda-1/models", nil)
	req.Header.Set("Authorization", "Bearer "+testToken)
	rec := httptest.NewRecorder()
	handler.ServeHTTP(rec, req)
	if rec.Code == http.StatusOK {
		t.Error("GET should not be served on a callback route")
	}
}

func keysOf(rows map[string]admin.WorkerModelReport) []string {
	names := make([]string, 0, len(rows))
	for key := range rows {
		names = append(names, strings.ReplaceAll(key, "\x00", " / "))
	}
	return names
}
