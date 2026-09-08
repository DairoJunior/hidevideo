"""Run one Claude review of a diff, at the tier the router chose.

The token saving here comes from three places, and only one of them is the
model choice:

1. **The tier.** `model_router.py` decides it, and the reason is printed so a
   surprising choice can be traced rather than argued with.
2. **Prompt caching.** The conventions brief below is long, identical on every
   run, and sits in front of the diff behind a cache breakpoint. On the second
   and later runs of the day it is read at roughly a tenth of the input price
   instead of being paid for in full. That is why the brief is a frozen
   constant and not built from anything that varies - a timestamp, a commit sha
   or a file listing anywhere in the prefix invalidates the whole cache and the
   saving silently disappears.
3. **Refusing to read too much.** The input is counted before the call, and a
   diff that does not fit is reported as not reviewed. Truncating it and
   reporting clean would be worse than not running: nobody checks whether a
   green review actually looked at their code.

Deliberately one request, not an agent loop. A diff review is a single
classification-and-report task; an agentic harness here would multiply the cost
for no gain, which is the opposite of the point.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from model_router import Change, describe, fits, route  # noqa: E402

# Everything above the diff, frozen. Any edit to this string is a cache miss for
# every run afterwards, which is the correct trade - it just should not happen
# by accident, so it lives as one constant rather than being assembled.
CONVENTIONS = """
You are reviewing a change to HideVideo, a Brazilian adversarial video and image
perturbation service. Its architecture, which the review has to respect:

- A Go control plane (go/) is the only writer of job state in Postgres. It
  dispatches work and never processes it.
- Python/PyTorch workers (engine/) run on a serverless GPU platform. They hold NO
  database credentials, by design: a scale-to-zero fleet opening connections
  would exhaust the pool. A worker that needs to look something up is a bug -
  what it needs must travel in the task payload.
- A Next.js static export (webapp/) is the client. It is served under a strict
  Content-Security-Policy with no unsafe-inline, and a build-time gate refuses a
  bundle containing any real model or technique name. The server describes every
  form; the client never hardcodes a field label.
- A FastAPI monolith (backend/) still owns the surfaces that have not been
  rebuilt. Both stacks read and write the same rows during the cutover, so a
  state transition one stack allows and the other does not is an object that
  gets stuck forever.
- Alembic owns the schema. A migration that has shipped is never edited, only
  followed.

What this repository considers a defect, in order of how much it matters:

1. A state transition that is not guarded in the WHERE clause, so a retried
   callback writes twice. Every worker callback can arrive more than once.
2. Anything that deletes an object the database still points at, or points the
   database at an object that does not exist. The row is the record of what
   exists.
3. A refusal that reveals something: an id that becomes enumerable because
   missing and not-yours answer differently, a model name in an error, a stack
   trace reaching a user.
4. Money and authentication logic that diverges between the Go and Python
   implementations of the same thing.
5. A GET that starts billable work.
6. A comment that no longer describes the code beneath it.

What this repository does NOT want reported: style preferences, naming
suggestions, "consider adding", missing features, or anything you cannot point
at a concrete failing input for.

