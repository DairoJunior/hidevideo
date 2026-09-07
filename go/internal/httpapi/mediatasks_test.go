package httpapi

import (
	"context"
	"net/http"
	"strings"
	"sync"
	"testing"

	"github.com/DairoJunior/hidevideo/go/internal/dispatch"
	"github.com/DairoJunior/hidevideo/go/internal/jobs"
	"github.com/DairoJunior/hidevideo/go/internal/mediatasks"
	"github.com/DairoJunior/hidevideo/go/internal/uploads"
	"github.com/DairoJunior/hidevideo/go/internal/users"
)

// --- fakes ----------------------------------------------------------------

type fakeMediaTasks struct {
	mu       sync.Mutex
	byID     map[string]mediatasks.Record
	byKey    map[string]string
	opened   []mediatasks.Request
	openErr  error
	replaced bool
}

func newFakeMediaTasks() *fakeMediaTasks {
	return &fakeMediaTasks{byID: map[string]mediatasks.Record{}, byKey: map[string]string{}}
}

func (f *fakeMediaTasks) Open(_ context.Context, request mediatasks.Request) (mediatasks.Record, bool, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	if f.openErr != nil {
		return mediatasks.Record{}, false, f.openErr
	}
	f.opened = append(f.opened, request)
	if id, ok := f.byKey[request.DedupeKey]; ok {
		return f.byID[id], false, nil
	}
	record := mediatasks.Record{
		ID: testMediaTaskID, OwnerID: request.OwnerID, Kind: request.Kind,
		State: mediatasks.StatePending, Pool: request.Pool,
		UploadID: request.UploadID, JobID: request.JobID, Params: request.Params,
	}
	f.byID[record.ID] = record
	f.byKey[request.DedupeKey] = record.ID
	return record, true, nil
}

func (f *fakeMediaTasks) Find(_ context.Context, _, dedupeKey string) (mediatasks.Record, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	id, ok := f.byKey[dedupeKey]
	if !ok {
		return mediatasks.Record{}, mediatasks.ErrNotFound
	}
	return f.byID[id], nil
}

func (f *fakeMediaTasks) GetOwned(_ context.Context, taskID, ownerID string) (mediatasks.Record, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	record, ok := f.byID[taskID]
	if !ok || record.OwnerID != ownerID {
		return mediatasks.Record{}, mediatasks.ErrNotFound
	}
	return record, nil
}

func (f *fakeMediaTasks) GetAny(_ context.Context, taskID string) (mediatasks.Record, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	record, ok := f.byID[taskID]
	if !ok {
		return mediatasks.Record{}, mediatasks.ErrNotFound
	}
	return record, nil
}

func (f *fakeMediaTasks) MarkDispatched(_ context.Context, taskID, externalID string) (bool, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	record, ok := f.byID[taskID]
	if !ok || record.State != mediatasks.StatePending {
		return false, nil
	}
	record.State, record.ExternalTaskID = mediatasks.StateQueued, externalID
	f.byID[taskID] = record
	return true, nil
}

func (f *fakeMediaTasks) Complete(_ context.Context, taskID string, result map[string]any) (bool, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	record, ok := f.byID[taskID]
	if !ok || record.Done() {
		return false, nil
	}
	record.State, record.Result = mediatasks.StateCompleted, result
	f.byID[taskID] = record
	return true, nil
}

func (f *fakeMediaTasks) Fail(_ context.Context, taskID, reason string) (bool, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	record, ok := f.byID[taskID]
	if !ok || record.Done() {
		return false, nil
	}
	record.State, record.Error = mediatasks.StateFailed, reason
	f.byID[taskID] = record
	return true, nil
}

func (f *fakeMediaTasks) seed(record mediatasks.Record, dedupeKey string) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.byID[record.ID] = record
	if dedupeKey != "" {
		f.byKey[dedupeKey] = record.ID
	}
}

