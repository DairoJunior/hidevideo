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
	"syscall"
	"time"

	"github.com/DairoJunior/hidevideo/go/internal/config"
	"github.com/DairoJunior/hidevideo/go/internal/db"
	"github.com/DairoJunior/hidevideo/go/internal/httpapi"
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

	dialCtx, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()

	pool, err := db.Open(dialCtx, cfg.DatabaseURL, config.ExpectedRevision)
	if err != nil {
		return err
	}
	defer pool.Close()

	// Report the schema state once at boot. Starting on the wrong revision is
	// not fatal — /health/ready returns 503 and the orchestrator withholds
	// traffic — but it should be loud in the logs.
	if readiness := pool.Check(dialCtx); !readiness.Ready {
		log.Warn("database not ready at startup",
			slog.String("reason", readiness.Reason),
			slog.String("revision", readiness.Revision))
	}

	server := &http.Server{
		Addr:              cfg.Addr,
		Handler:           httpapi.New(cfg, pool, log).Handler(),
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

func orDefault(value, fallback string) string {
	if value == "" {
		return fallback
	}
	return value
}
