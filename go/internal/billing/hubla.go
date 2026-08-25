// Package billing ports the Hubla webhook ingress to the control plane.
//
// It is the last surface of the cutover and the only one where a subtle port
// bug cannot be repaired by re-running the work: a subscription written from a
// misparsed payload is a wrong entitlement or a wrong charge, the provider has
// already moved on, and no sweep can reconstruct what the payload said. So the
// package is built to be run twice — once for real, and once beside the
// FastAPI app that is still taking the traffic, deriving what it *would* have
// written and recording that where the two can be compared row by row. The
// switch is HIDEVIDEO_BILLING_SHADOW and it defaults to shadow; see
// docs/plans/rebuild-spa-go-beam.md, which puts billing last for this reason.
//
// backend/billing/hubla.py is the specification rather than the inspiration.
// Every refusal reason, every status derivation and every hash here reproduces
// a Python function, including the parts that are only defensible as parity:
// Python's `or` reaches for its default on any falsy value and not merely on a
// missing key, so a Go nil-check in its place would accept payloads Python
// refuses and refuse ones it accepts — and in shadow mode that reads as a
// diff in the ingress rather than as the bug it is.
//
// Targets Alembic revision 0011; the tables it writes are 0006's and 0007's.
package billing

import (
	"bytes"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"strconv"
	"strings"
	"time"
	"unicode"
	"unicode/utf8"
)

// MaxWebhookBytes bounds the body, mirroring MAX_WEBHOOK_BYTES. A Hubla v2
// event is a few hundred bytes; the ceiling exists so a public, unauthenticated
// endpoint cannot be made to read an unbounded body before it has checked a
// token.
const MaxWebhookBytes = 128 * 1024

// MaxIdempotencyKeyBytes is the ceiling authenticate_webhook applies to the
// idempotency header. billing_events.provider_event_id is unbounded Text, so
// this is not the column's limit — it is a bound on what an unauthenticated
// caller can make this process index, and it is the same bound the usage
// ledger's idempotency_key column carries, so one key shape works everywhere.
const MaxIdempotencyKeyBytes = 128

// The event types the parser admits, mirroring SUPPORTED_EVENTS. Anything else
// — a lead, an abandoned checkout, a product update — is refused rather than
// stored, because an event this code does not understand must not be able to
// move a subscription.
const (
	EventCreated         = "subscription.created"
	EventActivated       = "subscription.activated"
	EventExpiring        = "subscription.expiring"
	EventDeactivated     = "subscription.deactivated"
	EventRenewalDisabled = "subscription.renewal_disabled"
	EventRenewalEnabled  = "subscription.renewal_enabled"
)

var supportedEvents = map[string]bool{
	EventCreated:         true,
	EventActivated:       true,
	EventExpiring:        true,
	EventDeactivated:     true,
	EventRenewalDisabled: true,
	EventRenewalEnabled:  true,
}

// The subscription statuses the projection may hold. Mirrors
// ck_subscriptions_status in migration 0006: the parser derives one of exactly
// these four and the database refuses anything else, so a status the provider
// invents cannot reach the entitlement policy.
const (
	StatusIncomplete = "incomplete"
	StatusActive     = "active"
	StatusCancelled  = "cancelled"
	StatusInactive   = "inactive"
)

// ReasonInvalidAuthentication is the one refusal the route answers 401 to.
// Every other reason is a 400, exactly as routes_billing.py maps them: a
// provider retries anything that is not a 2xx, so a reason that should have
// been a 400 answered as a 401 is a retry storm against a payload that will
// never parse.
const ReasonInvalidAuthentication = "invalid_authentication"

// Refusal is a webhook the ingress will not act on.
//
// It carries the machine reason Python raises as ValueError and nothing else:
// the reason reaches the log so a divergence between the two stacks can be
// found, while the provider is told only "Invalid webhook" — a parser that
// reports which field it disliked is a parser that helps forge a payload.
type Refusal struct{ Reason string }

