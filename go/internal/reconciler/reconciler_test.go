package reconciler

import (
	"context"
	"errors"
	"io"
	"log/slog"
	"strings"
	"testing"
	"time"

	"github.com/DairoJunior/hidevideo/go/internal/dispatch"
	"github.com/DairoJunior/hidevideo/go/internal/jobs"
	"github.com/DairoJunior/hidevideo/go/internal/mediatasks"
	"github.com/DairoJunior/hidevideo/go/internal/uploads"
)

type fakeStore struct {
	stalled  []jobs.Stalled
	retried  []string
	attempts []int
	failed   []string
	reasons  []string
	recorded map[string]string

	findErr  error
	retryErr error
	failErr  error

	pendingBefore, queuedBefore, processingBefore time.Time
	limit                                         int
}

func newStore(stalled ...jobs.Stalled) *fakeStore {
	return &fakeStore{stalled: stalled, recorded: map[string]string{}}
}

func (f *fakeStore) FindStalled(_ context.Context, pending, queued, processing time.Time, limit int) ([]jobs.Stalled, error) {
	f.pendingBefore, f.queuedBefore, f.processingBefore, f.limit = pending, queued, processing, limit
	return f.stalled, f.findErr
}

func (f *fakeStore) BeginRetry(_ context.Context, job jobs.Stalled) (int, error) {
	if f.retryErr != nil {
		return 0, f.retryErr
	}
	f.retried = append(f.retried, job.JobID)
	f.attempts = append(f.attempts, job.Attempt+1)
	return job.Attempt + 1, nil
}

func (f *fakeStore) MarkRedispatched(_ context.Context, jobID, taskID string) error {
	f.recorded[jobID] = taskID
	return nil
}

func (f *fakeStore) FailStalled(_ context.Context, job jobs.Stalled, reason string) error {
	if f.failErr != nil {
		return f.failErr
	}
	f.failed = append(f.failed, job.JobID)
	f.reasons = append(f.reasons, reason)
	return nil
}

type fakeDispatcher struct {
	taskID   string
	err      error
	attempts []int
	pools    []string
}

func (f *fakeDispatcher) Dispatch(_ context.Context, pool string, job dispatch.Job) (string, error) {
	f.pools = append(f.pools, pool)
	f.attempts = append(f.attempts, job.Attempt)
	return f.taskID, f.err
}

type fakeLeaser struct {
	held     bool
	err      error
	released int
}

func (f *fakeLeaser) TryLock(context.Context) (func(), bool, error) {
	if f.err != nil {
		return nil, false, f.err
	}
	if f.held {
		return nil, false, nil
	}
	return func() { f.released++ }, true, nil
}

func newReconciler(store Store, dispatcher dispatch.Dispatcher, leaser Leaser) *Reconciler {
	return New(store, dispatcher, leaser, Settings{
		Interval:          time.Minute,
		PendingTimeout:    2 * time.Minute,
		QueuedTimeout:     5 * time.Minute,
		ProcessingTimeout: 30 * time.Minute,
		Batch:             25,
	}, slog.New(slog.NewTextHandler(io.Discard, nil)))
}

func stalledJob(state string, attempt, max int) jobs.Stalled {
	return jobs.Stalled{
		JobID: "546ceac3-f9c9-4d4e-bbe3-bf3ae1bc3e76", OwnerID: "owner",
		UploadID: "upload", ObjectKey: "uploads/owner/upload/original.mp4",
		Pool: "cuda", State: state, Attempt: attempt, MaxTries: max,
		Config: map[string]any{"hide_mode": "hide_video_1"},
		Seen:   time.Unix(1_700_000_000, 0).UTC(),
	}
}

func TestSweepRetriesAStalledJob(t *testing.T) {
	store := newStore(stalledJob("queued", 0, 3))
	dispatcher := &fakeDispatcher{taskID: "beam-task-2"}
	leaser := &fakeLeaser{}

	if err := newReconciler(store, dispatcher, leaser).Sweep(context.Background()); err != nil {
		t.Fatalf("sweep: %v", err)
	}

	if len(store.retried) != 1 {
		t.Fatalf("retried %v", store.retried)
	}
	// The attempt the worker is told about has to be the one that was
	// recorded, or a retry looks like the first try in the worker's logs.
	if store.attempts[0] != 1 || dispatcher.attempts[0] != 1 {
		t.Errorf("attempt: recorded %v, dispatched %v", store.attempts, dispatcher.attempts)
	}
	if dispatcher.pools[0] != "cuda" {
		t.Errorf("pool: got %q", dispatcher.pools[0])
	}
	if store.recorded["546ceac3-f9c9-4d4e-bbe3-bf3ae1bc3e76"] != "beam-task-2" {
		t.Errorf("the new task id was not recorded: %v", store.recorded)
	}
	if leaser.released != 1 {
		t.Errorf("the lease was not released: %d", leaser.released)
	}
}

