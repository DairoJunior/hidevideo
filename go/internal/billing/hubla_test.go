package billing

import (
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"testing"
	"time"
)

// goldenBody is the payload tests/test_hubla_webhook.py builds, serialised the
// way json.dumps serialises it — spaces after the separators included.
//
// Kept as bytes rather than rebuilt from a Go map because the payload hash is
// taken over exactly these bytes: a Go encoder would emit different whitespace,
// the hash would differ, and the one thing this vector exists to pin would stop
// being pinned.
const goldenBody = `{"type": "subscription.activated", "version": "2.0.0", "event": ` +
	`{"product": {"id": "hubla-essential"}, "subscription": {"id": "subscription-1", ` +
	`"payerId": "payer-1", "status": "active", "credits": 31, "autoRenew": true, ` +
	`"modifiedAt": "2026-08-16T12:00:00Z", "activatedAt": "2026-08-16T12:00:00Z", ` +
	`"version": 7}, "user": {"id": "payer-1", "email": "buyer@example.com"}}}`

// The digests are hashlib's, computed from Python. Hard-coded rather than
// computed here: a Go implementation that hashes the wrong bytes would also
// compute the wrong expectation, and the whole point of a golden vector is that
// one side cannot move on its own.
const (
	goldenBodyHash = "3e1cebbd922b0bf56592045e5a8a9ce1aef504697b382f3e4c9a4ad33b8af548"
	// sha256 of the 43-character reference "A"*43, which
	// test_checkout_reference_is_opaque_hashed_and_read_from_utm_content
	// compares against checkout_reference_hash("A"*43).
	goldenReferenceHash = "0f007385b6f9d4b7eeb2748605afe1a984a0a3bfa3f014d09e2a784ce9e5cd1a"
)

// goldenPlans is the mapping the Python tests pass to parse_webhook.
var goldenPlans = map[string]string{"hubla-essential": "essential"}

// The Hubla product ids and slugs the Python settings test configures, so the
// three-plan mapping is exercised as a deployment would have it.
var configuredPlans = map[string]string{
	"hubla-essential":    "essential",
	"hubla-professional": "professional",
	"hubla-scale":        "scale",
}

// A misparse is a wrong charge, so the vector the two stacks share is the whole
// event and not a field of it.
func TestThePythonGoldenPayloadParsesToTheSameEvent(t *testing.T) {
	event, err := Parse([]byte(goldenBody), goldenPlans)
	if err != nil {
		t.Fatalf("parse: %v", err)
	}

	if event.ID != "subscription-1:7:subscription.activated" {
		t.Errorf("event id: got %q", event.ID)
	}
	if event.PlanSlug != "essential" || event.ProviderVersion != 7 {
		t.Errorf("plan/version: got %q/%d", event.PlanSlug, event.ProviderVersion)
	}
	if event.Status != StatusActive {
		t.Errorf("status: got %q", event.Status)
	}
	if event.CustomerEmail != "buyer@example.com" || event.ExternalCustomerID != "payer-1" {
		t.Errorf("customer: got %q/%q", event.CustomerEmail, event.ExternalCustomerID)
	}
	if event.Credits != 31 || !event.AutoRenew {
		t.Errorf("credits/auto-renew: got %d/%v", event.Credits, event.AutoRenew)
	}
	want := time.Date(2026, 8, 16, 12, 0, 0, 0, time.UTC)
	if !event.OccurredAt.Equal(want) || !event.ActivatedAt.Equal(want) {
		t.Errorf("timestamps: got %s/%s", event.OccurredAt, event.ActivatedAt)
	}
	if got := PayloadHash([]byte(goldenBody)); got != goldenBodyHash {
		t.Errorf("payload hash: got %s, want %s", got, goldenBodyHash)
	}
}

