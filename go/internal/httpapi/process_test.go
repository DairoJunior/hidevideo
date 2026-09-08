package httpapi

import (
	"context"
	"errors"
	"net/http"
	"strings"
	"testing"

	"github.com/DairoJunior/hidevideo/go/internal/dispatch"

	"github.com/DairoJunior/hidevideo/go/internal/jobs"
	"github.com/DairoJunior/hidevideo/go/internal/mediatasks"
	"github.com/DairoJunior/hidevideo/go/internal/uploads"
	"github.com/DairoJunior/hidevideo/go/internal/users"
)

type fakeEnqueuer struct {
	jobID  string
	err    error
	last   jobs.NewJob
	quotas jobs.Quotas
	calls  int
}

func (f *fakeEnqueuer) Create(_ context.Context, job jobs.NewJob, quotas jobs.Quotas) (string, error) {
	f.calls++
	f.last, f.quotas = job, quotas
	if f.err != nil {
		return "", f.err
	}
	return f.jobID, nil
}

type fakeUploads struct {
	byID map[string]uploads.Record
	err  error
}

func (f *fakeUploads) GetOwned(_ context.Context, uploadID, ownerID string) (uploads.Record, error) {
	if f.err != nil {
		return uploads.Record{}, f.err
	}
	record, ok := f.byID[uploadID]
	if !ok || record.OwnerID != ownerID {
		return uploads.Record{}, uploads.ErrNotFound
	}
	return record, nil
}

func (f *fakeUploads) GetAny(_ context.Context, uploadID string) (uploads.Record, error) {
	if f.err != nil {
		return uploads.Record{}, f.err
	}
	record, ok := f.byID[uploadID]
	if !ok {
		return uploads.Record{}, uploads.ErrNotFound
	}
	return record, nil
}

const (
	testVideoID = "1d07a94a-2fe6-4841-b910-fffa85727dc8"
	testJobUUID = "3f2504e0-4f89-41d3-9a0c-0305e82c3301"
)

func withProcess(t *testing.T, h *harness, enqueue *fakeEnqueuer, store *fakeUploads) {
	t.Helper()
	h.server.enqueue = enqueue
	h.server.uploads = store
	h.server.cfg.Jobs.MaxActivePerUser = 2
	h.server.cfg.Jobs.MaxPendingGlobal = 100
	// The production default, pinned: config reads this as on unless an
	// operator sets it to "0", and every existing case here predates the flag
	// and expects it.
	h.server.cfg.RequireUploadValidation = true
	h.handler = h.server.Handler()
}

func uploadOwnedBy(ownerID string) *fakeUploads {
	return &fakeUploads{byID: map[string]uploads.Record{
		testVideoID: {UploadID: testVideoID, OwnerID: ownerID, Kind: "video", State: "available"},
	}}
}

func processHarness(t *testing.T, user users.User) (*harness, *fakeEnqueuer, *fakeUploads) {
	t.Helper()
	h := newAuthHarness(t, user)
	enqueue := &fakeEnqueuer{jobID: testJobUUID}
	store := uploadOwnedBy(user.ID)
	withProcess(t, h, enqueue, store)
	return h, enqueue, store
}

func grantedUser(t *testing.T, modules ...string) users.User {
	t.Helper()
	user := testUser(t, regularID, "regular", users.RoleUser)
	user.AllowedModules = modules
	return user
}

