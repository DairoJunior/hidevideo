package billing

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/DairoJunior/hidevideo/go/internal/ids"
)

// Provider is the value Python writes on every billing_events row it owns, and
// the provider these subscriptions belong to.
const Provider = "hubla"

// ShadowProvider is where a shadow pass records what it would have done.
//
// billing_events is keyed unique on (provider, provider_event_id) and its
// provider column carries no CHECK constraint, so a second provider name is a
// whole second namespace inside the table: the shadow row for an event cannot
// collide with the row Python wrote for the same event, and its own repeat
// detection still works because a retry carries the same idempotency key. This
// is why the port needs no migration. It also makes the diff one join:
//
//	select python.provider_event_id, python.state, shadow.state, shadow.error_summary
//	  from hidevideo.billing_events python
//	  join hidevideo.billing_events shadow using (provider_event_id)
//	 where python.provider = 'hubla' and shadow.provider = 'hubla-shadow'
//	   and (python.state, python.payload_hash) <> (shadow.state, shadow.payload_hash);
//
// Twelve characters, inside the column's String(24).
const ShadowProvider = "hubla-shadow"

// The states billing_events admits, mirroring ck_billing_events_state. A row is
// opened `received` and finished as one of the other three; nothing sweeps a
// row left `received`, which is how a crashed transaction is visible.
const (
	StateReceived  = "received"
	StateProcessed = "processed"
	StateIgnored   = "ignored"
	StateFailed    = "failed"
)

// The words process() answers with. They are the response body, not the row
// state — the two differ deliberately: `stale` is a row `ignored`, `unlinked` is
// a row `failed`, and both are still a 200 to the provider.
const (
	OutcomeProcessed = "processed"
	OutcomeDuplicate = "duplicate"
	OutcomeStale     = "stale"
	OutcomeUnlinked  = "unlinked"
)

// ReasonCheckoutLinkRequired is the only error_summary process() writes: a paid
// event that names no user we can attribute it to. It is recorded rather than
// retried because nothing about retrying it would find the user.
const ReasonCheckoutLinkRequired = "checkout_link_required"

// Receipt is an authenticated webhook, ready to be applied or derived.
type Receipt struct {
	// ProviderEventID is the x-hubla-idempotency header, and it — not
	// Event.ID, which is derived from the payload — is what idempotency is
	// keyed on, exactly as hubla_repository.process has it. Keying on the
	// derived id instead would collapse two genuinely different deliveries
	// that happen to describe the same subscription version.
	ProviderEventID string
	// PayloadHash is sha256 of the exact bytes received.
	PayloadHash string
	Event       Event
}

// Outcome is what the ingress answers with, plus what a shadow pass derived.
type Outcome struct {
	// State is the word Python's process() returns: processed, duplicate,
	// stale or unlinked.
	State string
	// Shadow marks an outcome that changed no billing state.
	Shadow bool
	// Derivation is populated on a shadow pass that got far enough to derive
	// anything — nil for a duplicate, which is decided before any derivation.
	Derivation *Derivation
}

// Transitions a subscription row would undergo. Recorded rather than inferred,
// because "insert" and "update" are the difference between a first payment and
// a renewal and the shadow row is the only place that distinction survives.
const (
	TransitionInsert = "insert"
	TransitionUpdate = "update"
	TransitionNone   = "none"
)