// The reference names the user a payment belongs to. Only its hash may be
// stored, and only its hash may be held in memory long enough to be logged.
func TestTheCheckoutReferenceIsHashedAndNeverKept(t *testing.T) {
	reference := strings.Repeat("A", 43)
	hash, err := CheckoutReferenceHash(reference)
	if err != nil {
		t.Fatalf("hash: %v", err)
	}
	if hash != goldenReferenceHash {
		t.Fatalf("reference hash: got %s, want %s", hash, goldenReferenceHash)
	}

	event, err := Parse(withSubscription(t, map[string]any{
		"firstPaymentSession": map[string]any{"utm": map[string]any{"content": "hv_" + reference}},
	}), goldenPlans)
	if err != nil {
		t.Fatalf("parse: %v", err)
	}
	if event.CheckoutReferenceHash != goldenReferenceHash {
		t.Errorf("parsed hash: got %s", event.CheckoutReferenceHash)
	}
	if rendered := fmt.Sprintf("%+v", event); strings.Contains(rendered, reference) {
		t.Errorf("the raw reference survived into the event: %s", rendered)
	}
}

// A reference that is not exactly the minted shape is refused rather than
// hashed: anything else would let a third party's UTM field decide which row
// this hash is compared against.
func TestAMalformedCheckoutReferenceIsRefused(t *testing.T) {
	for name, reference := range map[string]string{
		"too short":         strings.Repeat("A", 42),
		"too long":          strings.Repeat("A", 44),
		"outside base64url": strings.Repeat("A", 42) + "+",
		"non-ascii":         strings.Repeat("A", 42) + "é",
	} {
		if _, err := CheckoutReferenceHash(reference); reasonOf(t, err) != "invalid_checkout_reference" {
			t.Errorf("%s: got %v", name, err)
		}
	}
}

// The token compare and the idempotency check are separate refusals because
// the route answers them with different statuses — 401 tells the provider its
// credentials are wrong, 400 tells it the request was.
func TestAWrongTokenAndAnUnusableIdempotencyKeyAreRefusedApart(t *testing.T) {
	token := strings.Repeat("s", 32)

	if err := Authenticate(token, token, "event-1"); err != nil {
		t.Fatalf("the golden credentials were refused: %v", err)
	}
	for name, attempt := range map[string][2]string{
		"wrong token":   {token, "wrong"},
		"empty token":   {token, ""},
		"no configured": {"", token},
	} {
		if reason := reasonOf(t, Authenticate(attempt[0], attempt[1], "event-1")); reason != ReasonInvalidAuthentication {
			t.Errorf("%s: got %q", name, reason)
		}
	}
	for name, key := range map[string]string{
		"empty":     "",
		"too long":  strings.Repeat("k", 129),
		"a newline": "event\n1",
		"a control": "event\x001",
	} {
		if reason := reasonOf(t, Authenticate(token, token, key)); reason != "invalid_idempotency" {
			t.Errorf("%s: got %q", name, reason)
		}
	}
	// A space is printable to Python's isprintable, so it must be here too:
	// refusing a key the provider considers valid drops the delivery.
	if err := Authenticate(token, token, "event 1"); err != nil {
		t.Errorf("a key containing a space was refused: %v", err)
	}
}

// Each of these is a payload that must never reach the projection, and each has
// its own reason so a log line says which one arrived.
func TestAnOversizeUnsupportedOrUnknownPayloadIsRefused(t *testing.T) {
	oversize := []byte(strings.Repeat("x", MaxWebhookBytes+1))
	if reason := reasonOf(t, parseError(t, oversize)); reason != "payload_too_large" {
		t.Errorf("oversize: got %q", reason)
	}
	for reason, body := range map[string][]byte{
		"unsupported_version": replaced(t, goldenBody, `"version": "2.0.0"`, `"version": "1.0.0"`),
		"unsupported_event": replaced(t, goldenBody, `"type": "subscription.activated"`,
			`"type": "lead.abandoned_checkout"`),
		"unknown_product": replaced(t, goldenBody, `"id": "hubla-essential"`, `"id": "attacker-product"`),
		"invalid_json":    []byte(`{"type":`),
		"invalid_payload": []byte(`["subscription.activated"]`),
	} {
		if got := reasonOf(t, parseError(t, body)); got != reason {
			t.Errorf("%s: got %q", reason, got)
		}
	}
}