func TestProcessEnqueuesAJob(t *testing.T) {
	user := grantedUser(t, "hide_video_1")
	h, enqueue, _ := processHarness(t, user)

	res, body := h.call(t, http.MethodPost, "/api/process", map[string]any{
		"video_id": testVideoID, "hide_mode": "hide_video_1", "method": "pgd",
	}, withCookie("adv_session", h.token(t, user, nil)))

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
	}
	// The keys frontend/js/app.js reads off this response.
	if body["job_id"] != testJobUUID || body["status"] != "pending" {
		t.Errorf("body: %v", body)
	}
	if body["execution_route"] != "cloud" {
		t.Errorf("execution_route: %v", body["execution_route"])
	}
	if reasons, _ := body["execution_reasons"].([]any); len(reasons) == 0 {
		t.Error("a routing decision should come with its reasons")
	}

	// The pool is decided here, so dispatch has nothing left to work out.
	if enqueue.last.Pool != "cuda" || enqueue.last.ModuleID != "hide_video_1" {
		t.Errorf("enqueued: module=%q pool=%q", enqueue.last.ModuleID, enqueue.last.Pool)
	}
	// The owner comes from the session, never the body.
	if enqueue.last.OwnerID != user.ID {
		t.Errorf("owner: got %q, want the session's user", enqueue.last.OwnerID)
	}
	// Every parameter, defaults filled, plus how the route was chosen.
	if enqueue.last.Config["eps"] == nil || enqueue.last.Config["metadata_clean"] != true {
		t.Errorf("defaults are missing from the stored config: %v", enqueue.last.Config)
	}
	if enqueue.last.Config["execution_route"] != "cloud" ||
		enqueue.last.Config["execution_policy_version"] != 1 {
		t.Errorf("the routing decision was not recorded: %v", enqueue.last.Config)
	}
}

func TestProcessRoutesModulesToPools(t *testing.T) {
	want := map[string]string{
		"hide_video_1": "cuda", "hide_video_3": "cuda",
		"hide_video_2": "cpu", "hide_image_1": "cpu", "hide_image_2": "cpu",
		"hide_video_4": "whisper",
	}
	for module, pool := range want {
		t.Run(module, func(t *testing.T) {
			user := grantedUser(t, module)
			h, enqueue, _ := processHarness(t, user)

			body := map[string]any{"video_id": testVideoID, "hide_mode": module}
			if module == "hide_video_4" {
				body["hv4_target_text"] = "olá"
			}
			res, decoded := h.call(t, http.MethodPost, "/api/process", body,
				withCookie("adv_session", h.token(t, user, nil)))

			if res.StatusCode != http.StatusOK {
				t.Fatalf("status: got %d (%v)", res.StatusCode, decoded)
			}
			if enqueue.last.Pool != pool {
				t.Errorf("pool: got %q, want %q", enqueue.last.Pool, pool)
			}
		})
	}
}

// The frontend hides modules a user was not granted; nothing stops the request
// being made directly, which is why the check is here too.
func TestProcessRefusesAModuleTheUserWasNotGranted(t *testing.T) {
	user := grantedUser(t, "hide_video_2")
	h, enqueue, _ := processHarness(t, user)

	res, body := h.call(t, http.MethodPost, "/api/process", map[string]any{
		"video_id": testVideoID, "hide_mode": "hide_video_1",
	}, withCookie("adv_session", h.token(t, user, nil)))

	if res.StatusCode != http.StatusForbidden {
		t.Fatalf("status: got %d, want 403 (%v)", res.StatusCode, body)
	}
	if body["detail"] != "You do not have access to this module." {
		t.Errorf("detail: %v", body["detail"])
	}
	if enqueue.calls != 0 {
		t.Error("a refused module still reached the queue")
	}
}

// An admin has every module regardless of what is stored for them.
func TestProcessAllowsAdminsEveryModule(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)
	enqueue := &fakeEnqueuer{jobID: testJobUUID}
	// Owned by somebody else entirely.
	withProcess(t, h, enqueue, uploadOwnedBy(regularID))

	res, body := h.call(t, http.MethodPost, "/api/process", map[string]any{
		"video_id": testVideoID, "hide_mode": "hide_video_3",
	}, withCookie("adv_session", h.token(t, admin, nil)))

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
	}
}