// The dead-letter end: a job that has used its attempts is failed with a
// reason rather than retried forever.
func TestSweepFailsAnExhaustedJob(t *testing.T) {
	store := newStore(stalledJob("processing", 3, 3))
	dispatcher := &fakeDispatcher{}

	if err := newReconciler(store, dispatcher, &fakeLeaser{}).Sweep(context.Background()); err != nil {
		t.Fatalf("sweep: %v", err)
	}

	if len(store.failed) != 1 {
		t.Fatalf("failed %v", store.failed)
	}
	if len(store.retried) != 0 || len(dispatcher.attempts) != 0 {
		t.Error("an exhausted job was retried anyway")
	}
	if store.reasons[0] != "worker_timeout:no_progress_reported" {
		t.Errorf("reason: %q", store.reasons[0])
	}
}

// The three states fail for different reasons, and whoever reads the job needs
// to be able to tell a platform that never took the work from work that
// started and stopped.
func TestExhaustedReasonsDistinguishTheStates(t *testing.T) {
	want := map[string]string{
		"pending":    "dispatch_failed:never_reached_the_worker_platform",
		"queued":     "dispatch_timeout:no_worker_started_the_job",
		"processing": "worker_timeout:no_progress_reported",
	}
	for state, reason := range want {
		store := newStore(stalledJob(state, 3, 3))
		if err := newReconciler(store, &fakeDispatcher{}, &fakeLeaser{}).Sweep(context.Background()); err != nil {
			t.Fatalf("sweep: %v", err)
		}
		if store.reasons[0] != reason {
			t.Errorf("%s: got %q, want %q", state, store.reasons[0], reason)
		}
	}
}

// The reconciler is a backstop, not an authority on liveness. A worker that
// reported in between the scan and the decision keeps its job.
func TestSweepLeavesAJobThatMovedUnderIt(t *testing.T) {
	store := newStore(stalledJob("processing", 0, 3))
	store.retryErr = jobs.ErrJobMoved
	dispatcher := &fakeDispatcher{}

	if err := newReconciler(store, dispatcher, &fakeLeaser{}).Sweep(context.Background()); err != nil {
		t.Fatalf("sweep: %v", err)
	}
	if len(dispatcher.attempts) != 0 {
		t.Error("a job that had moved on was re-dispatched")
	}
	if len(store.failed) != 0 {
		t.Error("a job that had moved on was failed")
	}
}

// The attempt is spent by the claim, so a re-dispatch that fails leaves the
// job queued for the next pass to find. That is how a platform outage clears
// itself without anyone watching.
func TestSweepLeavesAFailedRedispatchForTheNextPass(t *testing.T) {
	store := newStore(stalledJob("queued", 0, 3))
	dispatcher := &fakeDispatcher{err: dispatch.ErrUnavailable}

	if err := newReconciler(store, dispatcher, &fakeLeaser{}).Sweep(context.Background()); err != nil {
		t.Fatalf("sweep: %v", err)
	}
	if len(store.retried) != 1 {
		t.Error("the attempt was not claimed")
	}
	if len(store.failed) != 0 {
		t.Error("a job was failed on a single dispatch failure instead of being left to retry")
	}
}

// Two instances sweeping at once would re-dispatch the same job twice, so a
// pass that cannot take the lease does nothing at all.
func TestSweepDoesNothingWithoutTheLease(t *testing.T) {
	store := newStore(stalledJob("queued", 0, 3))
	dispatcher := &fakeDispatcher{}

	if err := newReconciler(store, dispatcher, &fakeLeaser{held: true}).Sweep(context.Background()); err != nil {
		t.Fatalf("sweep: %v", err)
	}
	if len(store.retried)+len(store.failed)+len(dispatcher.attempts) != 0 {
		t.Error("a sweep without the lease still acted")
	}
}

