"""Pick the Claude model tier a repository task deserves.

This exists because the repository's owner asked for it: most automated work on
this codebase is mechanical, and paying top-tier rates for a lockfile bump is
money spent on nothing. It is a deliberate, documented cost decision rather
than a default, and it is written so that the decision is always visible - the
router returns the reason it chose, and the CI job prints it.

Three things shape the design:

- **The expensive direction is the safe one.** When the router is unsure, it
  chooses the deeper model. A cheap model missing a bug in the billing webhook
  costs more than the difference in tokens ever saves.
- **Some paths are never cheap.** Money, authentication, the pairing crypto,
  the queue contract and the migrations are where a subtle miss is either
  unrecoverable or invisible until it reaches a user. Those escalate on sight,
  whatever the diff's size.
- **A human always wins.** A label on the pull request overrides everything
  here, in both directions, because the person who opened it knows something
  this file cannot.

Deliberately free of the Anthropic SDK: this is a pure function over a
description of the change, so it can be tested without credentials and without
a network. `tiered_review.py` is the part that makes the call.
"""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass, field
from typing import Iterable, Sequence

# The three tiers, cheapest first. Model ids and prices are Anthropic's
# first-party API rates; keep them together so a price change is one edit and
# the estimate cannot drift from the id it is estimating for.
#
# Haiku 4.5 is not simply a smaller Opus: it has a 200K context window rather
# than 1M, and it rejects the `effort` parameter the newer models take. Both
# facts are encoded here rather than remembered at the call site.
TIERS: dict[str, "Tier"] = {}


@dataclass(frozen=True)
class Tier:
    name: str
    model: str
    input_usd_per_mtok: float
    output_usd_per_mtok: float
    context_tokens: int
    # `effort` is a newer-model parameter. Sending it to a model that does not
    # take it is a 400, so the tier carries whether it may be used at all.
    supports_effort: bool
    # Adaptive thinking, likewise: the older models want an explicit token
    # budget instead, and this router simply does not ask them to think.
    supports_adaptive_thinking: bool
    effort: str | None = None

    def cost_usd(self, input_tokens: int, output_tokens: int) -> float:
        """What a call of this shape costs, before any cache discount."""
        return (
            input_tokens / 1_000_000 * self.input_usd_per_mtok
            + output_tokens / 1_000_000 * self.output_usd_per_mtok
        )


CHEAP = Tier(
    name="cheap",
    model="claude-haiku-4-5",
    input_usd_per_mtok=1.00,
    output_usd_per_mtok=5.00,
    context_tokens=200_000,
    supports_effort=False,
    supports_adaptive_thinking=False,
)

STANDARD = Tier(
    name="standard",
    model="claude-sonnet-5",
    input_usd_per_mtok=2.00,
    output_usd_per_mtok=10.00,
    context_tokens=1_000_000,
    supports_effort=True,
    supports_adaptive_thinking=True,
    effort="high",
)

DEEP = Tier(
    name="deep",
    model="claude-opus-5",
    input_usd_per_mtok=5.00,
    output_usd_per_mtok=25.00,
    context_tokens=1_000_000,
    supports_effort=True,
    supports_adaptive_thinking=True,
    # xhigh is the setting Anthropic recommends for coding and agentic work on
    # this tier, and this tier only runs for the changes that earned it.
    effort="xhigh",
)

TIERS.update({tier.name: tier for tier in (CHEAP, STANDARD, DEEP)})

# Labels a person puts on a pull request to override the router. Named for what
# they mean rather than for the model, so a model change does not orphan them.
LABEL_OVERRIDES = {
    "ai:deep": DEEP,
    "ai:standard": STANDARD,
    "ai:cheap": CHEAP,
}

# The label that turns the review off entirely, for the changes where an
# automated opinion is noise.
SKIP_LABEL = "ai:skip"