// Derivation is what a shadow pass would have written, recorded in
// billing_events.error_summary of the shadow row.
//
// error_summary rather than a new column: the shadow row's own state column
// already carries the state Python's row would have reached, which is the
// comparison that matters, and everything else is detail an operator reads
// while diffing rather than something either stack queries. A migration for
// one JSON blob on one provider's rows, on the surface the plan says to keep
// reversible, would cost both stacks a revision bump to gate on.
type Derivation struct {
	// Marker names the shape so a reader of the column — or a future version
	// of this struct — can tell a derivation from a real error summary.
	Marker string `json:"shadow"`

	EventID   string `json:"event_id"`
	EventType string `json:"event_type"`
	Outcome   string `json:"outcome"`
	// EventState is the state Python's own row would have been finished in. It
	// is also this row's state column; carried here too so a copied-out
	// derivation is self-contained.
	EventState  string `json:"event_state"`
	PayloadHash string `json:"payload_hash"`

	Transition             string `json:"transition"`
	PlanSlug               string `json:"plan_slug"`
	ExternalSubscriptionID string `json:"external_subscription_id"`
	// UserID is who the subscription would have been attributed to. Empty when
	// the derivation could not attribute it, which is the `unlinked` outcome.
	UserID string `json:"user_id,omitempty"`
	Status string `json:"status"`

	ProviderVersion int `json:"provider_version"`
	// CurrentProviderVersion is what the live row already holds — Python's own
	// write, since Python is the stack taking the traffic. This is what makes
	// the version comparison a real comparison rather than a formality.
	CurrentProviderVersion *int `json:"current_provider_version"`

	// The period the subscription row would carry. process() writes no
	// usage_periods row, so this is the whole of the period effect: a window on
	// the subscription, from which quota accounting is derived elsewhere.
	PeriodStart       time.Time `json:"period_start"`
	PeriodEnd         time.Time `json:"period_end"`
	CancelAtPeriodEnd bool      `json:"cancel_at_period_end"`

	// Link is the checkout link the real pass would have consumed, in the state
	// the shadow pass found it. Not consumed: see readLink.
	Link *LinkState `json:"checkout_link,omitempty"`
}

// LinkState is a checkout link as a shadow pass found it.
//
// ConsumedAt is the field that keeps shadow mode readable. Python is the stack
// taking the traffic, so by the time the shadow pass looks, Python has usually
// already consumed the link — and a shadow pass that only reported "no usable
// link" would read as a port bug in the one place a port bug is unaffordable.
// A link consumed at exactly the event's occurred_at is instead positive
// evidence that Python did what this derivation says it would have done.
type LinkState struct {
	UserID     string     `json:"user_id"`
	PlanSlug   string     `json:"plan_slug"`
	ExpiresAt  time.Time  `json:"expires_at"`
	ConsumedAt *time.Time `json:"consumed_at"`
}

// Store is this side's writer of billing_events and subscriptions.
//
// Both entry points are one transaction, as hubla_repository.process is one
// session: the event row, the link consumption and the projection either all
// land or none do. A partial commit here is a payment recorded as handled
// against a subscription that never moved.
type Store struct {
	pool  *pgxpool.Pool
	now   func() time.Time
	newID func() (string, error)
}

func NewStore(pool *pgxpool.Pool) *Store {
	return &Store{
		pool:  pool,
		now:   func() time.Time { return time.Now().UTC() },
		newID: ids.New,
	}
}

// Apply reproduces hubla_repository.process: idempotency on
// (provider, provider_event_id), the version comparison, the checkout-link
// consumption, and the projection written from the event.
//
// Every path commits, including the ones that answer stale and unlinked,
// because Python's session commits on the way out of every return — the whole
// point of those paths is that the event row records the decision so the same
// delivery is never weighed twice.
func (s *Store) Apply(ctx context.Context, receipt Receipt) (Outcome, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return Outcome{}, fmt.Errorf("billing: begin: %w", err)
	}
	defer func() { _ = tx.Rollback(ctx) }()

	eventRowID, opened, err := openEvent(ctx, tx, Provider, receipt)
	if err != nil {
		return Outcome{}, err
	}
	if !opened {
		return Outcome{State: OutcomeDuplicate}, commit(ctx, tx)
	}

	// Locked, not merely read: the version comparison below is made in this
	// process, so two deliveries for one subscription have to be serialised
	// here or the older one can overwrite the newer between the read and the
	// write. The lock is also why a row that does not exist yet races — two
	// first events for one subscription both insert and one loses on the
	// unique constraint, which the provider's retry then resolves.
	current, err := readProjection(ctx, tx, receipt.Event.ExternalSubscriptionID, true)
	if err != nil {
		return Outcome{}, err
	}
	if current != nil && !ShouldApply(&current.ProviderVersion, receipt.Event.ProviderVersion) {
		if err := finishEvent(ctx, tx, eventRowID, StateIgnored, "", s.now()); err != nil {
			return Outcome{}, err
		}
		return Outcome{State: OutcomeStale}, commit(ctx, tx)
	}

	userID := ""
	if current != nil {
		userID = current.UserID
	} else {
		if userID, err = consumeLink(ctx, tx, receipt.Event); err != nil {
			return Outcome{}, err
		}
	}
	if userID == "" {
		if err := finishEvent(ctx, tx, eventRowID, StateFailed, ReasonCheckoutLinkRequired, s.now()); err != nil {
			return Outcome{}, err
		}
		return Outcome{State: OutcomeUnlinked}, commit(ctx, tx)
	}

	if err := s.writeProjection(ctx, tx, current, userID, receipt.Event); err != nil {
		return Outcome{}, err
	}
	if err := finishEvent(ctx, tx, eventRowID, StateProcessed, "", s.now()); err != nil {
		return Outcome{}, err
	}
	return Outcome{State: OutcomeProcessed}, commit(ctx, tx)
}

