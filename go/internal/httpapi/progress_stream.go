package httpapi

import (
	"context"
	"encoding/json"
	"errors"
	"log/slog"
	"net/http"
	"strings"
	"time"

	"github.com/gorilla/websocket"

	"github.com/DairoJunior/hidevideo/go/internal/jobs"
	"github.com/DairoJunior/hidevideo/go/internal/labels"
)

// How the streams pace themselves.
const (
	// pollInterval is the backstop re-read. The broker is the fast path — a
	// worker callback wakes every watcher immediately — but this has to stay
	// while the FastAPI app is still running jobs in-process, because those
	// writes land in the database without ever passing through this process.
	// Once dispatch is Go-owned it becomes a pure lost-callback safety net and
	// can be lengthened considerably.
	pollInterval = time.Second

	// heartbeatInterval keeps proxies and load balancers from dropping a
	// stream that is simply waiting on a long GPU step.
	heartbeatInterval = 15 * time.Second

	// streamLifetime bounds a single connection. A client that still cares
	// reconnects; without it, an abandoned stream on a job that never reaches
	// a terminal state would hold a goroutine forever.
	streamLifetime = 30 * time.Minute
)

// streamMessage is the progress frame both transports send.
//
// The field set and names are exactly what backend/api/websocket_progress.py
// emits, so the existing frontend/js/websocket.js reads a Go-served stream
// without changing a line.
type streamMessage struct {
	JobID        string  `json:"job_id"`
	Status       string  `json:"status"`
	Percent      percent `json:"percent"`
	Stage        string  `json:"stage"`
	FrameCurrent int     `json:"frame_current"`
	FrameTotal   int     `json:"frame_total"`
	Message      string  `json:"message"`
	// Present only on a failed job, as in Python. Note that a failed job whose
	// error_summary is NULL yields an absent key here where Python sends
	// "error": null — clients read `data.error || <fallback>`, which treats
	// absent, null and "" identically.
	Error *string `json:"error,omitempty"`
}

// vanishedMessage is what a client gets if the job disappears mid-stream —
// deleted, or expired out from under it. Same shape as Python's.
type vanishedMessage struct {
	Error  string `json:"error"`
	Status string `json:"status"`
}

func messageFor(snapshot jobs.Snapshot, isAdmin bool) streamMessage {
	stage, message := labels.Progress(snapshot.Percent, snapshot.Stage, snapshot.Message, isAdmin)
	msg := streamMessage{
		JobID:        snapshot.ID,
		Status:       snapshot.State,
		Percent:      percent(snapshot.Percent),
		Stage:        stage,
		FrameCurrent: snapshot.ProcessedFrames,
		FrameTotal:   snapshot.TotalFrames,
		Message:      message,
	}
	if snapshot.State == "failed" {
		msg.Error = maskError(snapshot.Error, isAdmin)
	}
	return msg
}

func (s *Server) registerProgressRoutes(mux *http.ServeMux) {
	mux.Handle("GET /api/progress/{job_id}/events", s.requireUser(http.HandlerFunc(s.handleProgressSSE)))
	mux.Handle("GET /ws/progress/{job_id}", s.requireUser(http.HandlerFunc(s.handleProgressWebSocket)))
}

// --- the shared loop ------------------------------------------------------

// streamSink is what a transport has to provide: a way to send one frame and a
// way to prove the connection is still there while nothing is happening.
type streamSink interface {
	send(payload any) error
	heartbeat() error
}