func TestSweepReleasesTheLeaseOnEveryPath(t *testing.T) {
	for name, store := range map[string]*fakeStore{
		"nothing stalled": newStore(),
		"find fails":      {findErr: errors.New("connection reset"), recorded: map[string]string{}},
		"work done":       newStore(stalledJob("queued", 0, 3)),
	} {
		t.Run(name, func(t *testing.T) {
			leaser := &fakeLeaser{}
			_ = newReconciler(store, &fakeDispatcher{}, leaser).Sweep(context.Background())
			if leaser.released != 1 {
				t.Errorf("released %d times, want 1", leaser.released)
			}
		})
	}
}

// Each state gets its own patience: a queued job is waiting on a cold start
// measured in seconds, a processing one may be inside a long pipeline step.
func TestSweepAppliesADifferentCutoffPerState(t *testing.T) {
	store := newStore()
	reconciler := newReconciler(store, &fakeDispatcher{}, &fakeLeaser{})
	now := time.Unix(1_700_000_000, 0).UTC()
	reconciler.now = func() time.Time { return now }

	if err := reconciler.Sweep(context.Background()); err != nil {
		t.Fatalf("sweep: %v", err)
	}

	if got := now.Sub(store.pendingBefore); got != 2*time.Minute {
		t.Errorf("pending cutoff: %v", got)
	}
	if got := now.Sub(store.queuedBefore); got != 5*time.Minute {
		t.Errorf("queued cutoff: %v", got)
	}
	if got := now.Sub(store.processingBefore); got != 30*time.Minute {
		t.Errorf("processing cutoff: %v", got)
	}
	// A large backlog is worked through over several ticks rather than in one
	// very long pass.
	if store.limit != 25 {
		t.Errorf("batch: %d", store.limit)
	}
}

func TestSweepReportsAFailedScan(t *testing.T) {
	store := &fakeStore{findErr: errors.New("connection reset"), recorded: map[string]string{}}
	if err := newReconciler(store, &fakeDispatcher{}, &fakeLeaser{}).Sweep(context.Background()); err == nil {
		t.Error("a failed scan was reported as a clean pass")
	}
}

// A cancelled context stops the pass rather than working through a backlog
// while the process is shutting down.
func TestSweepStopsWhenCancelled(t *testing.T) {
	store := newStore(stalledJob("queued", 0, 3), stalledJob("queued", 0, 3))
	dispatcher := &fakeDispatcher{}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()

	if err := newReconciler(store, dispatcher, &fakeLeaser{}).Sweep(ctx); err != nil {
		t.Fatalf("sweep: %v", err)
	}
	if len(dispatcher.attempts) != 0 {
		t.Error("a cancelled sweep kept working")
	}
}

func TestRunStopsOnContextCancellation(t *testing.T) {
	store := newStore()
	reconciler := New(store, &fakeDispatcher{}, &fakeLeaser{}, Settings{
		Interval: 10 * time.Millisecond, Batch: 5,
	}, slog.New(slog.NewTextHandler(io.Discard, nil)))

	ctx, cancel := context.WithTimeout(context.Background(), 50*time.Millisecond)
	defer cancel()

	done := make(chan struct{})
	go func() { reconciler.Run(ctx); close(done) }()

	select {
	case <-done:
	case <-time.After(2 * time.Second):
		t.Fatal("Run did not stop when its context was cancelled")
	}
}

// --- stranded validations -------------------------------------------------

type fakeUploads struct {
	stranded []uploads.Unvalidated
	touched  []string
	claimed  bool
	findErr  error
	touchErr error
	before   time.Time
}

func (f *fakeUploads) FindUnvalidated(_ context.Context, before time.Time, _ int) ([]uploads.Unvalidated, error) {
	f.before = before
	return f.stranded, f.findErr
}

func (f *fakeUploads) TouchValidation(_ context.Context, uploadID string, _ time.Time) (bool, error) {
	if f.touchErr != nil {
		return false, f.touchErr
	}
	f.touched = append(f.touched, uploadID)
	return f.claimed, nil
}

type fakeValidator struct {
	tasks []dispatch.ValidationTask
	err   error
}

func (f *fakeValidator) DispatchValidation(_ context.Context, task dispatch.ValidationTask) (string, error) {
	f.tasks = append(f.tasks, task)
	return "validation-task", f.err
}

func strandedUpload() uploads.Unvalidated {
	return uploads.Unvalidated{
		UploadID: "4033aa11-9a72-4e5b-864a-9b3f5c0e9762", OwnerID: "owner",
		ObjectKey: "uploads/owner/upload/original.mp4", Kind: "video",
		ExpectedSize: 41943040, Seen: time.Unix(1_700_000_000, 0).UTC(),
	}
}

