package httpapi

import (
	"context"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"strconv"
	"strings"
	"testing"

	"github.com/DairoJunior/hidevideo/go/internal/billing"
	"github.com/DairoJunior/hidevideo/go/internal/config"
	"github.com/DairoJunior/hidevideo/go/internal/users"
)

// --- fakes ----------------------------------------------------------------

type fakeBillingStore struct {
	shadowed []billing.Receipt
	applied  []billing.Receipt
	outcome  billing.Outcome
	err      error
}

func (f *fakeBillingStore) Shadow(_ context.Context, receipt billing.Receipt) (billing.Outcome, error) {
	f.shadowed = append(f.shadowed, receipt)
	if f.err != nil {
		return billing.Outcome{}, f.err
	}
	outcome := f.outcome
	outcome.Shadow = true
	outcome.Derivation = &billing.Derivation{Transition: billing.TransitionInsert}
	return outcome, nil
}

func (f *fakeBillingStore) Apply(_ context.Context, receipt billing.Receipt) (billing.Outcome, error) {
	f.applied = append(f.applied, receipt)
	if f.err != nil {
		return billing.Outcome{}, f.err
	}
	return f.outcome, nil
}

// --- harness --------------------------------------------------------------

// The token and the payload are the ones tests/test_hubla_webhook_api.py and
// tests/test_hubla_webhook.py use, so a divergence in authentication, parsing
// or hashing fails here rather than arriving as a wrong charge.
const (
	testHublaToken = "tttttttttttttttttttttttttttttttt"
	testHublaKey   = "event-1"

	goldenWebhookBody = `{"type": "subscription.activated", "version": "2.0.0", "event": ` +
		`{"product": {"id": "hubla-essential"}, "subscription": {"id": "subscription-1", ` +
		`"payerId": "payer-1", "status": "active", "credits": 31, "autoRenew": true, ` +
		`"modifiedAt": "2026-08-16T12:00:00Z", "activatedAt": "2026-08-16T12:00:00Z", ` +
		`"version": 7}, "user": {"id": "payer-1", "email": "buyer@example.com"}}}`
	// hashlib.sha256 of exactly those bytes.
	goldenWebhookHash = "3e1cebbd922b0bf56592045e5a8a9ce1aef504697b382f3e4c9a4ad33b8af548"
)

type billingHarness struct {
	*harness
	store *fakeBillingStore
}

// newBillingHarness mounts the webhook with a complete Hubla environment, in
// shadow mode — the default a deployment gets.
func newBillingHarness(t *testing.T) *billingHarness {
	t.Helper()
	h := newAuthHarness(t, testUser(t, regularID, "regular", users.RoleUser))
	store := &fakeBillingStore{outcome: billing.Outcome{State: billing.OutcomeProcessed}}
	h.server.billing = store
	h.server.cfg.Hubla = config.HublaConfig{
		WebhookToken: testHublaToken,
		ProductPlans: map[string]string{
			"hubla-essential":    "essential",
			"hubla-professional": "professional",
			"hubla-scale":        "scale",
		},
		Shadow: true,
	}
	h.handler = h.server.Handler()
	return &billingHarness{harness: h, store: store}
}

// applying flips HIDEVIDEO_BILLING_SHADOW off, which is the deliberate act the
// flag exists to require.
func (b *billingHarness) applying(t *testing.T) {
	t.Helper()
	b.server.cfg.Hubla.Shadow = false
	b.handler = b.server.Handler()
}