// streamProgress drives a connection until the job finishes, the client leaves,
// or the connection has been open long enough.
//
// It re-reads the job row on every wake-up rather than trusting a payload
// carried on the signal, so there is a single source of truth for what a client
// is told — and so an update written by the still-running Python app, which
// never touches this process, is picked up too.
func (s *Server) streamProgress(ctx context.Context, sink streamSink, jobID string, isAdmin bool, initial jobs.Snapshot) {
	updates, release := s.progress.Subscribe(jobID)
	defer release()

	// Send the current state immediately: a client attaching to a job that is
	// already at 80% should not sit at zero waiting for the next tick.
	last := messageFor(initial, isAdmin)
	if err := sink.send(last); err != nil {
		return
	}
	if initial.Terminal() {
		return
	}

	poll := time.NewTicker(pollInterval)
	defer poll.Stop()
	beat := time.NewTicker(heartbeatInterval)
	defer beat.Stop()
	deadline := time.NewTimer(streamLifetime)
	defer deadline.Stop()

	for {
		select {
		case <-ctx.Done():
			return
		case <-deadline.C:
			return
		case <-beat.C:
			if err := sink.heartbeat(); err != nil {
				return
			}
			continue
		case <-updates:
		case <-poll.C:
		}

		snapshot, err := s.jobReader.Get(ctx, jobID)
		switch {
		case errors.Is(err, jobs.ErrNotFound):
			_ = sink.send(vanishedMessage{
				Error: notFoundMessage(jobID), Status: "not_found",
			})
			return
		case err != nil:
			// A database blip is transient and the maintenance gate already
			// covers a real outage; tearing down every live stream would turn
			// a hiccup into a visible failure for everyone watching.
			if ctx.Err() != nil {
				return
			}
			s.log.Warn("progress stream could not re-read the job",
				slog.String("job_id", jobID), slog.String("error", err.Error()))
			continue
		}

		current := messageFor(snapshot, isAdmin)
		// Send on any visible change, not just a percentage change as the
		// Python loop did — a stage that advances without moving the
		// percentage is exactly the update a user is waiting to see. Comparing
		// the rendered frame also means no duplicate is ever sent.
		if current != last {
			if err := sink.send(current); err != nil {
				return
			}
			last = current
		}
		if snapshot.Terminal() {
			return
		}
	}
}

// startStream does the checks both transports share, returning the job to
// stream. Ownership is enforced before the connection is upgraded or the
// event stream is opened, so an unauthorised watcher never gets a socket.
func (s *Server) startStream(w http.ResponseWriter, r *http.Request) (jobs.Snapshot, bool, bool) {
	snapshot, user, ok := s.loadVisibleJob(w, r)
	if !ok {
		return jobs.Snapshot{}, false, false
	}
	return snapshot, user.IsAdmin(), true
}

// --- server-sent events ---------------------------------------------------

type sseSink struct {
	w       http.ResponseWriter
	flusher http.Flusher
}

func (s sseSink) send(payload any) error {
	encoded, err := json.Marshal(payload)
	if err != nil {
		return err
	}
	// The payload is compact JSON on one line, so a single data: field is
	// enough; a multi-line body would need one data: line per line.
	if _, err := s.w.Write([]byte("data: " + string(encoded) + "\n\n")); err != nil {
		return err
	}
	s.flusher.Flush()
	return nil
}

func (s sseSink) heartbeat() error {
	// A comment line: valid SSE that every client ignores.
	if _, err := s.w.Write([]byte(": keepalive\n\n")); err != nil {
		return err
	}
	s.flusher.Flush()
	return nil
}

func (s *Server) handleProgressSSE(w http.ResponseWriter, r *http.Request) {
	snapshot, isAdmin, ok := s.startStream(w, r)
	if !ok {
		return
	}

	flusher, canFlush := w.(http.Flusher)
	if !canFlush {
		// Nothing would reach the client until the handler returned, which for
		// a progress stream is never.
		s.log.Error("the response writer cannot flush; server-sent events are unavailable")
		writeDetail(w, http.StatusInternalServerError, "Streaming is unavailable.")
		return
	}

	h := w.Header()
	h.Set("Content-Type", "text/event-stream")
	h.Set("Connection", "keep-alive")
	// Tells nginx-style proxies not to buffer, which would defeat the point.
	h.Set("X-Accel-Buffering", "no")
	w.WriteHeader(http.StatusOK)

	// EventSource reconnects on its own when the server closes the stream,
	// including the close after a job finishes. A long retry keeps that from
	// becoming a reconnect loop for a client that has not called close() yet;
	// the reconnect is harmless either way, since it just re-reads a terminal
	// job and ends again.
	if _, err := w.Write([]byte("retry: 30000\n\n")); err != nil {
		return
	}
	flusher.Flush()

	s.streamProgress(r.Context(), sseSink{w: w, flusher: flusher},
		snapshot.ID, isAdmin, snapshot)
}