type fakeMediaDispatcher struct {
	taskID string
	err    error
	pool   string
	task   dispatch.MediaTask
	calls  int
}

func (f *fakeMediaDispatcher) DispatchMedia(_ context.Context, pool string, task dispatch.MediaTask) (string, error) {
	f.calls++
	f.pool, f.task = pool, task
	return f.taskID, f.err
}

type fakeUploadReplacer struct {
	uploadID    string
	previousKey string
	replacement uploads.Replacement
	applied     bool
	err         error
	calls       int
}

func (f *fakeUploadReplacer) ReplaceObject(_ context.Context, uploadID, previousKey string, replacement uploads.Replacement) (bool, error) {
	f.calls++
	f.uploadID, f.previousKey, f.replacement = uploadID, previousKey, replacement
	return f.applied, f.err
}

type fakeDeleter struct {
	mu      sync.Mutex
	deleted []string
}

func (f *fakeDeleter) Delete(_ context.Context, key string) (bool, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.deleted = append(f.deleted, key)
	return true, nil
}

// --- harness --------------------------------------------------------------

const (
	testMediaTaskID = "6b1f0b8c-8b7a-4b2f-9a2f-1f4d9a3b7c11"
	testInternal    = "internal-token-for-tests"
)

type mediaHarness struct {
	*harness
	tasks      *fakeMediaTasks
	dispatcher *fakeMediaDispatcher
	replacer   *fakeUploadReplacer
	deleter    *fakeDeleter
	presigner  *fakePresigner
}

// newMediaHarness builds the server with the media surface wired. Extra users
// are registered so a test can authenticate as somebody who owns none of this.
func newMediaHarness(t *testing.T, user users.User, others ...users.User) *mediaHarness {
	t.Helper()
	h := newAuthHarness(t, append([]users.User{user}, others...)...)
	media := &mediaHarness{
		harness:    h,
		tasks:      newFakeMediaTasks(),
		dispatcher: &fakeMediaDispatcher{taskID: "beam-1"},
		replacer:   &fakeUploadReplacer{applied: true},
		deleter:    &fakeDeleter{},
		presigner:  &fakePresigner{},
	}
	h.server.uploads = &fakeUploads{byID: map[string]uploads.Record{
		testVideoID: {
			UploadID: testVideoID, OwnerID: user.ID, Kind: "video",
			State: "available", ObjectKey: "uploads/o/u/original.mp4",
			Filename: "Meu Vídeo.mov",
		},
		testImageID: {
			UploadID: testImageID, OwnerID: user.ID, Kind: "image",
			State: "available", ObjectKey: "uploads/o/i/original.jpg",
		},
	}}
	h.server.mediaTasks = media.tasks
	h.server.mediaDispatch = media.dispatcher
	h.server.uploadReplacer = media.replacer
	h.server.objects = media.deleter
	h.server.presigner = media.presigner
	h.server.cfg.InternalToken = testInternal
	h.handler = h.server.Handler()
	return media
}

const testImageID = "0a2c9d4e-1111-4222-8333-444455556666"

func (m *mediaHarness) as(t *testing.T, user users.User) func(*http.Request) {
	t.Helper()
	return withCookie("adv_session", m.token(t, user, nil))
}

// --- compress -------------------------------------------------------------