# Paths where a missed defect is either unrecoverable or invisible until a user
# finds it. Each one is here for a stated reason, because a list like this rots
# the moment it becomes a habit.
ALWAYS_DEEP = (
    # Money. A wrong charge cannot be re-run.
    "backend/billing/**",
    "backend/api/routes_billing.py",
    "go/internal/billing/**",
    "go/internal/httpapi/billing.go",
    # Authentication and the session it issues. A mistake here is every
    # account, not one.
    "backend/auth/**",
    "go/internal/authcrypto/**",
    "go/internal/authstore/**",
    "go/internal/httpapi/auth.go",
    "go/internal/httpapi/session.go",
    "go/internal/users/**",
    # The desktop pairing crypto, pinned byte for byte against Python and
    # exercised by installed clients in the field.
    "backend/desktop/**",
    "desktop/**",
    "go/internal/desktopauth/**",
    # The schema. A migration that has shipped cannot be edited, only followed
    # by another one.
    "backend/persistence/migrations/**",
    "backend/persistence/models.py",
    # Who may run what, and where. A wrong answer routes a job to a pool that
    # cannot run it, or to one that should not.
    "go/internal/execpolicy/**",
    "engine/environment_policy.py",
    # The queue contract: two languages have to agree, and a divergence shows
    # up as a job nothing claims.
    "go/internal/dispatch/**",
    "go/internal/jobs/**",
    "engine/worker_tasks.py",
    "engine/runpod_handler.py",
)

# Changes that carry no logic. Matching one of these is not enough on its own -
# the change has to be entirely inside them - because a docs commit that also
# touches a handler is a handler change.
MECHANICAL = (
    "**/*.md",
    "**/*.txt",
    "docs/**",
    "**/package-lock.json",
    "**/go.sum",
    "**/*.svg",
    "**/*.png",
    "**/*.pdf",
    ".gitignore",
    ".dockerignore",
)

# Above this many changed lines, a diff is too broad for a mid tier to hold in
# view at once and still say anything specific. Chosen from this repository's
# own history: a normal slice here is a few hundred lines, and the ones that ran
# past a thousand were the ones that hid something.
DEEP_LINE_THRESHOLD = 900
DEEP_FILE_THRESHOLD = 25

# Below this, a change is small enough that the cheap tier can see all of it.
CHEAP_LINE_THRESHOLD = 40


@dataclass
class Change:
    """What the router knows about the change it is pricing."""

    files: Sequence[str] = field(default_factory=tuple)
    lines_changed: int = 0
    labels: Sequence[str] = field(default_factory=tuple)


@dataclass(frozen=True)
class Decision:
    tier: Tier
    reason: str
    skip: bool = False
    # Every rule that fired, in order, so a surprising choice can be traced
    # rather than argued with.
    considered: tuple[str, ...] = ()

    @property
    def model(self) -> str:
        return self.tier.model


def _matches_any(path: str, patterns: Iterable[str]) -> bool:
    """fnmatch, taught that ** should cross directory separators.

    fnmatch treats * as matching separators too, which makes "backend/auth/**"
    match more than it looks like it should. Anchoring on the prefix before the
    wildcard is both stricter and easier to read than a translated regex.
    """
    for pattern in patterns:
        if pattern.endswith("/**"):
            if path == pattern[:-3] or path.startswith(pattern[:-2]):
                return True
        elif pattern.startswith("**/"):
            if fnmatch.fnmatch(path, pattern[3:]) or fnmatch.fnmatch(path, pattern):
                return True
        elif fnmatch.fnmatch(path, pattern):
            return True
    return False