// --- websocket ------------------------------------------------------------

// writeWait bounds a single frame write so a client that stops reading cannot
// pin the goroutine indefinitely.
const writeWait = 10 * time.Second

// upgraderFor builds the upgrader for one request's worth of work.
//
// A function rather than a package-level var because CheckOrigin has to consult
// the server's configuration, and gorilla's default cannot. The default compares
// Origin to the request's Host, which is the right question only for an edge
// that passes requests through; see originAllowed.
//
// The check matters as much as it did: the socket authenticates with the session
// cookie, so without it any page could open one on a visitor's behalf.
// SameSite=Strict already withholds the cookie cross-site; this is the second
// lock on the same door. (Starlette does not check Origin, so this is stricter
// than the FastAPI endpoint it replaces.)
func (s *Server) upgraderFor() websocket.Upgrader {
	return websocket.Upgrader{
		HandshakeTimeout: 10 * time.Second,
		CheckOrigin:      s.checkWebSocketOrigin,
	}
}

// checkWebSocketOrigin is originAllowed plus gorilla's rule for a handshake that
// carries no Origin at all, which it allows.
//
// That is a real difference from the admin mutations, which refuse one, and both
// are right. Only a browser can be made to issue a request its user did not
// intend, and a browser always sends Origin on a WebSocket handshake — so a
// handshake without one is a non-browser client, which no hostile page can
// drive. Refusing it would buy nothing and would drop every non-browser reader
// of a job's progress. The session cookie still has to be there and still has to
// be valid: startStream has already run by the time the upgrade is attempted.
func (s *Server) checkWebSocketOrigin(r *http.Request) bool {
	if strings.TrimSpace(r.Header.Get("Origin")) == "" {
		return true
	}
	return s.originAllowed(r)
}

type wsSink struct{ conn *websocket.Conn }

func (s wsSink) send(payload any) error {
	if err := s.conn.SetWriteDeadline(time.Now().Add(writeWait)); err != nil {
		return err
	}
	return s.conn.WriteJSON(payload)
}

func (s wsSink) heartbeat() error {
	if err := s.conn.SetWriteDeadline(time.Now().Add(writeWait)); err != nil {
		return err
	}
	return s.conn.WriteMessage(websocket.PingMessage, nil)
}

func (s *Server) handleProgressWebSocket(w http.ResponseWriter, r *http.Request) {
	// Authorisation runs before the upgrade: a rejected client gets a plain
	// HTTP error rather than a socket that is immediately closed.
	snapshot, isAdmin, ok := s.startStream(w, r)
	if !ok {
		return
	}

	upgrader := s.upgraderFor()
	conn, err := upgrader.Upgrade(w, r, nil)
	if err != nil {
		// Upgrade has already written its own error response.
		s.log.Info("websocket upgrade refused",
			slog.String("job_id", snapshot.ID), slog.String("error", err.Error()))
		return
	}
	defer conn.Close()

	ctx, cancel := context.WithCancel(r.Context())
	defer cancel()

	// Nothing is expected from the client, but the read side still has to be
	// serviced: it is what delivers a close frame and what notices a dropped
	// connection, and without it a closed tab would look alive until the
	// stream's own deadline.
	go func() {
		defer cancel()
		conn.SetReadLimit(512)
		for {
			if _, _, err := conn.NextReader(); err != nil {
				return
			}
		}
	}()

	s.streamProgress(ctx, wsSink{conn: conn}, snapshot.ID, isAdmin, snapshot)

	// Say goodbye properly so the browser reports a clean close rather than an
	// error, which frontend/js/websocket.js treats as a reason to fall back to
	// polling.
	_ = conn.SetWriteDeadline(time.Now().Add(writeWait))
	_ = conn.WriteMessage(websocket.CloseMessage,
		websocket.FormatCloseMessage(websocket.CloseNormalClosure, ""))
}