// Python answered with the sizes because it had already done the work. This
// answers with a task, because the control plane has neither the file nor a
// reason to hold a request open for a minute.
func TestCompressOpensAndDispatchesATask(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newMediaHarness(t, user)

	res, body := h.call(t, http.MethodPost, "/api/compress/"+testVideoID, nil, h.as(t, user))

	if res.StatusCode != http.StatusAccepted {
		t.Fatalf("status: got %d, want 202", res.StatusCode)
	}
	if body["task_id"] != testMediaTaskID || body["kind"] != "compress" {
		t.Errorf("body: %v", body)
	}
	if body["state"] != "queued" {
		t.Errorf("state: got %v, want queued once the platform accepted it", body["state"])
	}
	if h.dispatcher.pool != "cpu" {
		t.Errorf("pool: got %q, want cpu — an ffmpeg re-encode must not take a GPU", h.dispatcher.pool)
	}
	// The worker holds no database credentials, so both keys have to travel
	// with the task.
	if h.dispatcher.task.Params["input_key"] != "uploads/o/u/original.mp4" {
		t.Errorf("input key: %v", h.dispatcher.task.Params["input_key"])
	}
	output, _ := h.dispatcher.task.Params["output_key"].(string)
	if !strings.HasPrefix(output, "media/"+user.ID+"/"+testVideoID+"/") {
		t.Errorf("output key: %q", output)
	}
	if output == h.dispatcher.task.Params["input_key"] {
		t.Error("the output must not overwrite the original: nothing could then be rolled back")
	}
}

// Asking twice while one is running must not pay for a second container.
func TestCompressReturnsTheRunningTask(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newMediaHarness(t, user)

	h.call(t, http.MethodPost, "/api/compress/"+testVideoID, nil, h.as(t, user))
	res, body := h.call(t, http.MethodPost, "/api/compress/"+testVideoID, nil, h.as(t, user))

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200 — nothing was accepted, an existing task is reported", res.StatusCode)
	}
	if body["task_id"] != testMediaTaskID {
		t.Errorf("body: %v", body)
	}
	if h.dispatcher.calls != 1 {
		t.Errorf("dispatched %d times, want 1", h.dispatcher.calls)
	}
}

func TestCompressRefusesAnUploadThatIsNotYours(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	other := testUser(t, adminID, "other", users.RoleUser)
	h := newMediaHarness(t, user, other)

	res, _ := h.call(t, http.MethodPost, "/api/compress/"+testVideoID, nil, h.as(t, other))

	// Missing and not-yours are the same answer, so ids cannot be probed.
	if res.StatusCode != http.StatusNotFound {
		t.Fatalf("status: got %d, want 404", res.StatusCode)
	}
	if h.dispatcher.calls != 0 {
		t.Error("dispatched a task for someone else's upload")
	}
}

// An assembled upload nobody has opened yet carries state 'available' — the
// bytes are there — but a media task still must not run on it, and this one is
// not behind RequireUploadValidation. Compress writes back through
// ReplaceObject, which requires multipart_state 'available', so dispatching
// early would buy a container to produce a result the control plane then
// refuses to adopt.
func TestCompressRefusesAnUnvalidatedUpload(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newMediaHarness(t, user)
	h.server.uploads = &fakeUploads{byID: map[string]uploads.Record{
		testVideoID: {
			UploadID: testVideoID, OwnerID: user.ID, Kind: "video",
			State: "available", MultipartState: uploads.StateUnverified,
			ObjectKey: "uploads/o/u/original.mp4",
		},
	}}
	// Off, to show this gate does not depend on it.
	h.server.cfg.RequireUploadValidation = false
	h.handler = h.server.Handler()

	res, body := h.call(t, http.MethodPost, "/api/compress/"+testVideoID, nil, h.as(t, user))

	if res.StatusCode != http.StatusConflict {
		t.Fatalf("status: got %d, want 409 (%v)", res.StatusCode, body)
	}
	if h.dispatcher.calls != 0 {
		t.Error("dispatched a task for an upload nothing has opened")
	}
}

// A dispatch the platform refused leaves the task pending — which is what the
// reconciler sweeps — and the response says so rather than claiming queued.
func TestCompressReportsPendingWhenDispatchFails(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newMediaHarness(t, user)
	h.dispatcher.err = dispatch.ErrUnavailable

	res, body := h.call(t, http.MethodPost, "/api/compress/"+testVideoID, nil, h.as(t, user))

	if res.StatusCode != http.StatusAccepted {
		t.Fatalf("status: got %d, want 202", res.StatusCode)
	}
	if body["state"] != "pending" {
		t.Errorf("state: got %v, want pending", body["state"])
	}
}