func (r *Refusal) Error() string { return "billing: " + r.Reason }

func refuse(reason string) error { return &Refusal{Reason: reason} }

// Event is a parsed, authenticated Hubla event.
//
// The optional fields are empty strings and zero times rather than pointers.
// Python distinguishes None from "", but _required_text guarantees a present
// field is non-blank, so "absent" and "blank" are the same state and a pointer
// would only add a nil check to every read.
type Event struct {
	// ID is the provider's own identity for the event, `subscription:version:type`.
	// It is not what idempotency is keyed on — see Receipt.ProviderEventID.
	ID   string
	Type string

	PlanSlug               string
	ExternalSubscriptionID string
	ExternalCustomerID     string
	CustomerEmail          string

	Status          string
	AutoRenew       bool
	ProviderVersion int

	OccurredAt  time.Time
	ActivatedAt time.Time
	Credits     int

	// CheckoutReferenceHash is the sha256 of the reference the checkout URL
	// carried, never the reference itself. The reference is a bearer value: it
	// names the user a payment belongs to, so it is hashed on the way in and
	// only ever compared against billing_checkout_links.token_hash.
	CheckoutReferenceHash string
}

// Authenticate ports authenticate_webhook.
//
// The token compare is constant-time and the empty checks come first, in that
// order, because that is the order Python has them in: an empty configured
// token must not authenticate an empty header. ConstantTimeCompare leaks the
// length of the presented value, which is exactly what secrets.compare_digest
// leaks, so the two stacks are equally reticent.
func Authenticate(expectedToken, receivedToken, idempotencyKey string) error {
	if expectedToken == "" || receivedToken == "" ||
		subtle.ConstantTimeCompare([]byte(expectedToken), []byte(receivedToken)) != 1 {
		return refuse(ReasonInvalidAuthentication)
	}
	if idempotencyKey == "" || len(idempotencyKey) > MaxIdempotencyKeyBytes ||
		!printableHeaderValue(idempotencyKey) {
		return refuse("invalid_idempotency")
	}
	return nil
}

// printableHeaderValue mirrors str.isprintable over a header.
//
// One rune per byte, not per UTF-8 sequence: HTTP header bytes are latin-1 and
// Starlette decodes them that way, so the string Python measures and tests is
// the byte sequence widened. Decoding as UTF-8 instead would accept a key
// Python refuses — a lone 0x85 is NEL there, and here it is an invalid
// sequence that ranges as U+FFFD and passes every printability test.
func printableHeaderValue(value string) bool {
	for index := 0; index < len(value); index++ {
		if !unicode.IsPrint(rune(value[index])) {
			return false
		}
	}
	return true
}

// checkoutReferenceAlphabet is base64url's, which is what the checkout link is
// minted from. Bounded to exactly the alphabet and length so a reference can
// never reach the hash carrying anything else — it is echoed back to us by a
// third party through a UTM field.
const (
	checkoutReferenceAlphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
	checkoutReferenceLength   = 43
)

// CheckoutReferenceHash ports checkout_reference_hash.
//
// Length is counted in bytes here and in characters in Python. They cannot
// disagree on a verdict: a 43-byte reference that is not 43 characters
// contains a non-ASCII byte, which the alphabet check refuses on this side and
// the length check refuses on the other, for the same reason string.
func CheckoutReferenceHash(reference string) (string, error) {
	if len(reference) != checkoutReferenceLength {
		return "", refuse("invalid_checkout_reference")
	}
	for index := 0; index < len(reference); index++ {
		if strings.IndexByte(checkoutReferenceAlphabet, reference[index]) < 0 {
			return "", refuse("invalid_checkout_reference")
		}
	}
	digest := sha256.Sum256([]byte(reference))
	return hex.EncodeToString(digest[:]), nil
}

