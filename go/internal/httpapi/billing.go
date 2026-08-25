package httpapi

import (
	"context"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"strconv"
	"strings"

	"github.com/DairoJunior/hidevideo/go/internal/billing"
)

// BillingWebhook is the Hubla ingress's persistence, in its two modes.
//
// Two methods rather than one that consults a flag, so the route reads as the
// decision it is making: a reviewer can see that shadow mode is the branch
// taken unless HIDEVIDEO_BILLING_SHADOW says otherwise, and a test can assert
// that Apply was never reached.
type BillingWebhook interface {
	// Shadow derives what the webhook would do and records the derivation,
	// writing no subscription, no usage period and no ledger row.
	Shadow(ctx context.Context, receipt billing.Receipt) (billing.Outcome, error)
	// Apply reproduces backend/billing/hubla_repository.py::process.
	Apply(ctx context.Context, receipt billing.Receipt) (billing.Outcome, error)
}

// registerBillingRoutes mounts the Hubla ingress.
//
// Registered only when billing is configured here, and configured is the
// fail-closed predicate in config.HublaConfig — a short token or an incomplete
// product mapping means no route, because a webhook answered by a
// half-configured handler is worse than one that never reaches this process.
// The edge does not send it here yet either way; see the cutover note in
// deploy/local-edge/nginx.conf.
func (s *Server) registerBillingRoutes(mux *http.ServeMux) {
	if s.billing == nil || !s.cfg.Hubla.Configured() {
		return
	}
	mux.HandleFunc("POST /api/billing/hubla/webhook", s.handleHublaWebhook)
}

// hublaResponse is Python's body: one word saying what became of the event.
//
// Shadow is omitted when off, so a deployment that has flipped the flag answers
// byte-identically to the FastAPI route it replaced. While it is on, the key is
// how a reader of a captured response knows which stack wrote it.
type hublaResponse struct {
	State  string `json:"state"`
	Shadow bool   `json:"shadow,omitempty"`
}