// post sends a webhook. Raw bytes rather than a marshalled value, because the
// payload hash is over the bytes as received and a re-encoding would change it.
func (b *billingHarness) post(t *testing.T, body string, opts ...func(*http.Request)) (*http.Response, string) {
	t.Helper()
	req := httptest.NewRequest(http.MethodPost, "/api/billing/hubla/webhook", strings.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("X-Hubla-Token", testHublaToken)
	req.Header.Set("X-Hubla-Idempotency", testHublaKey)
	req.Header.Set("Content-Length", strconv.Itoa(len(body)))
	for _, opt := range opts {
		opt(req)
	}
	rec := httptest.NewRecorder()
	b.handler.ServeHTTP(rec, req)
	res := rec.Result()
	raw, _ := io.ReadAll(res.Body)
	return res, strings.TrimSpace(string(raw))
}

func withHeader(name, value string) func(*http.Request) {
	return func(r *http.Request) { r.Header.Set(name, value) }
}

// --- shadow mode ----------------------------------------------------------

// The whole point of the flag: a deployment that has not been diffed yet must
// be unable to write a subscription, however the request is shaped.
func TestShadowModeDerivesAndNeverApplies(t *testing.T) {
	h := newBillingHarness(t)

	res, body := h.post(t, goldenWebhookBody)

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200", res.StatusCode)
	}
	if body != `{"state":"processed","shadow":true}` {
		t.Errorf("body: %s", body)
	}
	if len(h.store.applied) != 0 {
		t.Fatalf("shadow mode reached the applying path: %+v", h.store.applied)
	}
	if len(h.store.shadowed) != 1 {
		t.Fatalf("shadow calls: %d", len(h.store.shadowed))
	}
	receipt := h.store.shadowed[0]
	if receipt.ProviderEventID != testHublaKey {
		t.Errorf("provider event id: got %q", receipt.ProviderEventID)
	}
	// The hash is over the exact bytes received: this is the vector that would
	// catch a handler that re-encoded the body before hashing it.
	if receipt.PayloadHash != goldenWebhookHash {
		t.Errorf("payload hash: got %s, want %s", receipt.PayloadHash, goldenWebhookHash)
	}
	if receipt.Event.ID != "subscription-1:7:subscription.activated" {
		t.Errorf("event id: got %q", receipt.Event.ID)
	}
	if receipt.Event.PlanSlug != "essential" || receipt.Event.Status != billing.StatusActive {
		t.Errorf("event: %+v", receipt.Event)
	}
}

// With the flag off the route has to be indistinguishable from the FastAPI one
// it replaces, down to the body — the shadow marker is what a diff keys on, so
// it must not survive the flip.
func TestTheFlagOffAppliesAndAnswersExactlyAsPythonDoes(t *testing.T) {
	h := newBillingHarness(t)
	h.applying(t)

	res, body := h.post(t, goldenWebhookBody)

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200", res.StatusCode)
	}
	if body != `{"state":"processed"}` {
		t.Errorf("body: %s", body)
	}
	if len(h.store.shadowed) != 0 || len(h.store.applied) != 1 {
		t.Errorf("calls: %d shadowed, %d applied", len(h.store.shadowed), len(h.store.applied))
	}
}

// duplicate, stale and unlinked are all 200s. A provider retries anything else,
// and every one of these is an answer that will not change on a retry.
func TestEveryDecidedOutcomeIsA200(t *testing.T) {
	for _, state := range []string{
		billing.OutcomeProcessed,
		billing.OutcomeDuplicate,
		billing.OutcomeStale,
		billing.OutcomeUnlinked,
	} {
		h := newBillingHarness(t)
		h.store.outcome = billing.Outcome{State: state}

		res, body := h.post(t, goldenWebhookBody)

		if res.StatusCode != http.StatusOK {
			t.Errorf("%s: status %d", state, res.StatusCode)
		}
		if !strings.Contains(body, `"state":"`+state+`"`) {
			t.Errorf("%s: body %s", state, body)
		}
	}
}

// --- refusals -------------------------------------------------------------

// The status split is the contract with the provider: 401 says the credentials
// are wrong, 400 says the request is, and neither says which field gave it away.
func TestAWrongTokenIs401AndAnUnusablePayloadIs400(t *testing.T) {
	h := newBillingHarness(t)

	res, body := h.post(t, goldenWebhookBody, withHeader("X-Hubla-Token", "wrong"))
	if res.StatusCode != http.StatusUnauthorized {
		t.Errorf("wrong token: status %d", res.StatusCode)
	}
	if body != `{"detail":"Invalid webhook"}` {
		t.Errorf("wrong token: body %s", body)
	}

	res, _ = h.post(t, goldenWebhookBody, withHeader("X-Hubla-Idempotency", ""))
	if res.StatusCode != http.StatusBadRequest {
		t.Errorf("missing idempotency key: status %d", res.StatusCode)
	}

	for name, payload := range map[string]string{
		"unsupported version": strings.Replace(goldenWebhookBody, `"2.0.0"`, `"1.0.0"`, 1),
		"unknown product":     strings.Replace(goldenWebhookBody, "hubla-essential", "attacker", 1),
		"not json":            `{"type":`,
	} {
		res, body := h.post(t, payload)
		if res.StatusCode != http.StatusBadRequest {
			t.Errorf("%s: status %d", name, res.StatusCode)
		}
		if body != `{"detail":"Invalid webhook"}` {
			t.Errorf("%s: body %s", name, body)
		}
	}
	if len(h.store.shadowed) != 0 || len(h.store.applied) != 0 {
		t.Errorf("a refused webhook reached the store: %+v %+v", h.store.shadowed, h.store.applied)
	}
}