// A stack with no worker platform at all — which is every local one, and was
// every one of them until this test existed.
//
// Registration used to be gated on the dispatcher, so where no Beam client was
// configured these three routes were not registered: the edge's catch-all
// /api/ rule reached the Go mux, found nothing, and the SPA's compress button
// answered 404. Verified against the running local stack before the fix and
// after it. A task is a row before it is a dispatch, and a row with nowhere to
// be pushed is exactly what a lease worker claims.
func TestCompressIsAdmittedWithNoWorkerPlatformAtAll(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newMediaHarness(t, user)
	h.server.mediaDispatch = nil
	h.handler = h.server.Handler()

	res, body := h.call(t, http.MethodPost, "/api/compress/"+testVideoID, nil, h.as(t, user))

	if res.StatusCode != http.StatusAccepted {
		t.Fatalf("status: got %d, want 202 — 404 here is the defect this test exists for", res.StatusCode)
	}
	if body["state"] != "pending" {
		t.Errorf("state: got %v, want pending — there is nothing to queue it on", body["state"])
	}
	if body["task_id"] != testMediaTaskID {
		t.Errorf("body: %v", body)
	}
	if h.dispatcher.calls != 0 {
		t.Error("dispatched through a platform the process was not given")
	}
}

// The other two surfaces of the same registration, since one route answering
// is no evidence about the block it was registered in.
func TestTheOtherMediaRoutesAreRegisteredWithoutADispatcherToo(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newMediaHarness(t, user)
	h.server.mediaDispatch = nil
	h.handler = h.server.Handler()

	res, _ := h.call(t, http.MethodPost, "/api/reference-face",
		map[string]any{"upload_id": testImageID}, h.as(t, user))
	if res.StatusCode != http.StatusAccepted {
		t.Errorf("reference-face: got %d, want 202", res.StatusCode)
	}

	res, _ = h.call(t, http.MethodGet, "/api/media-tasks/"+testMediaTaskID, nil, h.as(t, user))
	if res.StatusCode == http.StatusNotFound {
		// 404 from the mux and 404 for an unknown task are the same code, so
		// this asserts the route exists by asking for a task that does.
		t.Error("polling answered 404 for a task that was opened")
	}
}

// --- reference face -------------------------------------------------------

func TestReferenceFaceRunsOnTheGPUPool(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newMediaHarness(t, user)

	res, body := h.call(t, http.MethodPost, "/api/reference-face",
		map[string]any{"upload_id": testImageID}, h.as(t, user))

	if res.StatusCode != http.StatusAccepted {
		t.Fatalf("status: got %d, want 202", res.StatusCode)
	}
	if body["kind"] != "reference_face" {
		t.Errorf("kind: %v", body["kind"])
	}
	// The detector and the face network need torch; the cpu image does not
	// carry it.
	if h.dispatcher.pool != "cuda" {
		t.Errorf("pool: got %q, want cuda", h.dispatcher.pool)
	}
}

func TestReferenceFaceRefusesAVideo(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newMediaHarness(t, user)

	res, _ := h.call(t, http.MethodPost, "/api/reference-face",
		map[string]any{"upload_id": testVideoID}, h.as(t, user))

	if res.StatusCode != http.StatusBadRequest {
		t.Fatalf("status: got %d, want 400", res.StatusCode)
	}
}

// --- rescale --------------------------------------------------------------

func rescaleReady(t *testing.T, h *mediaHarness, user users.User) {
	t.Helper()
	h.jobs.set(func(s *jobs.Snapshot) {
		*s = completedJob(user.ID, "results/o/j/attempt-0/output.mp4", false)
	})
	h.handler = h.server.Handler()
}