Report each finding as: the file and line, one sentence stating the defect, and
the concrete sequence of inputs that produces the wrong outcome. If you find
nothing, say so plainly in one line - a clean review is a useful result and
padding it out is not.
""".strip()


def changed_files(base: str, head: str) -> list[str]:
    out = subprocess.run(
        ["git", "diff", "--name-only", f"{base}...{head}"],
        capture_output=True, text=True, check=True,
    )
    return [line for line in out.stdout.splitlines() if line.strip()]


def diff_text(base: str, head: str) -> str:
    out = subprocess.run(
        # No color, and a generous but finite context: three lines is too little
        # to judge a guard clause by, and unlimited context turns a small change
        # into a whole-file read.
        ["git", "diff", "--unified=8", "--no-color", f"{base}...{head}"],
        capture_output=True, text=True, check=True,
    )
    return out.stdout


def diff_lines(base: str, head: str) -> int:
    out = subprocess.run(
        ["git", "diff", "--shortstat", f"{base}...{head}"],
        capture_output=True, text=True, check=True,
    )
    total = 0
    for token, label in zip(out.stdout.split(), out.stdout.split()[1:]):
        if label.startswith("insertion") or label.startswith("deletion"):
            total += int(token)
    return total


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default=os.environ.get("REVIEW_BASE", "origin/main"))
    parser.add_argument("--head", default=os.environ.get("REVIEW_HEAD", "HEAD"))
    parser.add_argument(
        "--labels", default=os.environ.get("REVIEW_LABELS", ""),
        help="Comma-separated pull request labels, for the human override",
    )
    parser.add_argument(
        "--max-output-tokens", type=int, default=8_000,
        help="Ceiling on the review itself. A review longer than this is not a review.",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Route and count tokens, print the decision, make no API call",
    )
    args = parser.parse_args()

    files = changed_files(args.base, args.head)
    change = Change(
        files=files,
        lines_changed=diff_lines(args.base, args.head),
        labels=[label for label in args.labels.split(",") if label.strip()],
    )
    decision = route(change)

    if decision.skip:
        print(f"skipped: {decision.reason}")
        return 0

    diff = diff_text(args.base, args.head)
    if not diff.strip():
        print("skipped: the diff is empty")
        return 0

    # No credential means no review, and saying so is the whole point. The SDK
    # raises a TypeError out of the first request when it cannot resolve an
    # authentication method, which in a workflow log is eleven frames of
    # traceback that read like a bug in this script. The step is advisory
    # (`continue-on-error`), so the job stays green either way — but a reader
    # deserves to be told the secret is missing rather than left to work it out
    # from `_validate_headers`.
    #
    # Env vars only, because that is what a runner has: the SDK also accepts an
    # `ant auth login` profile on disk and Workload Identity Federation, and
    # neither is a thing a GitHub runner arrives with.
    if not any(
        os.environ.get(name)
        for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_FEDERATION_RULE_ID")
    ):
        print(
            "skipped: no Anthropic credential in the environment. "
            "Set the ANTHROPIC_API_KEY repository secret to enable the review; "
            "the routing above is what it would have cost."
        )
        return 0

    # Imported here rather than at module scope so --dry-run works on a machine
    # with no SDK installed, which is what makes the router testable in CI
    # without credentials.
    import anthropic

    client = anthropic.Anthropic()
    tier = decision.tier

    system = [
        {
            "type": "text",
            "text": CONVENTIONS,
            # The breakpoint sits after the frozen brief and before the diff, so
            # the part that never changes is the part that gets cached.
            "cache_control": {"type": "ephemeral"},
        }
    ]
    messages = [{"role": "user", "content": f"Review this diff.\n\n{diff}"}]

    counted = client.messages.count_tokens(
        model=tier.model, system=system, messages=messages
    )
    input_tokens = counted.input_tokens

    print(describe(decision, input_tokens, args.max_output_tokens))

    if not fits(tier, input_tokens):
        # Loud, and a non-zero exit: a review that did not happen must not look
        # like a review that found nothing.
        print(
            f"\nNOT REVIEWED: {input_tokens:,} input tokens exceeds the ceiling for the "
            f"{tier.name} tier. Split the change, or set an ai:* label deliberately.",
            file=sys.stderr,
        )
        return 2

    if args.dry_run:
        return 0

    request: dict = {
        "model": tier.model,
        "max_tokens": args.max_output_tokens,
        "system": system,
        "messages": messages,
    }
    if tier.supports_adaptive_thinking:
        request["thinking"] = {"type": "adaptive"}
    if tier.supports_effort and tier.effort:
        request["output_config"] = {"effort": tier.effort}

    # Streamed because the deep tier can think for a while on a large diff, and a
    # non-streaming request that runs past the SDK's timeout costs the tokens
    # and returns nothing.
    with client.messages.stream(**request) as stream:
        response = stream.get_final_message()

    if response.stop_reason == "refusal":
        detail = getattr(response, "stop_details", None)
        print(
            f"\nNOT REVIEWED: the model declined ({getattr(detail, 'category', 'unknown')}).",
            file=sys.stderr,
        )
        return 2

    review = "\n".join(block.text for block in response.content if block.type == "text")
    print("\n" + "-" * 72 + "\n")
    print(review.strip() or "(the model returned nothing)")

    usage = response.usage
    cached = getattr(usage, "cache_read_input_tokens", 0) or 0
    written = getattr(usage, "cache_creation_input_tokens", 0) or 0
    # Reported every run on purpose. If `cached` stays at zero across runs, the
    # brief above has picked up something that varies and the saving is gone -
    # and that failure is otherwise completely silent.
    print(
        f"\nusage: {usage.input_tokens:,} uncached in, {cached:,} cache read, "
        f"{written:,} cache write, {usage.output_tokens:,} out "
        f"| about ${tier.cost_usd(usage.input_tokens, usage.output_tokens):.4f}"
    )

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(f"### Claude review - {tier.name} tier\n\n")
            handle.write(f"`{tier.model}` - {decision.reason}\n\n")
            handle.write(f"{review.strip()}\n")

    if os.environ.get("REVIEW_JSON"):
        Path(os.environ["REVIEW_JSON"]).write_text(
            json.dumps(
                {
                    "tier": tier.name,
                    "model": tier.model,
                    "reason": decision.reason,
                    "input_tokens": usage.input_tokens,
                    "cache_read_tokens": cached,
                    "output_tokens": usage.output_tokens,
                    "review": review,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