// Shadow derives what Apply would have done and records it, writing no
// subscription, no usage period and no ledger row.
//
// Two deliberate differences from Apply, both of them about not disturbing the
// stack that is actually serving:
//
//   - the projection is read without `for update`. A shadow pass holding a row
//     lock on hidevideo.subscriptions could block Python's real transaction —
//     shadow mode must be unable to slow down, let alone fail, the thing it is
//     shadowing.
//   - the checkout link is read, never consumed, and its consumed_at is
//     recorded as found. Consuming it would burn the one-time link the real
//     stack still needs.
//
// It reads the live tables rather than a copy, which is what makes the
// comparison worth making: the version it compares against is the version
// Python wrote.
func (s *Store) Shadow(ctx context.Context, receipt Receipt) (Outcome, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return Outcome{}, fmt.Errorf("billing: begin: %w", err)
	}
	defer func() { _ = tx.Rollback(ctx) }()

	eventRowID, opened, err := openEvent(ctx, tx, ShadowProvider, receipt)
	if err != nil {
		return Outcome{}, err
	}
	if !opened {
		// The same delivery has already been derived. Answered the same way
		// Apply answers a duplicate, so the two modes agree on retries.
		return Outcome{State: OutcomeDuplicate, Shadow: true}, commit(ctx, tx)
	}

	current, err := readProjection(ctx, tx, receipt.Event.ExternalSubscriptionID, false)
	if err != nil {
		return Outcome{}, err
	}

	event := receipt.Event
	periodStart, periodEnd := period(event)
	derivation := &Derivation{
		Marker:                 derivationMarker,
		EventID:                event.ID,
		EventType:              event.Type,
		PayloadHash:            receipt.PayloadHash,
		PlanSlug:               event.PlanSlug,
		ExternalSubscriptionID: event.ExternalSubscriptionID,
		Status:                 event.Status,
		ProviderVersion:        event.ProviderVersion,
		PeriodStart:            periodStart,
		PeriodEnd:              periodEnd,
		CancelAtPeriodEnd:      !event.AutoRenew,
	}
	if current != nil {
		derivation.CurrentProviderVersion = &current.ProviderVersion
	}

	switch {
	case current != nil && !ShouldApply(&current.ProviderVersion, event.ProviderVersion):
		derivation.Outcome, derivation.EventState = OutcomeStale, StateIgnored
		derivation.Transition = TransitionNone
		derivation.UserID = current.UserID
	case current != nil:
		derivation.Outcome, derivation.EventState = OutcomeProcessed, StateProcessed
		derivation.Transition = TransitionUpdate
		derivation.UserID = current.UserID
	default:
		link, err := readLink(ctx, tx, event)
		if err != nil {
			return Outcome{}, err
		}
		derivation.Link = link
		if usableLink(link, event) {
			derivation.Outcome, derivation.EventState = OutcomeProcessed, StateProcessed
			derivation.Transition = TransitionInsert
			derivation.UserID = link.UserID
		} else {
			derivation.Outcome, derivation.EventState = OutcomeUnlinked, StateFailed
			derivation.Transition = TransitionNone
		}
	}

	summary, err := json.Marshal(derivation)
	if err != nil {
		return Outcome{}, fmt.Errorf("billing: encode derivation: %w", err)
	}
	if err := finishEvent(ctx, tx, eventRowID, derivation.EventState, string(summary), s.now()); err != nil {
		return Outcome{}, err
	}
	return Outcome{State: derivation.Outcome, Shadow: true, Derivation: derivation},
		commit(ctx, tx)
}

// derivationMarker versions the recorded shape. Bumped only when a field
// changes meaning, so a diff run against rows recorded weeks apart can tell
// which shape it is reading.
const derivationMarker = "v1"