// An oversize body is refused before the token is compared, so a stranger
// cannot make this endpoint read 128 KiB per request while guessing tokens.
func TestAnOversizePayloadIs413AndIsNotEvenAuthenticated(t *testing.T) {
	h := newBillingHarness(t)

	res, body := h.post(t, strings.Repeat("x", billing.MaxWebhookBytes+1),
		withHeader("X-Hubla-Token", "wrong"))

	if res.StatusCode != http.StatusRequestEntityTooLarge {
		t.Fatalf("status: got %d, want 413", res.StatusCode)
	}
	if body != `{"detail":"Payload too large"}` {
		t.Errorf("body: %s", body)
	}
	if len(h.store.shadowed) != 0 {
		t.Error("an oversize payload reached the store")
	}
}

// The declared length is the sender's claim about itself, so both it and the
// bytes are checked — and a claim that is not a number is its own refusal,
// because Python's int() raises there and answers differently.
func TestADeclaredLengthIsCheckedBeforeTheBodyIsRead(t *testing.T) {
	h := newBillingHarness(t)

	res, body := h.post(t, goldenWebhookBody,
		withHeader("Content-Length", strconv.Itoa(billing.MaxWebhookBytes+1)))
	if res.StatusCode != http.StatusRequestEntityTooLarge {
		t.Errorf("oversize declaration: status %d", res.StatusCode)
	}
	if body != `{"detail":"Payload too large"}` {
		t.Errorf("oversize declaration: body %s", body)
	}

	res, body = h.post(t, goldenWebhookBody, withHeader("Content-Length", "not-a-number"))
	if res.StatusCode != http.StatusBadRequest {
		t.Errorf("malformed declaration: status %d", res.StatusCode)
	}
	if body != `{"detail":"Invalid content length"}` {
		t.Errorf("malformed declaration: body %s", body)
	}
}

// A database failure on an authentic event must be a retryable status: the
// alternative is a payment reported as handled that nothing recorded.
func TestAStoreFailureIsA500SoTheProviderRetries(t *testing.T) {
	h := newBillingHarness(t)
	h.store.err = errors.New("the database went away")

	res, body := h.post(t, goldenWebhookBody)

	if res.StatusCode != http.StatusInternalServerError {
		t.Fatalf("status: got %d, want 500", res.StatusCode)
	}
	if strings.Contains(body, "database") {
		t.Errorf("the failure reason reached the provider: %s", body)
	}
}

// --- registration ---------------------------------------------------------

// A half-configured billing environment must not answer webhooks at all. The
// route being absent is a 404 the edge never sends traffic to; a handler with a
// short token would be a public endpoint guarding a subscription write.
func TestTheRouteIsAbsentUntilBillingIsFullyConfigured(t *testing.T) {
	for name, mutate := range map[string]func(*billingHarness){
		"no store": func(h *billingHarness) { h.server.billing = nil },
		"short token": func(h *billingHarness) {
			h.server.cfg.Hubla.WebhookToken = "too-short"
		},
		"one product missing": func(h *billingHarness) {
			h.server.cfg.Hubla.ProductPlans = map[string]string{"hubla-essential": "essential"}
		},
		"two products sharing an id": func(h *billingHarness) {
			// What config.hublaConfig produces when two HUBLA_PRODUCT_* carry
			// the same value: a mapping short of the three plans.
			h.server.cfg.Hubla.ProductPlans = map[string]string{
				"hubla-essential": "essential", "hubla-scale": "scale",
			}
		},
	} {
		h := newBillingHarness(t)
		mutate(h)
		h.handler = h.server.Handler()

		res, _ := h.post(t, goldenWebhookBody)

		if res.StatusCode != http.StatusNotFound {
			t.Errorf("%s: status %d, want 404", name, res.StatusCode)
		}
	}
}
