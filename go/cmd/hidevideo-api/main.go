// Command hidevideo-api is the Go control plane.
//
// It serves the route groups already cut over from the FastAPI app; the edge
// continues routing everything else to Python for as long as both run. See
// docs/plans/rebuild-spa-go-beam.md.
package main

import (
	"context"
	"errors"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"slices"
	"strings"
	"syscall"
	"time"

	"github.com/DairoJunior/hidevideo/go/internal/admin"
	"github.com/DairoJunior/hidevideo/go/internal/authcrypto"
	"github.com/DairoJunior/hidevideo/go/internal/authstore"
	"github.com/DairoJunior/hidevideo/go/internal/billing"
	"github.com/DairoJunior/hidevideo/go/internal/config"
	"github.com/DairoJunior/hidevideo/go/internal/db"
	"github.com/DairoJunior/hidevideo/go/internal/desktopauth"
	"github.com/DairoJunior/hidevideo/go/internal/dispatch"
	"github.com/DairoJunior/hidevideo/go/internal/httpapi"
	"github.com/DairoJunior/hidevideo/go/internal/ids"
	"github.com/DairoJunior/hidevideo/go/internal/jobs"
	"github.com/DairoJunior/hidevideo/go/internal/mediatasks"
	"github.com/DairoJunior/hidevideo/go/internal/multipart"
	"github.com/DairoJunior/hidevideo/go/internal/objectstore"
	"github.com/DairoJunior/hidevideo/go/internal/progress"
	"github.com/DairoJunior/hidevideo/go/internal/reconciler"
	"github.com/DairoJunior/hidevideo/go/internal/uploads"
	"github.com/DairoJunior/hidevideo/go/internal/users"
)

func main() {
	log := slog.New(slog.NewJSONHandler(os.Stdout, &slog.HandlerOptions{Level: slog.LevelInfo}))

	if err := run(log); err != nil {
		// Configuration and startup failures are fatal by design: this process
		// must not come up half-configured and start taking traffic.
		log.Error("startup failed", slog.String("error", err.Error()))
		os.Exit(1)
	}
}