// Another user's upload is indistinguishable from one that does not exist.
func TestProcessIsIDORSafe(t *testing.T) {
	user := grantedUser(t, "hide_video_1")

	foreign := newAuthHarness(t, user)
	withProcess(t, foreign, &fakeEnqueuer{jobID: testJobUUID}, uploadOwnedBy(adminID))
	foreignRes, foreignBody := foreign.call(t, http.MethodPost, "/api/process",
		map[string]any{"video_id": testVideoID, "hide_mode": "hide_video_1"},
		withCookie("adv_session", foreign.token(t, user, nil)))

	missing := newAuthHarness(t, user)
	withProcess(t, missing, &fakeEnqueuer{jobID: testJobUUID}, &fakeUploads{byID: map[string]uploads.Record{}})
	missingRes, missingBody := missing.call(t, http.MethodPost, "/api/process",
		map[string]any{"video_id": testVideoID, "hide_mode": "hide_video_1"},
		withCookie("adv_session", missing.token(t, user, nil)))

	if foreignRes.StatusCode != http.StatusNotFound || missingRes.StatusCode != http.StatusNotFound {
		t.Fatalf("statuses: foreign %d, missing %d", foreignRes.StatusCode, missingRes.StatusCode)
	}
	if foreignBody["detail"] != missingBody["detail"] {
		t.Errorf("the two 404s differ: %q vs %q", foreignBody["detail"], missingBody["detail"])
	}
}

// The web tier dispatches; it does not run pipelines. A caller insisting on
// local execution gets told, rather than silently getting cloud.
func TestProcessRefusesLocalExecution(t *testing.T) {
	user := grantedUser(t, "hide_video_1")
	h, enqueue, _ := processHarness(t, user)

	res, body := h.call(t, http.MethodPost, "/api/process", map[string]any{
		"video_id": testVideoID, "hide_mode": "hide_video_1", "execution_route": "local",
	}, withCookie("adv_session", h.token(t, user, nil)))

	if res.StatusCode != http.StatusConflict {
		t.Fatalf("status: got %d, want 409 (%v)", res.StatusCode, body)
	}
	// frontend/js/execution-routing.js reads detail.message and detail.decision.
	detail, ok := body["detail"].(map[string]any)
	if !ok {
		t.Fatalf("detail should be an object the routing client can read: %v", body["detail"])
	}
	if detail["message"] == nil || detail["decision"] == nil {
		t.Errorf("detail: %v", detail)
	}
	if enqueue.calls != 0 {
		t.Error("a refused route still reached the queue")
	}
}

func TestProcessQuotaFailuresAre429(t *testing.T) {
	cases := map[string]error{
		"This upload already has an active job": jobs.ErrDuplicateJob,
		"Too many active jobs for this account": jobs.ErrUserBusy,
		"Processing queue is temporarily full":  jobs.ErrQueueFull,
	}
	user := grantedUser(t, "hide_video_1")

	for message, err := range cases {
		t.Run(message, func(t *testing.T) {
			h, enqueue, store := processHarness(t, user)
			enqueue.err = err
			withProcess(t, h, enqueue, store)

			res, body := h.call(t, http.MethodPost, "/api/process", map[string]any{
				"video_id": testVideoID, "hide_mode": "hide_video_1",
			}, withCookie("adv_session", h.token(t, user, nil)))

			if res.StatusCode != http.StatusTooManyRequests {
				t.Fatalf("status: got %d, want 429 (%v)", res.StatusCode, body)
			}
			// The message tells the user which limit they hit.
			if body["detail"] != message {
				t.Errorf("detail: got %v, want %q", body["detail"], message)
			}
		})
	}
}

func TestProcessValidatesTheConfig(t *testing.T) {
	user := grantedUser(t, "hide_video_1", "hide_video_4")
	cases := map[string]map[string]any{
		"missing video_id":   {"hide_mode": "hide_video_1"},
		"unknown module":     {"video_id": testVideoID, "hide_mode": "hide_video_9"},
		"eps out of range":   {"video_id": testVideoID, "eps": 5.0},
		"hv4 with no target": {"video_id": testVideoID, "hide_mode": "hide_video_4"},
		"bad audio mode":     {"video_id": testVideoID, "audio_mode": "teleport"},
	}

	for name, body := range cases {
		t.Run(name, func(t *testing.T) {
			h, enqueue, _ := processHarness(t, user)

			res, decoded := h.call(t, http.MethodPost, "/api/process", body,
				withCookie("adv_session", h.token(t, user, nil)))

			if res.StatusCode != http.StatusUnprocessableEntity {
				t.Fatalf("status: got %d, want 422 (%v)", res.StatusCode, decoded)
			}
			if enqueue.calls != 0 {
				t.Error("an invalid request reached the queue")
			}
		})
	}
}

