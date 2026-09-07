"""The cost router's decisions, which are the whole point of it being a pure function.

Every test here is a statement about money or about risk. The router exists so
that mechanical work does not pay top-tier rates, and it is only safe to have if
the cases where cheapness would be dangerous are pinned down - which is what
most of this file is.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "ci"))

from model_router import (  # noqa: E402
    CHEAP,
    DEEP,
    STANDARD,
    Change,
    Decision,
    INPUT_CEILING,
    SKIP_LABEL,
    describe,
    fits,
    route,
)


class SensitivePathTests(unittest.TestCase):
    """The escalations that make the whole scheme defensible."""

    def test_billing_always_gets_the_deep_tier(self):
        # A wrong charge cannot be re-run, so this one is not negotiable by size.
        for path in (
            "backend/billing/hubla.py",
            "go/internal/billing/hubla.go",
            "backend/api/routes_billing.py",
        ):
            decision = route(Change(files=[path], lines_changed=1))
            self.assertIs(decision.tier, DEEP, path)

    def test_auth_and_crypto_always_get_the_deep_tier(self):
        for path in (
            "backend/auth/security.py",
            "go/internal/authcrypto/jwt.go",
            "go/internal/httpapi/session.go",
            "go/internal/desktopauth/repository.go",
        ):
            decision = route(Change(files=[path], lines_changed=2))
            self.assertIs(decision.tier, DEEP, path)

    def test_a_migration_always_gets_the_deep_tier(self):
        # A shipped migration is never edited, only followed, so the review is
        # the last point at which it can be wrong cheaply.
        decision = route(Change(
            files=["backend/persistence/migrations/versions/0012_whatever.py"],
            lines_changed=12,
        ))
        self.assertIs(decision.tier, DEEP)

    def test_the_queue_contract_always_gets_the_deep_tier(self):
        # Two languages have to agree here; a divergence is a job nothing claims.
        for path in ("go/internal/dispatch/dispatch.go", "engine/runpod_handler.py",
                     "go/internal/jobs/create.go"):
            self.assertIs(route(Change(files=[path], lines_changed=3)).tier, DEEP, path)

    def test_one_sensitive_file_escalates_the_whole_change(self):
        # The dangerous file does not get cheaper by being reviewed alongside a
        # README.
        decision = route(Change(
            files=["README.md", "backend/auth/security.py"],
            lines_changed=6,
        ))
        self.assertIs(decision.tier, DEEP)

    def test_the_reason_names_the_file_that_caused_it(self):
        decision = route(Change(files=["backend/billing/hubla.py"], lines_changed=1))
        self.assertIn("backend/billing/hubla.py", decision.reason)


class MechanicalTests(unittest.TestCase):
    def test_documentation_only_gets_the_cheap_tier(self):
        decision = route(Change(
            files=["docs/plans/rebuild-spa-go-beam.md", "README.md"],
            lines_changed=400,
        ))
        self.assertIs(decision.tier, CHEAP)

    def test_a_lockfile_bump_gets_the_cheap_tier(self):
        decision = route(Change(
            files=["webapp/package-lock.json", "go/go.sum"],
            lines_changed=2_000,
        ))
        self.assertIs(decision.tier, CHEAP)

    def test_docs_plus_one_handler_is_not_mechanical(self):
        # The handler is the change; the docs came along with it.
        decision = route(Change(
            files=["docs/thing.md", "go/internal/httpapi/runtime.go"],
            lines_changed=120,
        ))
        self.assertIs(decision.tier, STANDARD)


class BreadthTests(unittest.TestCase):
    def test_a_very_wide_diff_escalates(self):
        decision = route(Change(
            files=[f"webapp/src/components/c{i}.tsx" for i in range(30)],
            lines_changed=300,
        ))
        self.assertIs(decision.tier, DEEP)

    def test_a_very_long_diff_escalates(self):
        decision = route(Change(
            files=["webapp/src/lib/api.ts"],
            lines_changed=1_500,
        ))
        self.assertIs(decision.tier, DEEP)

    def test_a_tiny_change_gets_the_cheap_tier(self):
        decision = route(Change(files=["webapp/src/lib/upload.ts"], lines_changed=6))
        self.assertIs(decision.tier, CHEAP)

    def test_an_ordinary_change_gets_the_middle_tier(self):
        decision = route(Change(
            files=["webapp/src/app/job/page.tsx", "webapp/src/lib/progress.ts"],
            lines_changed=180,
        ))
        self.assertIs(decision.tier, STANDARD)


class OverrideTests(unittest.TestCase):
    """A person always wins, because they know something the router cannot."""

    def test_a_label_beats_a_sensitive_path(self):
        decision = route(Change(
            files=["backend/billing/hubla.py"],
            lines_changed=1,
            labels=["ai:cheap"],
        ))
        self.assertIs(decision.tier, CHEAP)
        self.assertIn("overrides", decision.reason)

    def test_a_label_beats_the_mechanical_rule(self):
        decision = route(Change(files=["README.md"], lines_changed=3, labels=["ai:deep"]))
        self.assertIs(decision.tier, DEEP)

    def test_the_skip_label_stops_everything(self):
        decision = route(Change(files=["backend/billing/hubla.py"], labels=[SKIP_LABEL]))
        self.assertTrue(decision.skip)

    def test_labels_are_matched_case_insensitively_and_trimmed(self):
        decision = route(Change(files=["README.md"], labels=["  AI:Deep "]))
        self.assertIs(decision.tier, DEEP)

    def test_an_unrelated_label_changes_nothing(self):
        decision = route(Change(files=["README.md"], lines_changed=3, labels=["bug"]))
        self.assertIs(decision.tier, CHEAP)


class CeilingTests(unittest.TestCase):
    """The runaway guard. Output is bounded by max_tokens; input is not."""

    def test_a_diff_that_does_not_fit_is_refused_rather_than_truncated(self):
        # Reviewing a third of a change and reporting clean is worse than not
        # running: nobody checks whether a green review looked at their code.
        self.assertFalse(fits(CHEAP, INPUT_CEILING[CHEAP.name] + 1))
        self.assertFalse(fits(DEEP, INPUT_CEILING[DEEP.name] + 1))

    def test_the_cheap_tier_ceiling_respects_its_smaller_context_window(self):
        # Haiku's window is 200K, not 1M. A ceiling above the window would be a
        # request that fails rather than one that is refused clearly.
        self.assertLessEqual(INPUT_CEILING[CHEAP.name], CHEAP.context_tokens)

    def test_every_tier_has_a_ceiling(self):
        for tier in (CHEAP, STANDARD, DEEP):
            self.assertIn(tier.name, INPUT_CEILING)


class TierShapeTests(unittest.TestCase):
    """Facts about the models that a call site must not have to remember."""

    def test_the_cheap_tier_does_not_claim_to_support_effort(self):
        # Sending `effort` to Haiku 4.5 is a 400. Encoding it on the tier is
        # what stops that being rediscovered at the call site.
        self.assertFalse(CHEAP.supports_effort)
        self.assertFalse(CHEAP.supports_adaptive_thinking)

    def test_the_deeper_tiers_do(self):
        for tier in (STANDARD, DEEP):
            self.assertTrue(tier.supports_effort)
            self.assertTrue(tier.supports_adaptive_thinking)
            self.assertIsNotNone(tier.effort)

    def test_the_tiers_are_ordered_by_price(self):
        self.assertLess(CHEAP.input_usd_per_mtok, STANDARD.input_usd_per_mtok)
        self.assertLess(STANDARD.input_usd_per_mtok, DEEP.input_usd_per_mtok)
        self.assertLess(CHEAP.output_usd_per_mtok, STANDARD.output_usd_per_mtok)
        self.assertLess(STANDARD.output_usd_per_mtok, DEEP.output_usd_per_mtok)

    def test_the_cost_estimate_is_the_published_arithmetic(self):
        # One million in, one million out, at Opus rates.
        self.assertAlmostEqual(DEEP.cost_usd(1_000_000, 1_000_000), 30.00, places=6)
        self.assertAlmostEqual(CHEAP.cost_usd(1_000_000, 1_000_000), 6.00, places=6)


class DescribeTests(unittest.TestCase):
    def test_the_description_names_the_model_and_the_reason(self):
        decision = route(Change(files=["backend/auth/security.py"], lines_changed=4))
        text = describe(decision, 12_345, 8_000)
        self.assertIn(decision.tier.model, text)
        self.assertIn(decision.reason, text)
        self.assertIn("worst-case cost", text)


class EmptyChangeTests(unittest.TestCase):
    def test_no_files_is_cheap_and_says_so(self):
        decision = route(Change())
        self.assertIs(decision.tier, CHEAP)
        self.assertIn("no files", decision.reason)
        self.assertIsInstance(decision, Decision)


if __name__ == "__main__":
    unittest.main()