// A verdict that never arrives strands an upload permanently: the bytes are in
// the bucket, the row says unverified, and nothing else will ever move it.
func TestSweepRequestsValidationAgain(t *testing.T) {
	uploadStore := &fakeUploads{stranded: []uploads.Unvalidated{strandedUpload()}, claimed: true}
	validator := &fakeValidator{}
	reconciler := newReconciler(newStore(), &fakeDispatcher{}, &fakeLeaser{}).
		WithUploads(uploadStore, validator)
	reconciler.settings.ValidationTimeout = 5 * time.Minute

	if err := reconciler.Sweep(context.Background()); err != nil {
		t.Fatalf("sweep: %v", err)
	}

	if len(validator.tasks) != 1 {
		t.Fatalf("dispatched %v", validator.tasks)
	}
	task := validator.tasks[0]
	// The worker needs to find the object and know what it claims to be.
	if task.ObjectKey != "uploads/owner/upload/original.mp4" || task.Kind != "video" {
		t.Errorf("task: %+v", task)
	}
	if task.ExpectedSize != 41943040 {
		t.Errorf("expected size: %d", task.ExpectedSize)
	}
}

// A verdict that landed between the scan and the claim wins; the sweep must
// not ask again for an upload that has already moved on.
func TestSweepSkipsAnUploadItCannotClaim(t *testing.T) {
	uploadStore := &fakeUploads{stranded: []uploads.Unvalidated{strandedUpload()}, claimed: false}
	validator := &fakeValidator{}
	reconciler := newReconciler(newStore(), &fakeDispatcher{}, &fakeLeaser{}).
		WithUploads(uploadStore, validator)

	if err := reconciler.Sweep(context.Background()); err != nil {
		t.Fatalf("sweep: %v", err)
	}
	if len(validator.tasks) != 0 {
		t.Error("an upload that had already moved on was re-validated")
	}
}

// The claim is also what stops the next pass picking the same upload up while
// the first request is still in flight.
func TestSweepClaimsBeforeDispatching(t *testing.T) {
	uploadStore := &fakeUploads{stranded: []uploads.Unvalidated{strandedUpload()}, claimed: true}
	reconciler := newReconciler(newStore(), &fakeDispatcher{}, &fakeLeaser{}).
		WithUploads(uploadStore, &fakeValidator{})

	if err := reconciler.Sweep(context.Background()); err != nil {
		t.Fatalf("sweep: %v", err)
	}
	if len(uploadStore.touched) != 1 {
		t.Errorf("the upload was not claimed: %v", uploadStore.touched)
	}
}

// Without somewhere to send the request there is nothing to ask again, and the
// jobs half of the sweep must still run.
func TestSweepSkipsValidationsWithoutAValidator(t *testing.T) {
	store := newStore(stalledJob("queued", 0, 3))
	dispatcher := &fakeDispatcher{taskID: "t"}
	reconciler := newReconciler(store, dispatcher, &fakeLeaser{})

	if err := reconciler.Sweep(context.Background()); err != nil {
		t.Fatalf("sweep: %v", err)
	}
	if len(store.retried) != 1 {
		t.Error("the jobs sweep did not run")
	}
}

// --- media tasks ----------------------------------------------------------

type fakeMediaStore struct {
	stalled     []mediatasks.Record
	before      time.Time
	limit       int
	redispatch  []string
	gaveUp      []string
	reasons     []string
	claimSeen   []time.Time
	findErr     error
	claimResult bool
}

func newMediaStore(stalled ...mediatasks.Record) *fakeMediaStore {
	return &fakeMediaStore{stalled: stalled, claimResult: true}
}

func (f *fakeMediaStore) FindStalled(_ context.Context, before time.Time, limit int) ([]mediatasks.Record, error) {
	f.before, f.limit = before, limit
	return f.stalled, f.findErr
}

func (f *fakeMediaStore) Redispatched(_ context.Context, taskID, _ string, seen time.Time) (bool, error) {
	f.redispatch = append(f.redispatch, taskID)
	f.claimSeen = append(f.claimSeen, seen)
	return f.claimResult, nil
}

func (f *fakeMediaStore) GiveUp(_ context.Context, taskID string, _ time.Time, reason string) (bool, error) {
	f.gaveUp = append(f.gaveUp, taskID)
	f.reasons = append(f.reasons, reason)
	return true, nil
}

