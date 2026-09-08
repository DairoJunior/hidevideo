// Package reconciler is the backstop for work that stops moving.
//
// Runpod owns worker liveness: a container that dies is its problem, and its
// retries are its own. What it cannot cover is the gap between the two
// systems — a dispatch that never landed, a task that was accepted and never
// started, a worker that ran and whose completion callback was lost. Those
// leave a row in the ledger saying "in progress" forever, holding the
// account's quota and telling the user something is happening when nothing is.
//
// This sweeps for them on a ticker, gives them another attempt, and fails them
// when the attempts run out. It replaces the Postgres lease reaper, which
// worked from a lease that Runpod workers do not hold.
package reconciler

import (
	"context"
	"errors"
	"log/slog"
	"strconv"
	"time"

	"github.com/DairoJunior/hidevideo/go/internal/dispatch"
	"github.com/DairoJunior/hidevideo/go/internal/jobs"
	"github.com/DairoJunior/hidevideo/go/internal/mediatasks"
	"github.com/DairoJunior/hidevideo/go/internal/uploads"
)

// Store is the job-state surface the sweep needs.
type Store interface {
	FindStalled(ctx context.Context, pendingBefore, queuedBefore, processingBefore time.Time, limit int) ([]jobs.Stalled, error)
	BeginRetry(ctx context.Context, job jobs.Stalled) (int, error)
	MarkRedispatched(ctx context.Context, jobID, taskID string) error
	FailStalled(ctx context.Context, job jobs.Stalled, reason string) error
}

// Uploads is the validation side of the sweep. A verdict that never arrives
// strands an upload as surely as a lost job callback: the bytes are in the
// bucket, the row says unverified, and nothing will ever move it.
type Uploads interface {
	FindUnvalidated(ctx context.Context, before time.Time, limit int) ([]uploads.Unvalidated, error)
	TouchValidation(ctx context.Context, uploadID string, seen time.Time) (bool, error)
}

// Validator asks for a verdict again.
type Validator interface {
	DispatchValidation(ctx context.Context, task dispatch.ValidationTask) (string, error)
}

// MediaTasks is the third sweep. A compress, rescale or reference-face task
// whose verdict never arrived leaves a user watching a spinner with nothing
// behind it, which is the same hole as a lost job callback with a smaller
// blast radius.
type MediaTasks interface {
	FindStalled(ctx context.Context, before time.Time, limit int) ([]mediatasks.Record, error)
	Redispatched(ctx context.Context, taskID, externalID string, seen time.Time) (bool, error)
	GiveUp(ctx context.Context, taskID string, seen time.Time, reason string) (bool, error)
}

// MediaDispatcher asks for a media task again.
type MediaDispatcher interface {
	DispatchMedia(ctx context.Context, pool string, task dispatch.MediaTask) (string, error)
}

// Leaser hands out the exclusive right to sweep. Only one instance may run a
// pass at a time, or two of them would re-dispatch the same job twice.
type Leaser interface {
	// TryLock returns a release function, or false when another instance holds
	// the lease. It must not block: a missed pass costs nothing, the next tick
	// comes soon.
	TryLock(ctx context.Context) (release func(), ok bool, err error)
}

// Settings are the timeouts. They are deliberately generous: the cost of
// sweeping too eagerly is a job restarted while it was working, which wastes
// the GPU time it had already spent.
type Settings struct {
	// Interval between passes.
	Interval time.Duration
	// PendingTimeout: admitted but never handed to the platform.
	PendingTimeout time.Duration
	// QueuedTimeout: accepted by the platform but no container ever reported.
	// Cold start is seconds, so this only has to outlast a queue backlog.
	QueuedTimeout time.Duration
	// ProcessingTimeout: a worker went quiet mid-job. This has to exceed the
	// longest gap between progress callbacks a real job produces, or a slow
	// step looks like a death.
	ProcessingTimeout time.Duration
	// ValidationTimeout: assembled, but no verdict came back.
	ValidationTimeout time.Duration
	// Batch bounds one pass, so a large backlog is worked through over several
	// ticks rather than in one long transaction.
	Batch int
}

// Reconciler runs the sweep.
type Reconciler struct {
	store      Store
	dispatcher dispatch.Dispatcher
	uploads    Uploads
	validator  Validator
	media      MediaTasks
	mediaSend  MediaDispatcher
	leaser     Leaser
	settings   Settings
	log        *slog.Logger
	now        func() time.Time
}

func New(store Store, dispatcher dispatch.Dispatcher, leaser Leaser, settings Settings, log *slog.Logger) *Reconciler {
	if settings.Batch <= 0 {
		settings.Batch = 25
	}
	return &Reconciler{
		store: store, dispatcher: dispatcher, leaser: leaser,
		settings: settings, log: log,
		now: func() time.Time { return time.Now().UTC() },
	}
}