// json.loads reads one value and rejects a trailing one; a streaming decoder
// stops at the first. Without the check, a payload carrying a second object
// would be accepted here with only the first one seen.
func TestATrailingValueOrABadEncodingIsNotJSON(t *testing.T) {
	for name, body := range map[string][]byte{
		"a second object": []byte(goldenBody + goldenBody),
		"invalid utf-8":   append([]byte(goldenBody), 0xff),
	} {
		if reason := reasonOf(t, parseError(t, body)); reason != "invalid_json" {
			t.Errorf("%s: got %q", name, reason)
		}
	}
}

// Python's json produces an int only for an integer literal, so a version of
// 7.0 is a float there and refused. Decoded as a float64 here all three forms
// would be indistinguishable and a payload Python refuses would be applied.
func TestAVersionThatIsNotAnIntegerLiteralIsRefused(t *testing.T) {
	for _, literal := range []string{`7.0`, `7e0`, `"7"`, `true`, `-1`, `null`} {
		body := replaced(t, goldenBody, `"version": 7`, `"version": `+literal)
		if reason := reasonOf(t, parseError(t, body)); reason != "invalid_subscription_version" {
			t.Errorf("version %s: got %q", literal, reason)
		}
	}
	for _, literal := range []string{`31.0`, `"31"`, `-1`} {
		body := replaced(t, goldenBody, `"credits": 31`, `"credits": `+literal)
		if reason := reasonOf(t, parseError(t, body)); reason != "invalid_credits" {
			t.Errorf("credits %s: got %q", literal, reason)
		}
	}
	// Absent credits is not an error — it defaults to zero, which the period
	// floor then turns into one day.
	event, err := Parse(withoutSubscriptionField(t, "credits"), goldenPlans)
	if err != nil || event.Credits != 0 {
		t.Errorf("absent credits: %v, %d", err, event.Credits)
	}
}

// The event type dictates the status, and the order of that reasoning is what
// decides whether a cancelled customer keeps their access.
func TestTheEventTypeDictatesTheStatusItProjects(t *testing.T) {
	for _, testCase := range []struct {
		eventType string
		payload   string
		want      string
	}{
		{EventCreated, `"active"`, StatusIncomplete},
		{EventCreated, `"nonsense"`, StatusIncomplete},
		{EventDeactivated, `"active"`, StatusInactive},
		// A deactivation carrying a status nothing recognises still
		// deactivates: str() makes it a harmless string in Python and the
		// branch overwrites it.
		{EventDeactivated, `7`, StatusInactive},
		{EventRenewalDisabled, `"active"`, StatusCancelled},
		{EventRenewalDisabled, `"inactive"`, StatusInactive},
		{EventActivated, `"active"`, StatusActive},
		{EventExpiring, `"inactive"`, StatusInactive},
	} {
		body := replaced(t, goldenBody, `"type": "subscription.activated"`,
			`"type": "`+testCase.eventType+`"`)
		body = replaced(t, string(body), `"status": "active"`, `"status": `+testCase.payload)
		event, err := Parse(body, goldenPlans)
		if err != nil {
			t.Errorf("%s/%s: %v", testCase.eventType, testCase.payload, err)
			continue
		}
		if event.Status != testCase.want {
			t.Errorf("%s/%s: got %q, want %q",
				testCase.eventType, testCase.payload, event.Status, testCase.want)
		}
	}

	// Only a status nothing dictated has to be one the projection admits.
	for _, payload := range []string{`"nonsense"`, `7`, `""`, `null`} {
		body := replaced(t, goldenBody, `"status": "active"`, `"status": `+payload)
		if reason := reasonOf(t, parseError(t, body)); reason != "invalid_subscription_status" {
			t.Errorf("activated with status %s: got %q", payload, reason)
		}
	}
}