// PayloadHash is the fingerprint stored on the event row: sha256 of the exact
// bytes received, before any parsing. Taken over the raw body rather than over
// a re-serialisation, so two events that differ only in whitespace are two
// events — which is what makes the hash worth anything when a payload is
// replayed.
func PayloadHash(body []byte) string {
	digest := sha256.Sum256(body)
	return hex.EncodeToString(digest[:])
}

// Parse ports parse_webhook: bytes and the deployment's product mapping in, one
// validated event or a Refusal out.
func Parse(body []byte, productPlans map[string]string) (Event, error) {
	if len(body) > MaxWebhookBytes {
		return Event{}, refuse("payload_too_large")
	}
	// Python decodes the bytes as UTF-8 and raises on a bad sequence.
	// encoding/json replaces invalid bytes with U+FFFD instead of failing, so
	// without this check a body Python refuses outright would be parsed here
	// with mangled ids.
	if !utf8.Valid(body) {
		return Event{}, refuse("invalid_json")
	}

	decoder := json.NewDecoder(bytes.NewReader(body))
	// Numbers as json.Number, not float64: Python's json produces an int only
	// for an integer literal, so `7.0` and `7e0` are floats there and fail its
	// isinstance(int) checks. Decoded as float64 all three would arrive here
	// indistinguishable and a payload Python refuses would be applied.
	decoder.UseNumber()

	var decoded any
	if err := decoder.Decode(&decoded); err != nil {
		return Event{}, refuse("invalid_json")
	}
	// json.loads rejects trailing content; a streaming decoder is happy to
	// stop after the first value, which would let `{...}{...}` through with
	// only the first object seen.
	if decoder.More() {
		return Event{}, refuse("invalid_json")
	}

	payload, isObject := decoded.(map[string]any)
	if !isObject {
		return Event{}, refuse("invalid_payload")
	}
	if version, _ := payload["version"].(string); version != "2.0.0" {
		return Event{}, refuse("unsupported_version")
	}
	eventType, err := requiredText(payload["type"], "event_type")
	if err != nil {
		return Event{}, err
	}
	if !supportedEvents[eventType] {
		return Event{}, refuse("unsupported_event")
	}

	envelope, isObject := payload["event"].(map[string]any)
	if !isObject {
		return Event{}, refuse("invalid_event")
	}
	product, productIsObject := envelope["product"].(map[string]any)
	subscription, subscriptionIsObject := envelope["subscription"].(map[string]any)
	user, userIsObject := objectOrEmpty(envelope["user"])
	if !productIsObject || !subscriptionIsObject || !userIsObject {
		return Event{}, refuse("invalid_event")
	}

	productID, err := requiredText(product["id"], "product_id")
	if err != nil {
		return Event{}, err
	}
	planSlug, known := productPlans[productID]
	if !known {
		// The mapping is configuration, so an unknown product is either a
		// product nobody has configured yet or somebody else's webhook
		// arriving with our token. Either way nothing may be applied.
		return Event{}, refuse("unknown_product")
	}

	subscriptionID, err := requiredText(subscription["id"], "subscription_id")
	if err != nil {
		return Event{}, err
	}
	providerVersion, err := requiredCount(subscription["version"], "invalid_subscription_version")
	if err != nil {
		return Event{}, err
	}
	occurredAt, err := parseTimestamp(subscription["modifiedAt"], "modified_at")
	if err != nil {
		return Event{}, err
	}
	var activatedAt time.Time
	if truthy(subscription["activatedAt"]) {
		activatedAt, err = parseTimestamp(subscription["activatedAt"], "activated_at")
		if err != nil {
			return Event{}, err
		}
	}
	rawCredits, creditsPresent := subscription["credits"]
	credits := 0
	if creditsPresent {
		if credits, err = requiredCount(rawCredits, "invalid_credits"); err != nil {
			return Event{}, err
		}
	}

	status := statusText(subscription["status"])
	// The same elif chain, in the same order: an event type that dictates the
	// status wins over whatever the payload claimed, and only a status nothing
	// dictated has to be one the projection admits. Reordering these would let
	// `subscription.deactivated` carrying a nonsense status be refused instead
	// of deactivating the subscription, which is the one transition a user is
	// owed.
	switch {
	case eventType == EventCreated:
		status = StatusIncomplete
	case eventType == EventDeactivated:
		status = StatusInactive
	case eventType == EventRenewalDisabled && status == StatusActive:
		status = StatusCancelled
	case status != StatusActive && status != StatusInactive:
		return Event{}, refuse("invalid_subscription_status")
	}

	var customerEmail string
	if rawEmail := user["email"]; rawEmail != nil {
		text, err := requiredText(rawEmail, "customer_email")
		if err != nil {
			return Event{}, err
		}
		// Python casefolds. ToLower differs from casefold only for characters
		// (ß, ﬁ) that no deliverable address contains, and matching Python's
		// full case folding would mean taking on golang.org/x/text as a direct
		// dependency for that one difference.
		customerEmail = strings.ToLower(text)
	}

	var customerID string
	rawCustomer := subscription["payerId"]
	if !truthy(rawCustomer) {
		rawCustomer = user["id"]
	}
	if rawCustomer != nil {
		if customerID, err = requiredText(rawCustomer, "customer_id"); err != nil {
			return Event{}, err
		}
	}

	firstPayment, isObject := objectOrEmpty(subscription["firstPaymentSession"])
	if !isObject {
		return Event{}, refuse("invalid_first_payment_session")
	}
	utm, isObject := objectOrEmpty(firstPayment["utm"])
	if !isObject {
		return Event{}, refuse("invalid_utm")
	}
	var checkoutHash string
	if content, isText := utm["content"].(string); isText && strings.HasPrefix(content, "hv_") {
		if checkoutHash, err = CheckoutReferenceHash(content[len("hv_"):]); err != nil {
			return Event{}, err
		}
	}

	return Event{
		ID:                     fmt.Sprintf("%s:%d:%s", subscriptionID, providerVersion, eventType),
		Type:                   eventType,
		PlanSlug:               planSlug,
		ExternalSubscriptionID: subscriptionID,
		ExternalCustomerID:     customerID,
		CustomerEmail:          customerEmail,
		Status:                 status,
		AutoRenew:              truthy(subscription["autoRenew"]),
		ProviderVersion:        providerVersion,
		OccurredAt:             occurredAt,
		ActivatedAt:            activatedAt,
		Credits:                credits,
		CheckoutReferenceHash:  checkoutHash,
	}, nil
}