func TestProcessValidatesTheFaceReference(t *testing.T) {
	user := grantedUser(t, "hide_video_1")
	const referenceID = "4f4cdc8c-4a05-4e83-9bb6-4dfda5c4523d"

	t.Run("missing", func(t *testing.T) {
		h, enqueue, _ := processHarness(t, user)
		res, body := h.call(t, http.MethodPost, "/api/process", map[string]any{
			"video_id": testVideoID, "hide_mode": "hide_video_1",
			"face_attack": true, "face_mode": "impersonate", "face_reference_id": referenceID,
		}, withCookie("adv_session", h.token(t, user, nil)))
		if res.StatusCode != http.StatusNotFound || body["detail"] != "Face reference not found" {
			t.Errorf("got %d %v", res.StatusCode, body)
		}
		if enqueue.calls != 0 {
			t.Error("a bad reference still reached the queue")
		}
	})

	t.Run("wrong kind", func(t *testing.T) {
		h, enqueue, store := processHarness(t, user)
		store.byID[referenceID] = uploads.Record{
			UploadID: referenceID, OwnerID: user.ID, Kind: "video",
		}
		withProcess(t, h, enqueue, store)

		res, body := h.call(t, http.MethodPost, "/api/process", map[string]any{
			"video_id": testVideoID, "hide_mode": "hide_video_1",
			"face_attack": true, "face_mode": "impersonate", "face_reference_id": referenceID,
		}, withCookie("adv_session", h.token(t, user, nil)))
		if res.StatusCode != http.StatusBadRequest || body["detail"] != "Invalid face reference" {
			t.Errorf("got %d %v", res.StatusCode, body)
		}
	})

	t.Run("accepted", func(t *testing.T) {
		h, enqueue, store := processHarness(t, user)
		store.byID[referenceID] = uploads.Record{
			UploadID: referenceID, OwnerID: user.ID, Kind: "image",
		}
		withProcess(t, h, enqueue, store)

		res, body := h.call(t, http.MethodPost, "/api/process", map[string]any{
			"video_id": testVideoID, "hide_mode": "hide_video_1",
			"face_attack": true, "face_mode": "impersonate", "face_reference_id": referenceID,
		}, withCookie("adv_session", h.token(t, user, nil)))
		if res.StatusCode != http.StatusOK {
			t.Fatalf("got %d %v", res.StatusCode, body)
		}
	})
}

func TestProcessRequiresAuthentication(t *testing.T) {
	h := newAuthHarness(t)
	withProcess(t, h, &fakeEnqueuer{}, &fakeUploads{byID: map[string]uploads.Record{}})

	res, body := h.call(t, http.MethodPost, "/api/process",
		map[string]any{"video_id": testVideoID})
	if res.StatusCode != http.StatusUnauthorized {
		t.Errorf("got %d %v", res.StatusCode, body)
	}
}

// The route is only mounted when its dependencies exist, so an install without
// them keeps falling through to the Python app.
func TestProcessAbsentWithoutItsDependencies(t *testing.T) {
	user := grantedUser(t, "hide_video_1")
	h := newAuthHarness(t, user)

	res, _ := h.call(t, http.MethodPost, "/api/process",
		map[string]any{"video_id": testVideoID},
		withCookie("adv_session", h.token(t, user, nil)))
	if res.StatusCode != http.StatusNotFound {
		t.Errorf("got %d, want 404", res.StatusCode)
	}
}