// Python reaches for its default on any falsy value, not just a missing key. A
// nil check in its place would refuse payloads it accepts.
func TestAFalsyFieldFallsBackTheWayPythonsOrDoes(t *testing.T) {
	// An empty user object is still a valid envelope, and payerId then carries
	// the customer.
	event, err := Parse(replaced(t, goldenBody,
		`"user": {"id": "payer-1", "email": "buyer@example.com"}`, `"user": {}`), goldenPlans)
	if err != nil {
		t.Fatalf("empty user: %v", err)
	}
	if event.ExternalCustomerID != "payer-1" || event.CustomerEmail != "" {
		t.Errorf("empty user: got %q/%q", event.ExternalCustomerID, event.CustomerEmail)
	}

	// A blank payerId falls through to the user id rather than being stored.
	event, err = Parse(replaced(t, goldenBody, `"payerId": "payer-1"`, `"payerId": ""`), goldenPlans)
	if err != nil {
		t.Fatalf("blank payer: %v", err)
	}
	if event.ExternalCustomerID != "payer-1" {
		t.Errorf("blank payer: got %q", event.ExternalCustomerID)
	}

	// A falsy first-payment session is an absent one, not a refusal.
	event, err = Parse(withSubscription(t, map[string]any{"firstPaymentSession": nil}), goldenPlans)
	if err != nil || event.CheckoutReferenceHash != "" {
		t.Errorf("null session: %v, %q", err, event.CheckoutReferenceHash)
	}
	// A truthy one that is not an object is its own refusal, so a payload shape
	// nobody expected is never silently ignored.
	if reason := reasonOf(t, parseError(t,
		withSubscription(t, map[string]any{"firstPaymentSession": "yes"}))); reason != "invalid_first_payment_session" {
		t.Errorf("non-object session: got %q", reason)
	}
	if reason := reasonOf(t, parseError(t, withSubscription(t, map[string]any{
		"firstPaymentSession": map[string]any{"utm": "yes"},
	}))); reason != "invalid_utm" {
		t.Errorf("non-object utm: got %q", reason)
	}
}

// An instant with no offset is not an instant. Accepting one would mean
// choosing a timezone for a payment, and the two stacks would choose
// differently.
func TestATimestampWithoutAnOffsetIsRefused(t *testing.T) {
	body := replaced(t, goldenBody, `"modifiedAt": "2026-08-16T12:00:00Z"`,
		`"modifiedAt": "2026-08-16T12:00:00"`)
	if reason := reasonOf(t, parseError(t, body)); reason != "invalid_modified_at" {
		t.Errorf("naive modifiedAt: got %q", reason)
	}
	body = replaced(t, goldenBody, `"activatedAt": "2026-08-16T12:00:00Z"`,
		`"activatedAt": "16/08/2026"`)
	if reason := reasonOf(t, parseError(t, body)); reason != "invalid_activated_at" {
		t.Errorf("unparseable activatedAt: got %q", reason)
	}

	// The offset forms the provider actually emits all mean the same instant.
	for _, form := range []string{
		`"2026-08-16T12:00:00Z"`,
		`"2026-08-16T12:00:00+00:00"`,
		`"2026-08-16T09:00:00-03:00"`,
		`"2026-08-16T12:00:00.000000+00:00"`,
	} {
		body := replaced(t, goldenBody, `"modifiedAt": "2026-08-16T12:00:00Z"`,
			`"modifiedAt": `+form)
		event, err := Parse(body, goldenPlans)
		if err != nil {
			t.Errorf("%s: %v", form, err)
			continue
		}
		if want := time.Date(2026, 8, 16, 12, 0, 0, 0, time.UTC); !event.OccurredAt.Equal(want) {
			t.Errorf("%s: got %s", form, event.OccurredAt)
		}
	}
}

// The provider re-sends the same version on a retry. Applying an equal version
// again would move current_period_end forward every time it retried.
func TestAStaleProviderVersionCannotReplaceANewerProjection(t *testing.T) {
	for _, testCase := range []struct {
		current  *int
		incoming int
		want     bool
	}{
		{nil, 1, true},
		{intPointer(6), 7, true},
		{intPointer(7), 7, false},
		{intPointer(8), 7, false},
	} {
		if got := ShouldApply(testCase.current, testCase.incoming); got != testCase.want {
			t.Errorf("current %v incoming %d: got %v", testCase.current, testCase.incoming, got)
		}
	}
}