func TestRescaleOpensATaskForAValidResolution(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newMediaHarness(t, user)
	rescaleReady(t, h, user)

	res, body := h.call(t, http.MethodPost, "/api/export/"+testJobID+"/rescale",
		map[string]any{"resolution": "1280x720"}, h.as(t, user))

	if res.StatusCode != http.StatusAccepted {
		t.Fatalf("status: got %d, want 202", res.StatusCode)
	}
	if body["kind"] != "rescale" {
		t.Errorf("kind: %v", body["kind"])
	}
	if h.dispatcher.task.Params["width"] != float64(1280) &&
		h.dispatcher.task.Params["width"] != 1280 {
		t.Errorf("width: %v", h.dispatcher.task.Params["width"])
	}
}

// The dimensions become an ffmpeg filter on a worker. The pattern is the only
// thing between a user and an arbitrary allocation there, so it is checked
// before anything else happens.
func TestRescaleRefusesAnythingButWxH(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newMediaHarness(t, user)
	rescaleReady(t, h, user)

	for _, resolution := range []string{
		"", "original", "1280", "1280x", "x720", "0x720", "99999x720",
		"1280x720; rm -rf /", "-1x-1", "1280X720",
	} {
		res, _ := h.call(t, http.MethodPost, "/api/export/"+testJobID+"/rescale",
			map[string]any{"resolution": resolution}, h.as(t, user))
		if res.StatusCode != http.StatusUnprocessableEntity {
			t.Errorf("%q: got %d, want 422", resolution, res.StatusCode)
		}
	}
	if h.dispatcher.calls != 0 {
		t.Error("a rejected resolution reached the worker platform")
	}
}

// A GET must not start a container: a prefetch, a link preview or a retry
// would each bill the account for one.
func TestExportWithAResolutionNeverStartsARescale(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newMediaHarness(t, user)
	rescaleReady(t, h, user)

	res, _ := h.call(t, http.MethodGet, "/api/export/"+testJobID+"?resolution=1280x720",
		nil, h.as(t, user))

	if res.StatusCode != http.StatusNotFound {
		t.Fatalf("status: got %d, want 404 — nothing has been prepared", res.StatusCode)
	}
	if h.dispatcher.calls != 0 {
		t.Error("a GET dispatched work")
	}
}

func TestExportRedirectsToAFinishedRescale(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newMediaHarness(t, user)
	rescaleReady(t, h, user)
	h.tasks.seed(mediatasks.Record{
		ID: testMediaTaskID, OwnerID: user.ID, Kind: mediatasks.KindRescale,
		State: mediatasks.StateCompleted,
		Result: map[string]any{
			"object_key": "media/o/j/scaled-1280x720.mp4",
		},
	}, rescaleKey(testJobID, "1280x720"))

	res, _ := h.call(t, http.MethodGet, "/api/export/"+testJobID+"?resolution=1280x720",
		nil, h.as(t, user))

	if res.StatusCode != http.StatusFound {
		t.Fatalf("status: got %d, want 302", res.StatusCode)
	}
	if h.presigner.key != "media/o/j/scaled-1280x720.mp4" {
		t.Errorf("signed the wrong object: %s", h.presigner.key)
	}
	// The resolution is in the filename so two exports of one job do not
	// collide in a downloads folder.
	if !strings.Contains(h.presigner.disposition, "1280x720") {
		t.Errorf("disposition: %s", h.presigner.disposition)
	}
}

func TestExportReportsARescaleThatIsStillRunning(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newMediaHarness(t, user)
	rescaleReady(t, h, user)
	h.tasks.seed(mediatasks.Record{
		ID: testMediaTaskID, OwnerID: user.ID, Kind: mediatasks.KindRescale,
		State: mediatasks.StateQueued,
	}, rescaleKey(testJobID, "1280x720"))

	res, body := h.call(t, http.MethodGet, "/api/export/"+testJobID+"?resolution=1280x720",
		nil, h.as(t, user))

	if res.StatusCode != http.StatusAccepted {
		t.Fatalf("status: got %d, want 202", res.StatusCode)
	}
	if body["task_id"] != testMediaTaskID {
		t.Errorf("body: %v", body)
	}
}

