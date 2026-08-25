"""The Hubla webhook, ported to Go in shadow mode: what must not drift.

Both stacks parse the same payloads against the same token and, while the
cutover lasts, write into the same tables — Python for real, Go deriving beside
it. A vocabulary that drifts is not a test failure anywhere else in either
suite: the Go port would simply refuse an event Python accepts, or record a
plan Python does not have, and the first evidence would be a wrong entitlement.

So this reads the Go source and compares it to the Python constants, the way
tests/test_media_tasks_migration.py does for media_tasks. What is pinned is
only what has to agree: the accepted event types, the plan mapping, the states
the two write, and the status codes — a webhook provider retries on anything
that is not a 2xx, so a status that drifts is either a retry storm or a
silently dropped payment.
"""

import importlib
import pathlib
import re
import unittest

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_GO_HUBLA = _ROOT / "go" / "internal" / "billing" / "hubla.go"
_GO_STORE = _ROOT / "go" / "internal" / "billing" / "store.go"
_GO_ROUTE = _ROOT / "go" / "internal" / "httpapi" / "billing.go"
_GO_CONFIG = _ROOT / "go" / "internal" / "config" / "config.go"
_PY_ROUTE = _ROOT / "backend" / "api" / "routes_billing.py"
_PY_REPOSITORY = _ROOT / "backend" / "billing" / "hubla_repository.py"

# The Go status names that appear in the ported route, and what they mean on
# the wire. Written out rather than resolved, because the point is to compare
# numbers with Python's literals.
_GO_STATUS_CODES = {
    "http.StatusOK": 200,
    "http.StatusBadRequest": 400,
    "http.StatusUnauthorized": 401,
    "http.StatusRequestEntityTooLarge": 413,
    "http.StatusInternalServerError": 500,
}


def _go_source(path):
    return path.read_text(encoding="utf-8")


class GoPortIsPresentTests(unittest.TestCase):
    """Every other test here is meaningful only if the port exists."""

    def setUp(self):
        for path in (_GO_HUBLA, _GO_STORE, _GO_ROUTE):
            if not path.exists():
                self.skipTest("the Go billing port is not present in this checkout")

    def test_the_route_is_the_same_path_python_serves(self):
        # The edge routes by path. A Go route on a different path would be
        # unreachable when the URL is flipped, and the flip is the one moment
        # nobody wants to discover a typo.
        self.assertIn('"POST /api/billing/hubla/webhook"', _go_source(_GO_ROUTE))
        self.assertIn('"/api/billing/hubla/webhook"', _go_source(_PY_ROUTE))


class EventVocabularyTests(unittest.TestCase):
    def setUp(self):
        if not _GO_HUBLA.exists():
            self.skipTest("the Go billing port is not present in this checkout")
        self.source = _go_source(_GO_HUBLA)
        self.hubla = importlib.import_module("backend.billing.hubla")

    def test_go_admits_exactly_the_events_python_admits(self):
        # An event type only one stack accepts is a subscription only one stack
        # moves. In shadow mode that reads as a diff; after the flip it is a
        # customer whose cancellation never landed.
        declared = set(re.findall(r'Event\w+\s+=\s+"(subscription\.[a-z_]+)"', self.source))
        self.assertEqual(declared, set(self.hubla.SUPPORTED_EVENTS))

    def test_the_body_ceiling_and_the_idempotency_ceiling_agree(self):
        # Python refuses an oversize body twice — on the declared length and on
        # the bytes — and the Go route reproduces both. A larger ceiling on one
        # side would accept a payload the other refuses with a 413.
        self.assertIn(
            f"const MaxWebhookBytes = {self.hubla.MAX_WEBHOOK_BYTES // 1024} * 1024",
            self.source,
        )
        # The key is what idempotency is keyed on and it reaches a bounded
        # column; 128 is the length authenticate_webhook enforces.
        self.assertIn("const MaxIdempotencyKeyBytes = 128", self.source)
        self.assertIn("len(idempotency_key) > 128", _go_source(_ROOT / "backend" / "billing" / "hubla.py"))

    def test_the_checkout_reference_shape_is_identical(self):
        # The reference is hashed and compared against
        # billing_checkout_links.token_hash. A different accepted shape on one
        # side means a link one stack can consume and the other cannot.
        source = _go_source(_ROOT / "backend" / "billing" / "hubla.py")
        alphabet = re.search(r'character not in "([^"]+)"', source).group(1)
        self.assertIn(f'checkoutReferenceAlphabet = "{alphabet}"', self.source)
        self.assertIn("checkoutReferenceLength   = 43", self.source)
        self.assertIn("len(reference) != 43", source)