func TestProcessPassesTheConfiguredQuotas(t *testing.T) {
	user := grantedUser(t, "hide_video_1")
	h, enqueue, _ := processHarness(t, user)

	h.call(t, http.MethodPost, "/api/process", map[string]any{
		"video_id": testVideoID, "hide_mode": "hide_video_1",
	}, withCookie("adv_session", h.token(t, user, nil)))

	if enqueue.quotas.MaxActivePerUser != 2 || enqueue.quotas.MaxPendingGlobal != 100 {
		t.Errorf("quotas: %+v", enqueue.quotas)
	}
}

// --- dispatch -------------------------------------------------------------

type fakeDispatcher struct {
	taskID string
	err    error
	pool   string
	job    dispatch.Job
	calls  int
}

func (f *fakeDispatcher) Dispatch(_ context.Context, pool string, job dispatch.Job) (string, error) {
	f.calls++
	f.pool, f.job = pool, job
	return f.taskID, f.err
}

type fakeJobsDispatch struct {
	dispatched  []string
	taskIDs     []string
	failed      []string
	reasons     []string
	markMoved   bool
	markErr     error
	markFailErr error
}

func (f *fakeJobsDispatch) MarkDispatched(_ context.Context, jobID, taskID string) (bool, error) {
	f.dispatched = append(f.dispatched, jobID)
	f.taskIDs = append(f.taskIDs, taskID)
	return f.markMoved, f.markErr
}

func withDispatch(t *testing.T, h *harness, d *fakeDispatcher, marks *fakeJobsDispatch) {
	t.Helper()
	marks.markMoved = true
	h.server.dispatcher = d
	h.server.jobsDispatch = marks
	h.handler = h.server.Handler()
}

func TestProcessDispatchesAndQueues(t *testing.T) {
	user := grantedUser(t, "hide_video_1")
	h, enqueue, store := processHarness(t, user)
	store.byID[testVideoID] = uploads.Record{
		UploadID: testVideoID, OwnerID: user.ID, Kind: "video", State: "available",
		ObjectKey: "uploads/owner/upload/original.mp4",
	}
	dispatcher := &fakeDispatcher{taskID: "beam-task-9"}
	marks := &fakeJobsDispatch{}
	withProcess(t, h, enqueue, store)
	withDispatch(t, h, dispatcher, marks)

	res, body := h.call(t, http.MethodPost, "/api/process", map[string]any{
		"video_id": testVideoID, "hide_mode": "hide_video_1",
	}, withCookie("adv_session", h.token(t, user, nil)))

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
	}
	// The client is told the state the row is actually in.
	if body["status"] != "queued" {
		t.Errorf("status: got %v, want queued", body["status"])
	}
	if dispatcher.pool != "cuda" {
		t.Errorf("pool: got %q, want cuda", dispatcher.pool)
	}
	// A worker holds no database credentials, so the input location travels
	// with the job.
	if dispatcher.job.InputKey != "uploads/owner/upload/original.mp4" {
		t.Errorf("input_key: got %q", dispatcher.job.InputKey)
	}
	if dispatcher.job.JobID != testJobUUID || dispatcher.job.OwnerID != user.ID {
		t.Errorf("dispatched job: %+v", dispatcher.job)
	}
	if dispatcher.job.Config["hide_mode"] != "hide_video_1" {
		t.Errorf("the config did not travel: %v", dispatcher.job.Config)
	}
	if len(marks.taskIDs) != 1 || marks.taskIDs[0] != "beam-task-9" {
		t.Errorf("task id recorded: %v", marks.taskIDs)
	}
}

// Without a dispatcher the job stays pending for the Postgres lease worker,
// which is how the route behaved before the task queue existed.
func TestProcessLeavesJobsPendingWithoutADispatcher(t *testing.T) {
	user := grantedUser(t, "hide_video_1")
	h, _, _ := processHarness(t, user)

	_, body := h.call(t, http.MethodPost, "/api/process", map[string]any{
		"video_id": testVideoID, "hide_mode": "hide_video_1",
	}, withCookie("adv_session", h.token(t, user, nil)))

	if body["status"] != "pending" {
		t.Errorf("status: got %v, want pending", body["status"])
	}
}