// usableLink is the predicate _consume_link's WHERE clause applies, evaluated
// in Go because the shadow read deliberately does not filter on it — the rows
// it excludes are the ones worth recording.
func usableLink(link *LinkState, event Event) bool {
	return link != nil && link.ConsumedAt == nil &&
		link.PlanSlug == event.PlanSlug && link.ExpiresAt.After(event.OccurredAt)
}

// openEvent inserts the event row, or reports that this delivery has been seen.
//
// ON CONFLICT DO NOTHING on the unique constraint rather than a lookup
// followed by an insert: two concurrent deliveries of one idempotency key both
// pass a lookup, and the loser would then apply a second time.
func openEvent(ctx context.Context, tx pgx.Tx, provider string, receipt Receipt) (int64, bool, error) {
	var id int64
	err := tx.QueryRow(ctx, `
		insert into hidevideo.billing_events
			(provider, provider_event_id, event_type, payload_hash, occurred_at, state)
		values ($1, $2, $3, $4, $5, $6)
		on conflict (provider, provider_event_id) do nothing
		returning id`,
		provider, receipt.ProviderEventID, receipt.Event.Type, receipt.PayloadHash,
		receipt.Event.OccurredAt, StateReceived).Scan(&id)
	if errors.Is(err, pgx.ErrNoRows) {
		return 0, false, nil
	}
	if err != nil {
		return 0, false, fmt.Errorf("billing: open event: %w", err)
	}
	return id, true, nil
}

// finishEvent records how the event was decided. error_summary is nulled when
// empty, as Python's None does, so `error_summary is not null` keeps meaning
// "something went wrong" on Python's rows.
func finishEvent(ctx context.Context, tx pgx.Tx, eventRowID int64, state, summary string, now time.Time) error {
	_, err := tx.Exec(ctx, `
		update hidevideo.billing_events
		   set state = $2, processed_at = $3, error_summary = nullif($4, '')
		 where id = $1`, eventRowID, state, now, summary)
	if err != nil {
		return fmt.Errorf("billing: finish event: %w", err)
	}
	return nil
}

// projection is the subscription row as the decision needs it.
type projection struct {
	ID              string
	UserID          string
	PlanSlug        string
	Status          string
	ProviderVersion int
}

func readProjection(ctx context.Context, tx pgx.Tx, externalID string, lock bool) (*projection, error) {
	query := `
		select id::text, user_id::text, plan_slug, status, provider_version
		  from hidevideo.subscriptions
		 where provider = $1 and external_subscription_id = $2`
	if lock {
		query += ` for update`
	}
	var row projection
	err := tx.QueryRow(ctx, query, Provider, externalID).
		Scan(&row.ID, &row.UserID, &row.PlanSlug, &row.Status, &row.ProviderVersion)
	if errors.Is(err, pgx.ErrNoRows) {
		// No projection yet is not an error: it is the first event for this
		// subscription, and it is what sends the caller to the checkout link.
		return nil, nil
	}
	if err != nil {
		return nil, fmt.Errorf("billing: read subscription: %w", err)
	}
	return &row, nil
}

// consumeLink claims the one-time link a first payment arrived with, returning
// the user it belonged to.
//
// One conditional UPDATE ... RETURNING where Python does a SELECT ... FOR
// UPDATE followed by a guarded UPDATE. The effect is identical — Python's
// UPDATE re-checks consumed_at, which is the whole reason its SELECT cannot
// hand the same link to two events — and as one statement the race cannot be
// lost between them.
//
// occurred_at is used both as the expiry comparison and as the consumption
// timestamp, as Python does: the link's validity is judged against when the
// payment happened, not against when this webhook was delivered, so a retry
// that arrives days later still consumes a link that was valid at the time.
func consumeLink(ctx context.Context, tx pgx.Tx, event Event) (string, error) {
	if event.CheckoutReferenceHash == "" {
		return "", nil
	}
	var userID string
	err := tx.QueryRow(ctx, `
		update hidevideo.billing_checkout_links
		   set consumed_at = $1
		 where token_hash = $2 and plan_slug = $3
		   and consumed_at is null and expires_at > $1
		returning user_id::text`,
		event.OccurredAt, event.CheckoutReferenceHash, event.PlanSlug).Scan(&userID)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", nil
	}
	if err != nil {
		return "", fmt.Errorf("billing: consume checkout link: %w", err)
	}
	return userID, nil
}