class PlanMappingTests(unittest.TestCase):
    def setUp(self):
        if not _GO_CONFIG.exists():
            self.skipTest("the Go control plane is not present in this checkout")
        self.source = _go_source(_GO_CONFIG)
        self.catalog = importlib.import_module("backend.billing.catalog")

    def test_the_same_variables_map_to_the_same_plan_slugs(self):
        # The product ids are per-deployment and live in the environment; the
        # variable names and the slugs are code, and both stacks read the same
        # three variables out of the same process environment. A slug Go invents
        # would fail the plan_slug foreign key; a variable it reads under
        # another name would leave that plan's payments unmapped.
        mapping = dict(
            re.findall(r'"(HUBLA_PRODUCT_[A-Z]+)":\s+"([a-z]+)"', self.source)
        )
        self.assertEqual(
            mapping,
            {
                "HUBLA_PRODUCT_ESSENTIAL": "essential",
                "HUBLA_PRODUCT_PROFESSIONAL": "professional",
                "HUBLA_PRODUCT_SCALE": "scale",
            },
        )
        self.assertEqual(set(mapping.values()), set(self.catalog.PLANS))

        python_source = _go_source(_ROOT / "backend" / "billing" / "hubla.py")
        for variable in mapping:
            self.assertIn(f'os.environ.get("{variable}"', python_source)

    def test_the_token_floor_is_the_same_thirty_two_characters(self):
        # The only thing between a stranger and a subscription write. Counted
        # in runes on the Go side because Python counts characters.
        self.assertIn("const hublaTokenMinRunes = 32", self.source)
        self.assertIn("len(token) < 32", _go_source(_ROOT / "backend" / "billing" / "hubla.py"))

    def test_shadow_mode_is_the_default_and_takes_a_deliberate_zero_to_leave(self):
        # This is the whole safety property of the port: the flag has to be off
        # only when someone typed "0". Any other reading — defaulting to apply,
        # or enabling on "1" — would let a deployment start writing billing
        # state because a variable was absent or misspelled.
        self.assertIn('Shadow: get("HIDEVIDEO_BILLING_SHADOW") != "0"', self.source)