// WithUploads adds the validation sweep. Optional, because it needs somewhere
// to send the request: an install with no validation dispatcher has nothing to
// ask again.
func (r *Reconciler) WithUploads(store Uploads, validator Validator) *Reconciler {
	r.uploads, r.validator = store, validator
	return r
}

// WithMediaTasks adds the media-task sweep. Optional for the same reason the
// validation sweep is: without somewhere to send the task again there is
// nothing this could do but count.
func (r *Reconciler) WithMediaTasks(store MediaTasks, sender MediaDispatcher) *Reconciler {
	r.media, r.mediaSend = store, sender
	return r
}

// Run sweeps until the context is cancelled.
func (r *Reconciler) Run(ctx context.Context) {
	ticker := time.NewTicker(r.settings.Interval)
	defer ticker.Stop()

	r.log.Info("reconciler started",
		slog.Duration("interval", r.settings.Interval),
		slog.Duration("queued_timeout", r.settings.QueuedTimeout),
		slog.Duration("processing_timeout", r.settings.ProcessingTimeout))

	for {
		select {
		case <-ctx.Done():
			r.log.Info("reconciler stopped")
			return
		case <-ticker.C:
			if err := r.Sweep(ctx); err != nil && ctx.Err() == nil {
				// A failed pass is not fatal; the next tick tries again.
				r.log.Error("reconciler pass failed", slog.String("error", err.Error()))
			}
		}
	}
}

// Outcome counts what a pass did, for logging and for tests.
type Outcome struct {
	Scanned     int
	Retried     int
	Failed      int
	Skipped     int
	LockUnavail bool
}

// Sweep runs one pass.
func (r *Reconciler) Sweep(ctx context.Context) error {
	release, ok, err := r.leaser.TryLock(ctx)
	if err != nil {
		return err
	}
	if !ok {
		// Another instance is sweeping. Nothing to do, and nothing wrong.
		return nil
	}
	defer release()

	now := r.now()
	// Uploads first: a job cannot be admitted for one that is still
	// unverified, so clearing them is what unblocks the queue behind them.
	if err := r.sweepValidations(ctx, now); err != nil {
		return err
	}

	if err := r.sweepMediaTasks(ctx, now); err != nil {
		return err
	}

	stalled, err := r.store.FindStalled(ctx,
		now.Add(-r.settings.PendingTimeout),
		now.Add(-r.settings.QueuedTimeout),
		now.Add(-r.settings.ProcessingTimeout),
		r.settings.Batch)
	if err != nil {
		return err
	}
	if len(stalled) == 0 {
		return nil
	}

	outcome := Outcome{Scanned: len(stalled)}
	for _, job := range stalled {
		if ctx.Err() != nil {
			break
		}
		r.reconcile(ctx, job, &outcome)
	}

	r.log.Info("reconciler pass",
		slog.Int("scanned", outcome.Scanned),
		slog.Int("retried", outcome.Retried),
		slog.Int("failed", outcome.Failed),
		slog.Int("skipped", outcome.Skipped))
	return nil
}

// sweepValidations asks again for verdicts that never came back.
//
// There is no attempt counter here, and deliberately so: validation is
// deterministic and cheap, its worker deletes the object when it genuinely
// fails, and a file that keeps timing out is an operational problem rather
// than a user error. Retention expires the row eventually either way.
func (r *Reconciler) sweepValidations(ctx context.Context, now time.Time) error {
	if r.uploads == nil || r.validator == nil {
		return nil
	}

	stranded, err := r.uploads.FindUnvalidated(ctx,
		now.Add(-r.settings.ValidationTimeout), r.settings.Batch)
	if err != nil {
		return err
	}

	for _, upload := range stranded {
		if ctx.Err() != nil {
			return nil
		}
		logger := r.log.With(slog.String("upload_id", upload.UploadID))

		// Claim it by bumping updated_at, conditional on nothing having moved
		// it. A verdict that landed a moment ago wins, and the bump is also
		// what stops the very next pass picking the same upload up again.
		claimed, err := r.uploads.TouchValidation(ctx, upload.UploadID, upload.Seen)
		if err != nil {
			logger.Error("could not claim a stranded upload", slog.String("error", err.Error()))
			continue
		}
		if !claimed {
			continue
		}

		if _, err := r.validator.DispatchValidation(ctx, dispatch.ValidationTask{
			UploadID:     upload.UploadID,
			ObjectKey:    upload.ObjectKey,
			Kind:         upload.Kind,
			ExpectedSize: upload.ExpectedSize,
		}); err != nil {
			logger.Warn("could not re-request validation; it will be tried again",
				slog.String("error", err.Error()))
			continue
		}
		logger.Info("validation re-requested for a stranded upload")
	}
	return nil
}

// mediaTaskAttempts is how often a media task is re-dispatched before it is
// called failed.
//
// Lower than a job's, because these are cheap to ask for again and because the
// user is waiting on one right now: a compression that has been re-dispatched
// three times is not going to work on the fourth, and saying so is better than
// leaving the spinner up.
const mediaTaskAttempts = 3