// ShouldApply ports should_apply_event.
//
// A nil current version means there is nothing to be stale against. Equality
// is not an application: the provider re-sends the same version on a retry, and
// re-applying it would move current_period_end forward on every retry.
func ShouldApply(currentVersion *int, incomingVersion int) bool {
	return currentVersion == nil || incomingVersion > *currentVersion
}

// requiredText mirrors _required_text: anything that is not a non-blank string
// is a refusal named after the field it was read from.
func requiredText(value any, field string) (string, error) {
	text, isText := value.(string)
	if !isText || strings.TrimSpace(text) == "" {
		return "", refuse("invalid_" + field)
	}
	return strings.TrimSpace(text), nil
}

// requiredCount reads a non-negative JSON integer.
//
// The literal is inspected rather than the parsed value, because that is the
// only way to reproduce Python's isinstance(int) check: `7`, `7.0` and `7e0`
// all mean seven, and only the first is an int to json.loads. A value beyond
// int64 is refused here and accepted there — Python's ints are unbounded — but
// it then fails the int4 column, so neither stack applies it and both answer
// the provider with a retryable status.
func requiredCount(value any, reason string) (int, error) {
	number, isNumber := value.(json.Number)
	if !isNumber || strings.ContainsAny(number.String(), ".eE") {
		return 0, refuse(reason)
	}
	parsed, err := number.Int64()
	if err != nil || parsed < 0 {
		return 0, refuse(reason)
	}
	return int(parsed), nil
}