type fakeMediaSender struct {
	pools []string
	kinds []string
	err   error
}

func (f *fakeMediaSender) DispatchMedia(_ context.Context, pool string, task dispatch.MediaTask) (string, error) {
	f.pools = append(f.pools, pool)
	f.kinds = append(f.kinds, task.Kind)
	return "beam-media-2", f.err
}

func stalledTask(attempts int) mediatasks.Record {
	return mediatasks.Record{
		ID: "8f14e45f-ceea-467a-9c22-1f4d9a3b7c11", OwnerID: "owner",
		Kind: mediatasks.KindCompress, State: mediatasks.StateQueued, Pool: "cpu",
		UploadID: "upload", Attempts: attempts,
		Params:    map[string]any{"input_key": "uploads/o/u/original.mp4"},
		UpdatedAt: time.Unix(1_700_000_000, 0).UTC(),
	}
}

// A media task whose verdict never came back leaves a user watching a spinner
// with nothing behind it, so it gets the same backstop the jobs get.
func TestSweepRedispatchesAStalledMediaTask(t *testing.T) {
	media := newMediaStore(stalledTask(1))
	sender := &fakeMediaSender{}
	reconciler := newReconciler(newStore(), &fakeDispatcher{}, &fakeLeaser{}).
		WithMediaTasks(media, sender)

	if err := reconciler.Sweep(context.Background()); err != nil {
		t.Fatalf("sweep: %v", err)
	}

	if len(media.redispatch) != 1 {
		t.Fatalf("re-dispatched %v", media.redispatch)
	}
	if sender.pools[0] != "cpu" || sender.kinds[0] != mediatasks.KindCompress {
		t.Errorf("dispatched to %q as %q", sender.pools[0], sender.kinds[0])
	}
	// The claim is conditional on the row not having moved, so a verdict that
	// landed while this pass was deciding wins.
	if !media.claimSeen[0].Equal(time.Unix(1_700_000_000, 0).UTC()) {
		t.Errorf("claimed against %v", media.claimSeen[0])
	}
}

// Unlike validation, this one counts: a ten-minute re-encode of a file ffmpeg
// cannot read would otherwise bill the account forever.
func TestSweepGivesUpOnAMediaTaskThatKeepsFailing(t *testing.T) {
	media := newMediaStore(stalledTask(mediaTaskAttempts))
	sender := &fakeMediaSender{}
	reconciler := newReconciler(newStore(), &fakeDispatcher{}, &fakeLeaser{}).
		WithMediaTasks(media, sender)

	if err := reconciler.Sweep(context.Background()); err != nil {
		t.Fatalf("sweep: %v", err)
	}

	if len(media.gaveUp) != 1 {
		t.Fatalf("gave up on %v", media.gaveUp)
	}
	if len(sender.pools) != 0 {
		t.Error("an abandoned task was dispatched anyway")
	}
	if !strings.Contains(media.reasons[0], "abandoned") {
		t.Errorf("reason: %q", media.reasons[0])
	}
}

// A dispatch that failed must not be recorded as a re-dispatch: the row would
// then look freshly attempted and the next pass would skip it.
func TestAFailedMediaRedispatchIsNotRecorded(t *testing.T) {
	media := newMediaStore(stalledTask(0))
	sender := &fakeMediaSender{err: dispatch.ErrUnavailable}
	reconciler := newReconciler(newStore(), &fakeDispatcher{}, &fakeLeaser{}).
		WithMediaTasks(media, sender)

	if err := reconciler.Sweep(context.Background()); err != nil {
		t.Fatalf("sweep: %v", err)
	}

	if len(media.redispatch) != 0 || len(media.gaveUp) != 0 {
		t.Errorf("recorded %v / %v after a refused dispatch", media.redispatch, media.gaveUp)
	}
}

// Without a media dispatcher the sweep has nothing to do and must not fail the
// pass the jobs depend on.
func TestSweepWithoutMediaWiringStillSweepsJobs(t *testing.T) {
	store := newStore(stalledJob("queued", 0, 3))
	dispatcher := &fakeDispatcher{taskID: "beam-task-2"}

	if err := newReconciler(store, dispatcher, &fakeLeaser{}).Sweep(context.Background()); err != nil {
		t.Fatalf("sweep: %v", err)
	}
	if len(store.retried) != 1 {
		t.Errorf("retried %v", store.retried)
	}
}