// sweepMediaTasks re-dispatches media tasks whose verdict never came back.
//
// Unlike validation this one counts attempts. A validation that keeps timing
// out costs a probe; a media task can be a ten-minute re-encode, and an
// unbounded retry loop on a file ffmpeg cannot read would bill the account for
// it forever.
func (r *Reconciler) sweepMediaTasks(ctx context.Context, now time.Time) error {
	if r.media == nil || r.mediaSend == nil {
		return nil
	}

	stalled, err := r.media.FindStalled(ctx, now.Add(-r.settings.QueuedTimeout), r.settings.Batch)
	if err != nil {
		return err
	}

	for _, task := range stalled {
		if ctx.Err() != nil {
			return nil
		}
		logger := r.log.With(slog.String("task_id", task.ID), slog.String("kind", task.Kind))

		if task.Attempts >= mediaTaskAttempts {
			// Conditional on updated_at, so a verdict that landed while this
			// pass was deciding wins over the give-up.
			given, err := r.media.GiveUp(ctx, task.ID, task.UpdatedAt,
				"media_task_abandoned_after_"+strconv.Itoa(task.Attempts)+"_attempts")
			if err != nil {
				logger.Error("could not fail an abandoned media task",
					slog.String("error", err.Error()))
			} else if given {
				logger.Warn("media task abandoned", slog.Int("attempts", task.Attempts))
			}
			continue
		}

		externalID, err := r.mediaSend.DispatchMedia(ctx, task.Pool, dispatch.MediaTask{
			TaskID: task.ID,
			Kind:   task.Kind,
			Params: task.Params,
		})
		if err != nil {
			logger.Warn("could not re-dispatch a media task; it will be tried again",
				slog.String("error", err.Error()))
			continue
		}
		// Claimed by the same write that records the dispatch, conditional on
		// nothing having moved the row — which is also what stops the next
		// pass picking it up immediately.
		claimed, err := r.media.Redispatched(ctx, task.ID, externalID, task.UpdatedAt)
		if err != nil {
			logger.Error("could not record a media re-dispatch", slog.String("error", err.Error()))
			continue
		}
		if claimed {
			logger.Info("media task re-dispatched", slog.Int("attempts", task.Attempts+1))
		}
	}
	return nil
}

func (r *Reconciler) reconcile(ctx context.Context, job jobs.Stalled, outcome *Outcome) {
	logger := r.log.With(
		slog.String("job_id", job.JobID),
		slog.String("state", job.State),
		slog.Int("attempt", job.Attempt))

	if !job.Retriable() {
		// Out of attempts. This is the dead-letter end of the line: the job is
		// failed with a reason a person can act on rather than retried forever.
		if err := r.store.FailStalled(ctx, job, exhaustedReason(job)); err != nil {
			logger.Error("could not fail an exhausted job", slog.String("error", err.Error()))
			return
		}
		logger.Warn("job failed after exhausting its attempts")
		outcome.Failed++
		return
	}

	attempt, err := r.store.BeginRetry(ctx, job)
	if errors.Is(err, jobs.ErrJobMoved) {
		// A worker reported in between the scan and now. It is alive after
		// all, so leave it be.
		outcome.Skipped++
		return
	}
	if err != nil {
		logger.Error("could not claim a stalled job", slog.String("error", err.Error()))
		return
	}

	taskID, err := r.dispatcher.Dispatch(ctx, job.Pool, dispatch.Job{
		JobID:    job.JobID,
		OwnerID:  job.OwnerID,
		VideoID:  job.UploadID,
		InputKey: job.ObjectKey,
		Config:   job.Config,
		Attempt:  attempt,
	})
	if err != nil {
		// The claim already moved it to queued with the attempt spent. Leaving
		// it there is right: the next pass will find it stalled again and
		// either retry or, once the attempts are gone, fail it. That is how a
		// platform outage resolves itself without a person.
		logger.Warn("re-dispatch failed; it will be retried on a later pass",
			slog.String("error", err.Error()))
		outcome.Retried++
		return
	}

	if err := r.store.MarkRedispatched(ctx, job.JobID, taskID); err != nil {
		// The task is queued and will run; only the bookkeeping failed.
		logger.Error("could not record a re-dispatch", slog.String("error", err.Error()))
	}
	logger.Info("job re-dispatched", slog.Int("attempt", attempt))
	outcome.Retried++
}

// exhaustedReason says which way the job died, because the two mean different
// things to whoever reads it: one is a platform that never took the work, the
// other is work that started and stopped.
func exhaustedReason(job jobs.Stalled) string {
	switch job.State {
	case "pending":
		return "dispatch_failed:never_reached_the_worker_platform"
	case "queued":
		return "dispatch_timeout:no_worker_started_the_job"
	default:
		return "worker_timeout:no_progress_reported"
	}
}