// statusText reproduces `str(subscription.get("status") or "incomplete").lower()`.
//
// The str() is load-bearing and easy to miss: a numeric status is not an error
// in Python, it is the string "5", which the deactivated and created branches
// then overwrite anyway. Refusing a non-string outright here would reject a
// deactivation Python honours — and a deactivation is the event a cancelled
// customer's access depends on.
func statusText(value any) string {
	if !truthy(value) {
		return StatusIncomplete
	}
	if text, isText := value.(string); isText {
		return strings.ToLower(text)
	}
	// No non-string JSON value renders as one of the four admitted statuses,
	// so this reaches the refusal branch exactly as Python's does.
	return strings.ToLower(fmt.Sprint(value))
}

// objectOrEmpty mirrors `value or {}` followed by an isinstance check: a falsy
// value becomes an empty object, a truthy non-object is reported as no object
// at all so the caller can raise the refusal Python names for that field.
func objectOrEmpty(value any) (map[string]any, bool) {
	if !truthy(value) {
		return map[string]any{}, true
	}
	object, isObject := value.(map[string]any)
	return object, isObject
}

// truthy is Python's notion of truth for a decoded JSON value.
//
// It exists because the parser leans on `or` in five places, and `or` falls
// through on "", 0, false and [] as readily as on a missing key. A Go nil-check
// would treat `"status": ""` as a status of "" — which no branch dictates and
// the projection does not admit — instead of as "incomplete".
func truthy(value any) bool {
	switch typed := value.(type) {
	case nil:
		return false
	case bool:
		return typed
	case string:
		return typed != ""
	case json.Number:
		numeric, err := strconv.ParseFloat(typed.String(), 64)
		return err != nil || numeric != 0
	case []any:
		return len(typed) > 0
	case map[string]any:
		return len(typed) > 0
	}
	return true
}

// timestampLayouts are the ISO 8601 forms this endpoint accepts. Every one of
// them carries an offset, which is how the "tzinfo is None is a refusal" rule
// is enforced: a naive instant matches no layout. Go's parser also accepts a
// fractional second after the seconds field without the layout saying so, so
// these six cover the fractional variants too.
var timestampLayouts = []string{
	"2006-01-02T15:04:05Z07:00",
	"2006-01-02T15:04:05Z0700",
	"2006-01-02T15:04:05Z07",
	"2006-01-02T15:04Z07:00",
	"2006-01-02 15:04:05Z07:00",
	"2006-01-02 15:04Z07:00",
}

// parseTimestamp ports _timestamp.
//
// Python replaces a trailing Z and hands the rest to datetime.fromisoformat,
// which by 3.11 accepts most of ISO 8601; this accepts the forms Hubla emits
// plus the common variants. A form Python accepts and this does not is refused
// here and applied there — which is precisely what shadow mode is for: the
// refusal reason reaches the log next to the idempotency key, so the pair can
// be found against Python's 200.
//
// The result is normalised to UTC. The column is timestamptz either way, so
// the instant stored is the same; normalising keeps the recorded shadow
// derivation comparable without an offset in the way.
func parseTimestamp(value any, field string) (time.Time, error) {
	raw, err := requiredText(value, field)
	if err != nil {
		return time.Time{}, err
	}
	// Python's replace() is unconditional and global, so reproduce that rather
	// than only trimming a trailing Z; a stray Z elsewhere has to fail on both
	// sides for the same input.
	raw = strings.ReplaceAll(raw, "Z", "+00:00")
	for _, layout := range timestampLayouts {
		if parsed, err := time.Parse(layout, raw); err == nil {
			return parsed.UTC(), nil
		}
	}
	return time.Time{}, refuse("invalid_" + field)
}