// A zero-credit event would otherwise produce period_end == period_start, which
// ck_subscriptions_period refuses — the event would 500 and the provider would
// retry it forever.
func TestTheDerivedPeriodFloorsAtOneDayAndPrefersActivation(t *testing.T) {
	modified := time.Date(2026, 8, 16, 12, 0, 0, 0, time.UTC)
	activated := time.Date(2026, 8, 10, 12, 0, 0, 0, time.UTC)

	start, end := period(Event{OccurredAt: modified, ActivatedAt: activated, Credits: 31})
	if !start.Equal(activated) || !end.Equal(activated.AddDate(0, 0, 31)) {
		t.Errorf("activated window: %s to %s", start, end)
	}
	start, end = period(Event{OccurredAt: modified, Credits: 0})
	if !start.Equal(modified) || !end.Equal(modified.AddDate(0, 0, 1)) {
		t.Errorf("floored window: %s to %s", start, end)
	}
}

// The shadow read is deliberately unfiltered, so the filters _consume_link
// applies in SQL have to be applied here instead — and applied identically, or
// the derivation claims an attribution the real pass would not have made.
func TestAShadowPassJudgesALinkByTheSameFiltersTheRealOneQueriesWith(t *testing.T) {
	event := Event{
		PlanSlug:   "essential",
		OccurredAt: time.Date(2026, 8, 16, 12, 0, 0, 0, time.UTC),
	}
	consumed := event.OccurredAt
	usable := &LinkState{UserID: "u", PlanSlug: "essential", ExpiresAt: event.OccurredAt.Add(time.Hour)}

	if !usableLink(usable, event) {
		t.Error("a live link for this plan was judged unusable")
	}
	for name, link := range map[string]*LinkState{
		"missing":      nil,
		"consumed":     {UserID: "u", PlanSlug: "essential", ExpiresAt: event.OccurredAt.Add(time.Hour), ConsumedAt: &consumed},
		"other plan":   {UserID: "u", PlanSlug: "scale", ExpiresAt: event.OccurredAt.Add(time.Hour)},
		"expired":      {UserID: "u", PlanSlug: "essential", ExpiresAt: event.OccurredAt.Add(-time.Hour)},
		"expiring now": {UserID: "u", PlanSlug: "essential", ExpiresAt: event.OccurredAt},
	} {
		if usableLink(link, event) {
			t.Errorf("%s: judged usable", name)
		}
	}
}

// --- helpers --------------------------------------------------------------

func reasonOf(t *testing.T, err error) string {
	t.Helper()
	if err == nil {
		return ""
	}
	var refusal *Refusal
	if !errors.As(err, &refusal) {
		t.Fatalf("not a refusal: %v", err)
	}
	return refusal.Reason
}

func parseError(t *testing.T, body []byte) error {
	t.Helper()
	event, err := Parse(body, configuredPlans)
	if err == nil {
		t.Fatalf("expected a refusal, parsed %+v", event)
	}
	return err
}

// replaced edits the golden payload in place of rebuilding it, so every variant
// differs from the vector by exactly the field under test.
func replaced(t *testing.T, body, from, to string) []byte {
	t.Helper()
	if !strings.Contains(body, from) {
		t.Fatalf("the golden payload does not contain %q", from)
	}
	return []byte(strings.Replace(body, from, to, 1))
}

// withSubscription re-encodes the golden payload with extra subscription
// fields. Used only where the field being added is not in the vector, so the
// hash does not matter.
func withSubscription(t *testing.T, fields map[string]any) []byte {
	t.Helper()
	payload := decodeGolden(t)
	event := payload["event"].(map[string]any)
	subscription := event["subscription"].(map[string]any)
	for name, value := range fields {
		subscription[name] = value
	}
	encoded, err := json.Marshal(payload)
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	return encoded
}

func withoutSubscriptionField(t *testing.T, field string) []byte {
	t.Helper()
	payload := decodeGolden(t)
	event := payload["event"].(map[string]any)
	delete(event["subscription"].(map[string]any), field)
	encoded, err := json.Marshal(payload)
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	return encoded
}

func decodeGolden(t *testing.T) map[string]any {
	t.Helper()
	var payload map[string]any
	if err := json.Unmarshal([]byte(goldenBody), &payload); err != nil {
		t.Fatalf("the golden payload does not decode: %v", err)
	}
	return payload
}

func intPointer(value int) *int { return &value }