// A job the platform will not take is left pending with no dispatched_at,
// which is exactly what the reconciler sweeps for. The request succeeds and
// reports the state the row is really in, so a platform blip resolves itself
// instead of burning the user's request.
func TestProcessLeavesARefusedDispatchForTheReconciler(t *testing.T) {
	cases := map[string]error{
		"platform down": dispatch.ErrUnavailable,
		"pool missing":  dispatch.ErrNoPool,
	}
	user := grantedUser(t, "hide_video_1")

	for name, dispatchErr := range cases {
		t.Run(name, func(t *testing.T) {
			h, enqueue, store := processHarness(t, user)
			dispatcher := &fakeDispatcher{err: dispatchErr}
			marks := &fakeJobsDispatch{}
			withProcess(t, h, enqueue, store)
			withDispatch(t, h, dispatcher, marks)

			res, body := h.call(t, http.MethodPost, "/api/process", map[string]any{
				"video_id": testVideoID, "hide_mode": "hide_video_1",
			}, withCookie("adv_session", h.token(t, user, nil)))

			if res.StatusCode != http.StatusOK {
				t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
			}
			// Honest about where it got to, rather than claiming queued.
			if body["status"] != "pending" {
				t.Errorf("status: got %v, want pending", body["status"])
			}
			if len(marks.dispatched) != 0 {
				t.Error("a refused job was marked queued")
			}
			// The internal error must not reach the user.
			if detail, _ := body["detail"].(string); strings.Contains(detail, "dispatch") {
				t.Errorf("the internal reason leaked: %q", detail)
			}
		})
	}
}

// The task is queued and will run; only the bookkeeping failed. The worker's
// first callback moves the row on regardless, so this must not be reported as
// a failure to the user.
func TestProcessSucceedsWhenOnlyTheBookkeepingFails(t *testing.T) {
	user := grantedUser(t, "hide_video_1")
	h, enqueue, store := processHarness(t, user)
	dispatcher := &fakeDispatcher{taskID: "beam-task-9"}
	marks := &fakeJobsDispatch{markErr: errors.New("connection reset")}
	withProcess(t, h, enqueue, store)
	withDispatch(t, h, dispatcher, marks)

	res, body := h.call(t, http.MethodPost, "/api/process", map[string]any{
		"video_id": testVideoID, "hide_mode": "hide_video_1",
	}, withCookie("adv_session", h.token(t, user, nil)))

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
	}
	if len(marks.failed) != 0 {
		t.Error("a queued task was failed because its bookkeeping did not land")
	}
}

// A dispatcher is only consulted once the job row exists, so a refused request
// never reaches the platform.
func TestProcessDoesNotDispatchARefusedRequest(t *testing.T) {
	user := grantedUser(t, "hide_video_2")
	h, enqueue, store := processHarness(t, user)
	dispatcher := &fakeDispatcher{taskID: "x"}
	withProcess(t, h, enqueue, store)
	withDispatch(t, h, dispatcher, &fakeJobsDispatch{})

	// A module this user was not granted.
	h.call(t, http.MethodPost, "/api/process", map[string]any{
		"video_id": testVideoID, "hide_mode": "hide_video_1",
	}, withCookie("adv_session", h.token(t, user, nil)))

	if dispatcher.calls != 0 {
		t.Error("a refused request was dispatched")
	}
}