class ProjectionVocabularyTests(unittest.TestCase):
    def setUp(self):
        for path in (_GO_HUBLA, _GO_STORE):
            if not path.exists():
                self.skipTest("the Go billing port is not present in this checkout")
        self.models = importlib.import_module("backend.persistence.models")

    def _constraint(self, table, name):
        for constraint in getattr(self.models, table).constraints:
            if constraint.name == name:
                return str(constraint.sqltext)
        raise AssertionError(f"{table} has no constraint {name}")

    def test_go_writes_only_the_statuses_the_check_constraint_admits(self):
        # Go derives the status from the event type, so the CHECK constraint is
        # the only thing standing between a provider's vocabulary and the
        # entitlement policy. A status Go writes and the constraint refuses
        # fails the whole transaction, which the provider sees as a 500 and
        # retries forever.
        admitted = set(re.findall(r"'([a-z]+)'", self._constraint("subscriptions", "ck_subscriptions_status")))
        declared = set(re.findall(r'Status\w+\s+=\s+"([a-z]+)"', _go_source(_GO_HUBLA)))
        self.assertEqual(declared, admitted)

    def test_go_writes_only_the_event_states_the_check_constraint_admits(self):
        # The shadow row's state column is the diff: it carries the state
        # Python's own row would have reached. That comparison is only possible
        # while both stacks use the same four words.
        admitted = set(re.findall(r"'([a-z]+)'", self._constraint("billing_events", "ck_billing_events_state")))
        declared = set(re.findall(r'State\w+\s+=\s+"([a-z]+)"', _go_source(_GO_STORE)))
        self.assertEqual(declared, admitted)

    def test_the_outcome_words_are_the_ones_python_answers_with(self):
        # These are the response body. A word only one stack uses would make
        # the shadow diff unreadable at exactly the rows worth reading.
        python_states = set(
            re.findall(r'return\s+\{"state":\s+"([a-z]+)"\}', _go_source(_PY_REPOSITORY))
        )
        declared = set(re.findall(r'Outcome\w+\s+=\s+"([a-z]+)"', _go_source(_GO_STORE)))
        self.assertEqual(declared, python_states)
        self.assertEqual(python_states, {"processed", "duplicate", "stale", "unlinked"})

    def test_the_shadow_rows_live_beside_pythons_without_colliding(self):
        # No migration: the shadow derivation goes into billing_events under its
        # own provider. That works only because the uniqueness is on
        # (provider, provider_event_id) and the provider column carries no CHECK
        # constraint — and only while the name fits the column.
        source = _go_source(_GO_STORE)
        provider = re.search(r'const Provider = "([a-z-]+)"', source).group(1)
        shadow = re.search(r'const ShadowProvider = "([a-z-]+)"', source).group(1)
        self.assertEqual(provider, "hubla")
        self.assertNotEqual(shadow, provider)

        constraint_names = {
            constraint.name for constraint in self.models.billing_events.constraints
        }
        self.assertIn("uq_billing_events_provider_event", constraint_names)
        self.assertNotIn("ck_billing_events_provider", constraint_names)
        self.assertLessEqual(len(shadow), self.models.billing_events.c.provider.type.length)

        # And only because the shadow pass writes nothing else. A subscription,
        # a usage period or a ledger row would be a real billing effect from a
        # port nobody has diffed yet.
        derivation = source.split("func (s *Store) Shadow(")[1].split("\nfunc ")[0]
        for table in ("hidevideo.subscriptions", "hidevideo.usage_periods", "hidevideo.usage_ledger"):
            self.assertNotIn(f"insert into {table}", derivation)
            self.assertNotIn(f"update {table}", derivation)


class StatusCodeTests(unittest.TestCase):
    """A provider retries anything that is not a 2xx. These are the contract."""

    def setUp(self):
        if not _GO_ROUTE.exists():
            self.skipTest("the Go billing port is not present in this checkout")
        self.go = _go_source(_GO_ROUTE)
        self.python = _go_source(_PY_ROUTE)

    def _go_details(self):
        details = {}
        for status, detail in re.findall(r'writeDetail\(w,\s+([\w.]+),\s+"([^"]+)"\)', self.go):
            details.setdefault(detail, set()).add(_GO_STATUS_CODES.get(status, status))
        return details

    def test_the_refusals_carry_the_same_message_and_the_same_status(self):
        details = self._go_details()
        # Python's own literals, so a message reworded on one side is caught.
        self.assertIn('detail="Payload too large"', self.python)
        self.assertIn('detail="Invalid content length"', self.python)
        self.assertIn('detail="Invalid webhook"', self.python)

        self.assertEqual(details["Payload too large"], {413})
        self.assertEqual(details["Invalid content length"], {400})

    def test_only_a_failed_authentication_is_a_401(self):
        # Answering a parse refusal with a 401 would tell a prober its token
        # was accepted; answering a bad token with a 400 would tell it the
        # opposite. Python decides this on one line and so does Go.
        self.assertIn(
            'status = 401 if reason == "invalid_authentication" else 400',
            self.python,
        )
        self.assertIn("status := http.StatusBadRequest", self.go)
        self.assertIn("reason == billing.ReasonInvalidAuthentication", self.go)
        self.assertIn("status = http.StatusUnauthorized", self.go)

    def test_a_recorded_event_is_a_200_and_a_failed_write_is_a_500(self):
        # Python answers 200 for every state process() returns, including the
        # ones that changed nothing, and lets an exception become a 500 the
        # provider will retry. Both halves matter: a 500 on a decided event is
        # a retry storm, and a 200 on a failed write is a lost payment.
        self.assertIn("writeJSON(w, http.StatusOK, hublaResponse{", self.go)
        self.assertIn("http.StatusInternalServerError", self.go)


if __name__ == "__main__":
    unittest.main()