def route(change: Change) -> Decision:
    """Choose a tier for this change, and be able to say why."""
    considered: list[str] = []
    labels = {label.strip().lower() for label in change.labels}

    if SKIP_LABEL in labels:
        return Decision(
            tier=CHEAP,
            reason=f"the {SKIP_LABEL} label is set, so nothing runs",
            skip=True,
            considered=("label:skip",),
        )

    for label, tier in LABEL_OVERRIDES.items():
        if label in labels:
            return Decision(
                tier=tier,
                reason=f"the {label} label overrides the router",
                considered=("label:override",),
            )

    files = [path for path in change.files if path]
    if not files:
        # Nothing to look at. Answering with the cheap tier and a clear reason
        # beats answering with the deep one out of caution, because there is
        # genuinely nothing here to miss.
        return Decision(
            tier=CHEAP,
            reason="no files changed",
            considered=("empty",),
        )

    sensitive = sorted({path for path in files if _matches_any(path, ALWAYS_DEEP)})
    if sensitive:
        considered.append("sensitive-path")
        shown = ", ".join(sensitive[:3])
        if len(sensitive) > 3:
            shown += f" and {len(sensitive) - 3} more"
        return Decision(
            tier=DEEP,
            reason=(
                "touches a path where a missed defect is unrecoverable or "
                f"invisible until a user finds it: {shown}"
            ),
            considered=tuple(considered),
        )

    # Before breadth, deliberately. Size only matters when there is logic to
    # reason about, and the largest diffs this repository produces are the ones
    # with none: a lockfile bump is thousands of lines and nothing to review.
    # Checking breadth first sent exactly that case to the most expensive tier,
    # which is the waste this router exists to prevent.
    if all(_matches_any(path, MECHANICAL) for path in files):
        considered.append("mechanical")
        return Decision(
            tier=CHEAP,
            reason="every changed file is documentation, a lockfile or an asset",
            considered=tuple(considered),
        )

    if change.lines_changed >= DEEP_LINE_THRESHOLD or len(files) >= DEEP_FILE_THRESHOLD:
        considered.append("breadth")
        return Decision(
            tier=DEEP,
            reason=(
                f"{len(files)} files and {change.lines_changed} lines is too broad "
                "for a mid tier to hold in view and still say anything specific"
            ),
            considered=tuple(considered),
        )

    if change.lines_changed <= CHEAP_LINE_THRESHOLD and len(files) <= 3:
        considered.append("small")
        return Decision(
            tier=CHEAP,
            reason=(
                f"{len(files)} file(s) and {change.lines_changed} lines is small "
                "enough for the cheap tier to see all of at once"
            ),
            considered=tuple(considered),
        )

    considered.append("default")
    return Decision(
        tier=STANDARD,
        reason="ordinary code change: the mid tier is the default",
        considered=tuple(considered),
    )


# The most a single review is allowed to read, per tier.
#
# This is the runaway guard, and it is about input rather than output: output is
# already bounded by max_tokens, but a five-thousand-file pull request can pour
# an unbounded amount of input into a request that then costs real money. When
# the diff does not fit, the job says so and reviews nothing, which is a better
# outcome than silently reviewing a truncated third of it and reporting clean.
INPUT_CEILING = {
    CHEAP.name: 120_000,
    STANDARD.name: 300_000,
    DEEP.name: 400_000,
}


def fits(tier: Tier, input_tokens: int) -> bool:
    """Whether a review of this size may run at this tier."""
    ceiling = min(INPUT_CEILING[tier.name], tier.context_tokens)
    return input_tokens <= ceiling


def describe(decision: Decision, input_tokens: int, max_output_tokens: int) -> str:
    """One paragraph a person reading a CI log can act on."""
    tier = decision.tier
    estimate = tier.cost_usd(input_tokens, max_output_tokens)
    lines = [
        f"tier: {tier.name} ({tier.model})",
        f"why: {decision.reason}",
        f"input: {input_tokens:,} tokens (ceiling {min(INPUT_CEILING[tier.name], tier.context_tokens):,})",
        f"worst-case cost: ${estimate:.4f} at {max_output_tokens:,} output tokens",
    ]
    if decision.considered:
        lines.append(f"rules: {', '.join(decision.considered)}")
    return "\n".join(lines)