// An upload whose bytes nothing has looked at must not reach a worker.
// Dispatching one means paying for a container to open a file that was
// rejected, or that was never validated at all.
func TestProcessRefusesAnUnvalidatedUpload(t *testing.T) {
	cases := map[string]uploads.Record{
		"still being validated": {
			UploadID: testVideoID, OwnerID: regularID, Kind: "video",
			State: "available", MultipartState: uploads.StateUnverified,
		},
		"rejected by validation": {
			UploadID: testVideoID, OwnerID: regularID, Kind: "video",
			State: "deleted", MultipartState: uploads.StateRejected,
		},
		"expired": {
			UploadID: testVideoID, OwnerID: regularID, Kind: "video", State: "expired",
		},
	}
	user := grantedUser(t, "hide_video_1")

	for name, record := range cases {
		t.Run(name, func(t *testing.T) {
			h, enqueue, store := processHarness(t, user)
			store.byID[testVideoID] = record
			withProcess(t, h, enqueue, store)

			res, body := h.call(t, http.MethodPost, "/api/process", map[string]any{
				"video_id": testVideoID, "hide_mode": "hide_video_1",
			}, withCookie("adv_session", h.token(t, user, nil)))

			// 409, not 404: the upload exists and is theirs, it is just not
			// ready — and the two mean different things to whoever is waiting.
			if res.StatusCode != http.StatusConflict {
				t.Fatalf("status: got %d, want 409 (%v)", res.StatusCode, body)
			}
			if enqueue.calls != 0 {
				t.Error("an unvalidated upload was enqueued")
			}
			detail, _ := body["detail"].(string)
			if detail == "" {
				t.Error("the refusal should explain itself")
			}
			// A file still in the queue is worth waiting for; a rejected one
			// is not, and the wording says so.
			if record.MultipartState == uploads.StateUnverified &&
				!strings.Contains(detail, "verificado") {
				t.Errorf("a file being validated should say so: %q", detail)
			}
		})
	}
}

// With no validate pool deployed, an upload can never earn a verdict — so the
// flag has to be able to let one through, or the product has no path at all
// from a file in the bucket to a job.
func TestProcessAcceptsAnUnvalidatedUploadWhenValidationIsNotRequired(t *testing.T) {
	user := grantedUser(t, "hide_video_1")
	h, enqueue, store := processHarness(t, user)
	store.byID[testVideoID] = uploads.Record{
		UploadID: testVideoID, OwnerID: regularID, Kind: "video",
		State: "available", MultipartState: uploads.StateUnverified,
	}
	withProcess(t, h, enqueue, store)
	h.server.cfg.RequireUploadValidation = false
	h.handler = h.server.Handler()

	res, body := h.call(t, http.MethodPost, "/api/process", map[string]any{
		"video_id": testVideoID, "hide_mode": "hide_video_1",
	}, withCookie("adv_session", h.token(t, user, nil)))

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
	}
	if enqueue.calls != 1 {
		t.Errorf("enqueued %d times, want 1", enqueue.calls)
	}
}

// The flag relaxes "nobody has looked at this yet". It must not relax "there is
// nothing there" — a rejected upload has had its object deleted by the worker
// that refused it, so dispatching one buys a container to open a missing file.
// This is the assertion that stops the flag from becoming "process anything".
func TestProcessStillRefusesARejectedUploadWithValidationOff(t *testing.T) {
	user := grantedUser(t, "hide_video_1")
	for name, record := range map[string]uploads.Record{
		"rejected": {
			UploadID: testVideoID, OwnerID: regularID, Kind: "video",
			State: "deleted", MultipartState: uploads.StateRejected,
		},
		"expired": {
			UploadID: testVideoID, OwnerID: regularID, Kind: "video", State: "expired",
		},
	} {
		t.Run(name, func(t *testing.T) {
			h, enqueue, store := processHarness(t, user)
			store.byID[testVideoID] = record
			withProcess(t, h, enqueue, store)
			h.server.cfg.RequireUploadValidation = false
			h.handler = h.server.Handler()

			res, body := h.call(t, http.MethodPost, "/api/process", map[string]any{
				"video_id": testVideoID, "hide_mode": "hide_video_1",
			}, withCookie("adv_session", h.token(t, user, nil)))

			if res.StatusCode != http.StatusConflict {
				t.Fatalf("status: got %d, want 409 (%v)", res.StatusCode, body)
			}
			if enqueue.calls != 0 {
				t.Error("an upload with no object behind it was enqueued")
			}
		})
	}
}

// --- the impersonation reference ------------------------------------------