// --- polling --------------------------------------------------------------

func TestPollingHidesAResultUntilThereIsOne(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newMediaHarness(t, user)
	h.tasks.seed(mediatasks.Record{
		ID: testMediaTaskID, OwnerID: user.ID, Kind: mediatasks.KindCompress,
		State: mediatasks.StateQueued,
		// A stale result from an earlier attempt must not be reported as this
		// one's answer.
		Result: map[string]any{"compressed": true},
	}, "")

	res, body := h.call(t, http.MethodGet, "/api/media-tasks/"+testMediaTaskID, nil, h.as(t, user))

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200", res.StatusCode)
	}
	if _, present := body["result"]; present {
		t.Errorf("an unfinished task reported a result: %v", body)
	}
	if body["poll_after_ms"] == nil {
		t.Error("an unfinished task should tell the client when to ask again")
	}
}

func TestPollingRefusesSomeoneElsesTask(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	other := testUser(t, adminID, "other", users.RoleUser)
	h := newMediaHarness(t, user, other)
	h.tasks.seed(mediatasks.Record{
		ID: testMediaTaskID, OwnerID: user.ID, Kind: mediatasks.KindCompress,
		State: mediatasks.StateCompleted,
	}, "")

	res, _ := h.call(t, http.MethodGet, "/api/media-tasks/"+testMediaTaskID, nil, h.as(t, other))

	if res.StatusCode != http.StatusNotFound {
		t.Fatalf("status: got %d, want 404", res.StatusCode)
	}
}

// --- the compress verdict -------------------------------------------------

func internalCall(t *testing.T, h *mediaHarness, path string, body any) *http.Response {
	t.Helper()
	res, _ := h.call(t, http.MethodPost, path, body, withBearer(testInternal))
	return res
}

// The point of the whole feature: a smaller file becomes the upload's file.
func TestACompletedCompressionRepointsTheUpload(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newMediaHarness(t, user)
	h.tasks.seed(mediatasks.Record{
		ID: testMediaTaskID, OwnerID: user.ID, Kind: mediatasks.KindCompress,
		State: mediatasks.StateQueued, UploadID: testVideoID,
		Params: map[string]any{"input_key": "uploads/o/u/original.mp4"},
	}, "")

	res := internalCall(t, h, "/internal/media-tasks/"+testMediaTaskID+"/complete",
		map[string]any{"worker_id": "beam-cpu", "result": map[string]any{
			"compressed": true,
			"object_key": "media/o/u/compressed.mp4",
			"byte_size":  1234,
			"checksum":   strings.Repeat("a", 64),
		}})

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200", res.StatusCode)
	}
	if h.replacer.uploadID != testVideoID {
		t.Fatalf("repointed the wrong upload: %q", h.replacer.uploadID)
	}
	if h.replacer.previousKey != "uploads/o/u/original.mp4" {
		t.Errorf("previous key: %q — the guard is what stops a stale task moving the row", h.replacer.previousKey)
	}
	if h.replacer.replacement.ObjectKey != "media/o/u/compressed.mp4" {
		t.Errorf("replacement: %+v", h.replacer.replacement)
	}
	// Only after the row stopped referencing it.
	if len(h.deleter.deleted) != 1 || h.deleter.deleted[0] != "uploads/o/u/original.mp4" {
		t.Errorf("deleted: %v, want only the superseded original", h.deleter.deleted)
	}
}