// readLink is consumeLink's shadow twin: the link by its token hash alone,
// consumed or not, expired or not.
//
// Deliberately unfiltered. A shadow pass filtering the way _consume_link does
// would find nothing the moment Python consumed the link, and would then
// record `unlinked` for every successful first payment — a diff full of
// differences that are all the shadow's own doing.
func readLink(ctx context.Context, tx pgx.Tx, event Event) (*LinkState, error) {
	if event.CheckoutReferenceHash == "" {
		return nil, nil
	}
	var link LinkState
	err := tx.QueryRow(ctx, `
		select user_id::text, plan_slug, expires_at, consumed_at
		  from hidevideo.billing_checkout_links
		 where token_hash = $1`, event.CheckoutReferenceHash).
		Scan(&link.UserID, &link.PlanSlug, &link.ExpiresAt, &link.ConsumedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, fmt.Errorf("billing: read checkout link: %w", err)
	}
	return &link, nil
}

// period is the window the event describes.
//
// max(credits, 1) days from activation, or from the modification when the
// provider sent no activation. The floor of one day is Python's: a zero-credit
// event would otherwise produce period_end == period_start, which
// ck_subscriptions_period refuses outright.
//
// Added as days rather than as a duration for the same reason timedelta(days=)
// is exact here: these instants carry a fixed offset, so a day is 24 hours and
// no DST boundary can shorten one.
func period(event Event) (time.Time, time.Time) {
	start := event.ActivatedAt
	if start.IsZero() {
		start = event.OccurredAt
	}
	days := event.Credits
	if days < 1 {
		days = 1
	}
	return start, start.AddDate(0, 0, days)
}

// writeProjection is the one write that moves money into entitlement: the
// subscription row the rest of the product reads.
//
// The same values in the same order for the update and the insert, because
// Python builds one dict and uses it for both — including provider and
// external_subscription_id on the update, where they can only be the values it
// matched on. Keeping the two statements symmetrical is what stops a column
// from being added to one and forgotten in the other.
//
// updated_at is left alone, as Python leaves it: the table has no onupdate, so
// the column means "when this row was created" on both stacks, and last_event_at
// is the column that tracks the provider.
func (s *Store) writeProjection(ctx context.Context, tx pgx.Tx, current *projection, userID string, event Event) error {
	periodStart, periodEnd := period(event)

	if current != nil {
		_, err := tx.Exec(ctx, `
			update hidevideo.subscriptions
			   set user_id = $2::uuid, plan_slug = $3, provider = $4,
			       external_subscription_id = $5, external_customer_id = nullif($6, ''),
			       status = $7, current_period_start = $8, current_period_end = $9,
			       cancel_at_period_end = $10, last_event_at = $11, provider_version = $12
			 where id = $1::uuid`,
			current.ID, userID, event.PlanSlug, Provider,
			event.ExternalSubscriptionID, event.ExternalCustomerID,
			event.Status, periodStart, periodEnd,
			!event.AutoRenew, event.OccurredAt, event.ProviderVersion)
		if err != nil {
			return fmt.Errorf("billing: update subscription: %w", err)
		}
		return nil
	}

	id, err := s.newID()
	if err != nil {
		return fmt.Errorf("billing: mint subscription id: %w", err)
	}
	_, err = tx.Exec(ctx, `
		insert into hidevideo.subscriptions
			(id, user_id, plan_slug, provider, external_subscription_id,
			 external_customer_id, status, current_period_start, current_period_end,
			 cancel_at_period_end, last_event_at, provider_version)
		values ($1::uuid, $2::uuid, $3, $4, $5, nullif($6, ''), $7, $8, $9, $10, $11, $12)`,
		id, userID, event.PlanSlug, Provider,
		event.ExternalSubscriptionID, event.ExternalCustomerID,
		event.Status, periodStart, periodEnd,
		!event.AutoRenew, event.OccurredAt, event.ProviderVersion)
	if err != nil {
		return fmt.Errorf("billing: insert subscription: %w", err)
	}
	return nil
}

func commit(ctx context.Context, tx pgx.Tx) error {
	if err := tx.Commit(ctx); err != nil {
		return fmt.Errorf("billing: commit: %w", err)
	}
	return nil
}