// referenceHarness wires process plus the media-task ledger, with an image the
// caller owns standing in for the reference photo.
func referenceHarness(t *testing.T, user users.User) (*harness, *fakeEnqueuer, *fakeMediaTasks) {
	t.Helper()
	h := newAuthHarness(t, user)
	enqueue := &fakeEnqueuer{jobID: testJobUUID}
	store := &fakeUploads{byID: map[string]uploads.Record{
		testVideoID: {UploadID: testVideoID, OwnerID: user.ID, Kind: "video", State: "available"},
		testRefID: {
			UploadID: testRefID, OwnerID: user.ID, Kind: "image", State: "available",
			ObjectKey: "uploads/o/r/original.jpg",
		},
	}}
	tasks := newFakeMediaTasks()
	withProcess(t, h, enqueue, store)
	h.server.mediaTasks = tasks
	h.handler = h.server.Handler()
	return h, enqueue, tasks
}

const testRefID = "b2c3d4e5-6f70-4811-9223-334455667788"

func impersonateBody() map[string]any {
	return map[string]any{
		"video_id": testVideoID, "hide_mode": "hide_video_1",
		"face_attack": true, "face_mode": "impersonate",
		"face_reference_id": testRefID,
	}
}

// The whole point of resolving here: a worker holds no database credentials,
// so where the reference lives has to travel with the job.
func TestProcessPutsTheReferenceKeysInTheConfig(t *testing.T) {
	user := grantedUser(t, "hide_video_1")
	h, enqueue, tasks := referenceHarness(t, user)
	tasks.seed(mediatasks.Record{
		ID: testMediaTaskID, OwnerID: user.ID, Kind: mediatasks.KindReferenceFace,
		State:  mediatasks.StateCompleted,
		Result: map[string]any{"object_key": "media/o/r/embedding.pt"},
	}, mediatasks.KindReferenceFace+":uploads/o/r/original.jpg")

	res, _ := h.call(t, http.MethodPost, "/api/process", impersonateBody(),
		withCookie("adv_session", h.token(t, user, nil)))

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200", res.StatusCode)
	}
	if enqueue.last.Config["face_reference_embedding_key"] != "media/o/r/embedding.pt" {
		t.Errorf("embedding key: %v", enqueue.last.Config["face_reference_embedding_key"])
	}
	// The photo travels too: the ensemble path crops it rather than reading
	// the embedding.
	if enqueue.last.Config["face_reference_image_key"] != "uploads/o/r/original.jpg" {
		t.Errorf("image key: %v", enqueue.last.Config["face_reference_image_key"])
	}
}

// Refused rather than run untargeted. The user chose to impersonate a specific
// face, and silently doing something else is the worst of the three answers —
// it is also exactly what used to happen, because the lookup the attacks did
// could never succeed on a worker.
func TestProcessRefusesAReferenceWithNoEmbedding(t *testing.T) {
	user := grantedUser(t, "hide_video_1")
	h, enqueue, _ := referenceHarness(t, user)

	res, _ := h.call(t, http.MethodPost, "/api/process", impersonateBody(),
		withCookie("adv_session", h.token(t, user, nil)))

	if res.StatusCode != http.StatusConflict {
		t.Fatalf("status: got %d, want 409", res.StatusCode)
	}
	if enqueue.calls != 0 {
		t.Error("enqueued a job whose reference was never processed")
	}
}

func TestProcessRefusesAReferenceStillBeingProcessed(t *testing.T) {
	user := grantedUser(t, "hide_video_1")
	h, enqueue, tasks := referenceHarness(t, user)
	tasks.seed(mediatasks.Record{
		ID: testMediaTaskID, OwnerID: user.ID, Kind: mediatasks.KindReferenceFace,
		State: mediatasks.StateQueued,
	}, mediatasks.KindReferenceFace+":uploads/o/r/original.jpg")

	res, _ := h.call(t, http.MethodPost, "/api/process", impersonateBody(),
		withCookie("adv_session", h.token(t, user, nil)))

	if res.StatusCode != http.StatusConflict {
		t.Fatalf("status: got %d, want 409", res.StatusCode)
	}
	if enqueue.calls != 0 {
		t.Error("enqueued a job whose reference was not ready")
	}
}