// A re-encode that came out no smaller is not a failure and must not touch the
// upload — the original is still the best copy there is.
func TestACompressionThatSavedNothingLeavesTheUploadAlone(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newMediaHarness(t, user)
	h.tasks.seed(mediatasks.Record{
		ID: testMediaTaskID, OwnerID: user.ID, Kind: mediatasks.KindCompress,
		State: mediatasks.StateQueued, UploadID: testVideoID,
		Params: map[string]any{"input_key": "uploads/o/u/original.mp4"},
	}, "")

	internalCall(t, h, "/internal/media-tasks/"+testMediaTaskID+"/complete",
		map[string]any{"worker_id": "beam-cpu", "result": map[string]any{"compressed": false}})

	if h.replacer.calls != 0 {
		t.Error("repointed the upload for a compression that saved nothing")
	}
	if len(h.deleter.deleted) != 0 {
		t.Errorf("deleted %v — the original is still the upload's only copy", h.deleter.deleted)
	}
}

// Beam retries a task whose callback did not land, so the same verdict arrives
// twice. The second must change nothing.
func TestARepeatedVerdictDoesNotRepointTwice(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newMediaHarness(t, user)
	h.tasks.seed(mediatasks.Record{
		ID: testMediaTaskID, OwnerID: user.ID, Kind: mediatasks.KindCompress,
		State: mediatasks.StateQueued, UploadID: testVideoID,
		Params: map[string]any{"input_key": "uploads/o/u/original.mp4"},
	}, "")
	verdict := map[string]any{"worker_id": "beam-cpu", "result": map[string]any{
		"compressed": true, "object_key": "media/o/u/compressed.mp4",
		"byte_size": 1234, "checksum": strings.Repeat("a", 64),
	}}

	internalCall(t, h, "/internal/media-tasks/"+testMediaTaskID+"/complete", verdict)
	res := internalCall(t, h, "/internal/media-tasks/"+testMediaTaskID+"/complete", verdict)

	// Still a 200: the worker's job is done either way, and an error would
	// make it retry forever.
	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200", res.StatusCode)
	}
	if h.replacer.calls != 1 {
		t.Errorf("repointed %d times, want 1", h.replacer.calls)
	}
}

// A verdict that arrived for an upload that had already moved on leaves an
// object nothing points at, and it is deleted rather than left to bill.
func TestAnUnadoptedCompressionDeletesItsOwnOutput(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newMediaHarness(t, user)
	h.replacer.applied = false
	h.tasks.seed(mediatasks.Record{
		ID: testMediaTaskID, OwnerID: user.ID, Kind: mediatasks.KindCompress,
		State: mediatasks.StateQueued, UploadID: testVideoID,
		Params: map[string]any{"input_key": "uploads/o/u/original.mp4"},
	}, "")

	internalCall(t, h, "/internal/media-tasks/"+testMediaTaskID+"/complete",
		map[string]any{"worker_id": "beam-cpu", "result": map[string]any{
			"compressed": true, "object_key": "media/o/u/compressed.mp4",
			"byte_size": 1234, "checksum": strings.Repeat("a", 64),
		}})

	if len(h.deleter.deleted) != 1 || h.deleter.deleted[0] != "media/o/u/compressed.mp4" {
		t.Errorf("deleted: %v, want the orphaned output — never the original", h.deleter.deleted)
	}
}

// The callbacks carry a shared secret and nothing else. Without it they are
// the one surface that can move another account's media.
func TestTheMediaCallbacksRefuseAnUnauthenticatedCaller(t *testing.T) {
	user := testUser(t, regularID, "regular", users.RoleUser)
	h := newMediaHarness(t, user)

	for _, path := range []string{
		"/internal/media-tasks/" + testMediaTaskID + "/complete",
		"/internal/media-tasks/" + testMediaTaskID + "/fail",
	} {
		res, _ := h.call(t, http.MethodPost, path, map[string]any{"worker_id": "x"})
		if res.StatusCode != http.StatusUnauthorized {
			t.Errorf("%s: got %d, want 401", path, res.StatusCode)
		}
	}
}