func run(log *slog.Logger) error {
	cfg, err := config.Load()
	if err != nil {
		return err
	}
	log.Info("configuration loaded",
		slog.String("environment", orDefault(cfg.Environment, "unset")),
		slog.String("addr", cfg.Addr),
		slog.String("expected_revision", config.ExpectedRevision))

	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()

	// A malformed DSN is fatal; an unreachable database is not. The pool
	// connects lazily so the process can come up, report 503 on /health/ready
	// and start serving as soon as the database returns — matching the Python
	// app, which boots and serves a maintenance response rather than exiting.
	pool, err := db.Open(cfg.DatabaseURL, config.ExpectedRevision)
	if err != nil {
		return err
	}
	defer pool.Close()

	// Report the schema state once at boot. Neither an unreachable database nor
	// a revision mismatch is fatal — the maintenance gate withholds traffic and
	// /health/ready reports 503 — but it should be loud in the logs.
	probeCtx, cancelProbe := context.WithTimeout(ctx, 5*time.Second)
	if readiness := pool.Check(probeCtx); !readiness.Ready {
		log.Warn("starting without a ready database; serving maintenance until it recovers",
			slog.String("reason", readiness.Reason),
			slog.String("revision", readiness.Revision))
	}
	cancelProbe()

	if cfg.InternalToken == "" {
		log.Warn("HIDEVIDEO_INTERNAL_API_TOKEN is unset; worker callbacks will be refused")
	}

	// A malformed TOTP key is fatal — it can only be a typo, and discovering it
	// on the first 2FA login instead would lock that user out. An *absent* key
	// is not: a deployment with nobody enrolled has no secrets to open, and the
	// user store fails closed the moment it meets a row that carries one.
	var totpCipher *authcrypto.Fernet
	if cfg.TOTPEncryptionKey != "" {
		totpCipher, err = authcrypto.NewFernet(cfg.TOTPEncryptionKey)
		if err != nil {
			return err
		}
	} else {
		log.Warn("TOTP_ENCRYPTION_KEY is unset; accounts with 2FA enrolled cannot sign in")
	}

	// The worker platform. Optional: without it an admitted job stays pending
	// for the Postgres lease worker to claim, which is how the route behaved
	// before the task queue existed and is what makes local development work
	// with no Beam account at all.
	var dispatcher dispatch.Dispatcher
	if cfg.Worker.Configured() {
		worker, err := dispatch.NewRunpod(dispatch.Config{
			Token:    cfg.Worker.Token,
			PoolURLs: cfg.Worker.PoolURLs,
		})
		if err != nil {
			return err
		}
		dispatcher = worker
		log.Info("dispatching to the task queue",
			slog.String("pools", strings.Join(worker.Pools(), ",")))
	} else {
		log.Info("no worker platform configured; jobs stay pending for a lease worker")
	}

	// One broker per process: the worker callbacks publish into it and the
	// progress streams subscribe.
	broker := progress.New()

	jobStore := jobs.NewStore(pool.Pool())
	uploadStore := uploads.NewStore(pool.Pool(), uploads.Limits{
		MaxIncompletePerUser: cfg.Uploads.MaxIncompletePerUser,
		MaxTotalStorageBytes: cfg.Uploads.MaxTotalStorageBytes,
		Retention:            cfg.Uploads.Retention,
	}, cfg.ObjectStorageBackend)

	// The reconciler only runs where it can act: without a dispatcher there is
	// nothing to re-dispatch to, and a stalled job is the Postgres lease
	// worker's problem — it holds the lease this would be second-guessing.
	if dispatcher != nil {
		sweeper := reconciler.New(jobStore, dispatcher, jobs.NewLeases(pool.Pool()),
			reconciler.Settings{
				Interval:          cfg.Reconciler.Interval,
				PendingTimeout:    cfg.Reconciler.PendingTimeout,
				QueuedTimeout:     cfg.Reconciler.QueuedTimeout,
				ProcessingTimeout: cfg.Reconciler.ProcessingTimeout,
				ValidationTimeout: cfg.Reconciler.ValidationTimeout,
				Batch:             cfg.Reconciler.Batch,
			}, log)
		if worker, ok := dispatcher.(*dispatch.Runpod); ok {
			sweeper = sweeper.WithUploads(uploadStore, worker).
				WithMediaTasks(mediatasks.NewStore(pool.Pool()), worker)
		}
		go sweeper.Run(ctx)
	}

	// Direct browser-to-bucket upload. Built only when the flag is on and the
	// bucket is fully configured; otherwise the routes are not served and the
	// client falls back to the legacy upload, which is what the flag is for.
	// One bucket client, two uses. The export routes only ever hand out signed
	// URLs, so they work wherever the bucket is configured — independently of
	// whether *uploads* go direct, which is its own flag.
	var (
		bucket    *objectstore.Client
		presigner httpapi.Presigner
	)
	if cfg.Bucket.Configured() {
		bucket, err = objectstore.New(objectstore.Config{
			Endpoint:        cfg.Bucket.Endpoint,
			Bucket:          cfg.Bucket.Bucket,
			AccessKeyID:     cfg.Bucket.AccessKeyID,
			SecretAccessKey: cfg.Bucket.SecretAccessKey,
			Region:          cfg.Bucket.Region,
			PublicEndpoint:  cfg.Bucket.PublicEndpoint,
		})
		if err != nil {
			return err
		}
		presigner = bucket
	} else {
		log.Info("no bucket configured; downloads stay with the Python app")
	}

	// Direct browser-to-bucket upload. Built only when the flag is on and the
	// bucket is fully configured; otherwise the routes are not served and the
	// client falls back to the legacy upload, which is what the flag is for.
	var multipartService httpapi.MultipartService
	switch {
	case !cfg.DirectR2Upload:
		log.Info("direct bucket upload is disabled; /api/multipart/* stays with the Python app")
	case bucket == nil:
		// Loud, because the flag says an operator meant to enable it.
		log.Error("HIDEVIDEO_DIRECT_R2_UPLOAD is set but the R2_* configuration is incomplete; " +
			"direct upload will not be served")
	default:
		// Validation runs on a worker, so it needs a dispatcher. Without one
		// completion stops at uploaded_unverified and the reconciler's sweep
		// is what eventually moves it.
		var validator multipart.Validator
		if worker, ok := dispatcher.(*dispatch.Runpod); ok {
			validator = multipart.NewWorkerValidator(worker)
		}
		// The combination that takes the product down without any single
		// component reporting a fault: validation is required and nothing can
		// perform it, so every upload succeeds and none can ever be processed.
		//
		// The test is the pool, not the validator. A dispatcher configured with
		// pool URLs is a *dispatch.Runpod whether or not those URLs resolve, so
		// the validator is non-nil and dispatch fails later, per request, at the
		// far end. Checking `validator == nil` here would miss exactly the case
		// this exists for.
		if cfg.RequireUploadValidation && !slices.Contains(poolNames(dispatcher), dispatch.ValidationTarget) {
			log.Error("HIDEVIDEO_REQUIRE_UPLOAD_VALIDATION is on but no '" + dispatch.ValidationTarget +
				"' pool is configured; uploads will succeed and POST /api/process will refuse " +
				"every one of them. Set HIDEVIDEO_WORKER_URL_VALIDATE, or set the flag to 0.")
		}
		multipartService = multipart.New(
			uploadStore,
			bucket,
			validator,
			multipart.Settings{
				PartSize:          cfg.Uploads.PartSizeBytes,
				URLTTL:            cfg.Uploads.URLTTL,
				MaxVideoBytes:     cfg.Uploads.MaxVideoBytes,
				MaxImageBytes:     cfg.Uploads.MaxImageBytes,
				SupportedVideoExt: multipart.DefaultVideoExtensions(),
				SupportedImageExt: multipart.DefaultImageExtensions(),
			},
		)
		log.Info("direct bucket upload enabled",
			slog.String("bucket", cfg.Bucket.Bucket),
			slog.Int64("part_size", cfg.Uploads.PartSizeBytes))
	}

	// Desktop pairing, behind the same feature flag Python uses. Off means the
	// routes are not registered, so a client is refused by the router rather
	// than by a handler that has nothing to work with.
	var desktopRepo desktopauth.Repository
	if cfg.DesktopPairing {
		desktopRepo = desktopauth.NewPostgres(pool.Pool())
		log.Info("desktop pairing enabled")
	} else {
		log.Info("desktop pairing is disabled; /api/desktop/* stays with the Python app")
	}

	// The short compute that is not a pipeline run. The store is built either
	// way, exactly as the job store is: a task is a row before it is a
	// dispatch, and a worker that claims from the table rather than being
	// pushed to — scripts/local_worker.py — needs that row to exist. Only the
	// push half depends on the configured worker platform.
	var mediaDispatch dispatch.MediaDispatcher
	mediaStore := mediatasks.NewStore(pool.Pool())
	if worker, ok := dispatcher.(*dispatch.Runpod); ok {
		mediaDispatch = worker
		log.Info("media tasks enabled")
	} else {
		log.Info("no worker platform configured; compress, rescale and " +
			"reference-face are admitted and stay pending for a lease worker")
	}

	// Billing, which the plan puts last and behind a second gate. The route is
	// only mounted when the HUBLA_* environment is complete, and what it then
	// does is HIDEVIDEO_BILLING_SHADOW's decision — shadow unless explicitly
	// turned off, so no deployment starts writing subscriptions by accident.
	var billingStore httpapi.BillingWebhook
	switch {
	case !cfg.Hubla.Present():
		log.Info("no Hubla configuration; the billing webhook stays with the Python app")
	case !cfg.Hubla.Configured():
		// Loud, because the variables say an operator meant to enable it: a
		// short token or an incomplete product mapping would send some plans'
		// payments into unknown_product and leave the rest unauthenticated.
		log.Error("HUBLA_* is incompletely configured (a token of at least 32 " +
			"characters and three distinct product ids are required); the billing " +
			"webhook will not be served")
	default:
		billingStore = billing.NewStore(pool.Pool())
		if cfg.Hubla.Shadow {
			log.Info("billing webhook mounted in shadow mode: it records what it " +
				"would have done and writes no subscription, period or ledger row")
		} else {
			// A Warn on the happy path, on purpose. This line is the record of
			// the moment a human decided the port had been diffed enough.
			log.Warn("billing webhook is APPLYING: HIDEVIDEO_BILLING_SHADOW is off " +
				"and this process now writes subscriptions")
		}
	}

	adminStore := admin.New(pool.Pool())

	server := &http.Server{
		Addr: cfg.Addr,
		Handler: httpapi.New(cfg, httpapi.Deps{
			Readiness:      pool,
			Jobs:           jobStore,
			JobReader:      jobStore,
			Progress:       broker,
			Multipart:      multipartService,
			Validator:      uploadStore,
			Presigner:      presigner,
			Enqueue:        jobStore,
			Uploads:        uploadStore,
			MediaTasks:     mediaStore,
			MediaDispatch:  mediaDispatch,
			UploadReplacer: uploadStore,
			// nil when no bucket is configured, which the deleter tolerates:
			// a superseded object is then left rather than the adoption
			// failing.
			Objects:      objectDeleter(bucket),
			Dispatcher:   dispatcher,
			JobsDispatch: jobStore,
			Admin:        adminStore,
			// The same store, reached through a different, narrower interface:
			// one is the operator panel reading, the other is a Beam container
			// writing its model readiness under the shared secret.
			WorkerModels: adminStore,
			Billing:      billingStore,
			DesktopRepo:  desktopRepo,
			Users:        users.NewStore(pool.Pool(), totpCipher),
			Logins:       authstore.NewAttempts(pool.Pool()),
			Sessions:     authstore.NewSessions(pool.Pool(), ids.New),
			Log:          log,
		}).Handler(),
		ReadHeaderTimeout: 10 * time.Second,
		// No WriteTimeout: the progress endpoint will stream server-sent
		// events, and a write deadline would sever long-lived streams.
		IdleTimeout: 120 * time.Second,
	}

	errs := make(chan error, 1)
	go func() {
		log.Info("listening", slog.String("addr", cfg.Addr))
		if err := server.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
			errs <- err
		}
	}()

	select {
	case err := <-errs:
		return err
	case <-ctx.Done():
		log.Info("shutting down")
	}

	// Give in-flight requests a chance to finish rather than cutting them off.
	shutdownCtx, cancelShutdown := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancelShutdown()
	return server.Shutdown(shutdownCtx)
}

// objectDeleter avoids handing the server a non-nil interface wrapping a nil
// pointer, which would pass every `!= nil` check and then panic on use.
func objectDeleter(bucket *objectstore.Client) httpapi.ObjectDeleter {
	if bucket == nil {
		return nil
	}
	return bucket
}

func orDefault(value, fallback string) string {
	if value == "" {
		return fallback
	}
	return value
}

// poolNames lists a dispatcher's pools, or nothing when there is no dispatcher
// at all. Separate from Runpod.Pools so the caller does not have to repeat the
// type assertion to ask a question that has an answer either way.
func poolNames(dispatcher dispatch.Dispatcher) []string {
	if worker, ok := dispatcher.(*dispatch.Runpod); ok {
		return worker.Pools()
	}
	return nil
}