// handleHublaWebhook is the public ingress. It is unauthenticated in the
// session sense — no cookie, no bearer — and authenticated by a shared token
// plus an idempotency key, exactly as authenticate_webhook does it.
//
// The status codes are the contract, not the body: a webhook provider retries
// anything that is not a 2xx and gives up after a while. A refusal answered as
// a 500 becomes a retry storm; a database failure answered as a 400 becomes a
// payment silently dropped. So every branch below is Python's status, including
// the ones that are only defensible as parity — `unlinked` is a 200 for an
// event we could not attribute to a user, because no retry would find them.
func (s *Server) handleHublaWebhook(w http.ResponseWriter, r *http.Request) {
	body, ok := s.webhookBody(w, r)
	if !ok {
		return
	}
	idempotencyKey := r.Header.Get("X-Hubla-Idempotency")

	// Authentication before parsing, in that order: a caller with the wrong
	// token learns nothing about which payloads this endpoint would have
	// accepted.
	if err := billing.Authenticate(s.cfg.Hubla.WebhookToken,
		r.Header.Get("X-Hubla-Token"), idempotencyKey); err != nil {
		s.refuseWebhook(w, err, idempotencyKey)
		return
	}
	event, err := billing.Parse(body, s.cfg.Hubla.ProductPlans)
	if err != nil {
		s.refuseWebhook(w, err, idempotencyKey)
		return
	}

	record, mode := s.billing.Shadow, "shadow"
	if !s.cfg.Hubla.Shadow {
		record, mode = s.billing.Apply, "apply"
	}
	outcome, err := record(r.Context(), billing.Receipt{
		ProviderEventID: idempotencyKey,
		PayloadHash:     billing.PayloadHash(body),
		Event:           event,
	})
	if err != nil {
		// A 500 so the provider retries: the event was authentic and the
		// failure was ours. The alternative — reporting a 2xx we did not
		// achieve — loses the payment with no trace but this log line.
		s.log.Error("could not record a billing event",
			slog.String("mode", mode),
			slog.String("event_type", event.Type),
			slog.String("idempotency_key", idempotencyKey),
			slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Internal Server Error")
		return
	}

	attributes := []any{
		slog.String("mode", mode),
		slog.String("state", outcome.State),
		slog.String("event_type", event.Type),
		slog.String("plan", event.PlanSlug),
		slog.String("subscription", event.ExternalSubscriptionID),
		slog.Int("provider_version", event.ProviderVersion),
		slog.String("idempotency_key", idempotencyKey),
	}
	if outcome.Derivation != nil {
		// The transition is the part of a derivation worth having in the log as
		// well as in the row: it is what an operator watching a cutover is
		// actually asking about — first payments becoming subscriptions.
		attributes = append(attributes,
			slog.String("transition", outcome.Derivation.Transition))
	}
	s.log.Info("billing event recorded", attributes...)

	writeJSON(w, http.StatusOK, hublaResponse{State: outcome.State, Shadow: outcome.Shadow})
}

// refuseWebhook answers a Refusal the way routes_billing.py does: 401 for a
// failed authentication, 400 for everything else, and the same opaque detail
// for both.
//
// The reason is logged and never returned. A provider does not read error
// bodies, and a caller probing this endpoint should not be told whether it was
// the token, the version or the product id that it got wrong.
func (s *Server) refuseWebhook(w http.ResponseWriter, err error, idempotencyKey string) {
	reason := "unknown"
	status := http.StatusBadRequest
	var refusal *billing.Refusal
	if errors.As(err, &refusal) {
		reason = refusal.Reason
		if reason == billing.ReasonInvalidAuthentication {
			status = http.StatusUnauthorized
		}
	}
	// Warn, not Error: a refused webhook is the endpoint working. It is logged
	// at all because in shadow mode a refusal here against a 200 from Python is
	// the divergence the whole exercise is looking for, and the reason plus the
	// key is what makes the pair findable.
	s.log.Warn("billing webhook refused",
		slog.String("reason", reason),
		slog.Int("status", status),
		slog.String("idempotency_key", idempotencyKey))
	writeDetail(w, status, "Invalid webhook")
}

// webhookBody reads the payload, refusing one that is too large before
// anything looks at it.
//
// The declared length is checked first, as Python does, so an oversize body is
// refused without being read. Both the declaration and the actual length are
// checked, because the declaration is the sender's claim about itself.
func (s *Server) webhookBody(w http.ResponseWriter, r *http.Request) ([]byte, bool) {
	if declared := r.Header.Get("Content-Length"); declared != "" {
		length, err := strconv.Atoi(strings.TrimSpace(declared))
		if err != nil {
			// Python's int() raises and the route turns that into a 400 of its
			// own. Go's server rejects most malformed lengths before a handler
			// runs, so this is the narrow case it lets through.
			writeDetail(w, http.StatusBadRequest, "Invalid content length")
			return nil, false
		}
		if length > billing.MaxWebhookBytes {
			writeDetail(w, http.StatusRequestEntityTooLarge, "Payload too large")
			return nil, false
		}
	}

	// One byte past the ceiling, so a body that lied about its length is
	// detected rather than silently truncated to exactly the limit.
	body, err := io.ReadAll(io.LimitReader(r.Body, billing.MaxWebhookBytes+1))
	if err != nil {
		// The connection broke mid-body, so this answer is unlikely to reach
		// anyone; it exists so the handler does not continue with half a
		// payload.
		s.log.Warn("could not read a billing webhook body",
			slog.String("error", err.Error()))
		writeDetail(w, http.StatusBadRequest, "Invalid webhook")
		return nil, false
	}
	if len(body) > billing.MaxWebhookBytes {
		writeDetail(w, http.StatusRequestEntityTooLarge, "Payload too large")
		return nil, false
	}
	return body, true
}
