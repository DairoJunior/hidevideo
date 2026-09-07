"""When a job has stopped moving, said the same way in three languages.

The set of states a progress watcher closes on exists three times: Python's
WebSocket loop breaks on it, the Go control plane's `Snapshot.Terminal` decides
whether the SSE and WebSocket streams close, and the SPA's `isTerminal` decides
whether the screen stops waiting. All three are hand-written lists of the same
strings.

They disagreed. `blocked` — the state HV5's content screening produces and
migration 0009 added — was in Python's list and in neither of the others, so a
refused job closed correctly for a client on the legacy page and hung at
whatever percentage it stopped at for a client on the SPA. Nothing failed; the
job was simply never reported as finished, which is the worst shape a bug can
have: the row is right, the API is right, and the screen waits forever.

Three copies of one list is a thing this repository does deliberately in a few
places — the edge's route allowlist is another — and the rule there is the same
as here: the copies are allowed, and a test compares them.
"""

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PYTHON_LOOP = REPO_ROOT / "backend" / "api" / "websocket_progress.py"
GO_SNAPSHOT = REPO_ROOT / "go" / "internal" / "jobs" / "snapshot.go"
SPA_PROGRESS = REPO_ROOT / "webapp" / "src" / "lib" / "progress.ts"


def _python_break_states() -> set:
    """The tuple the loop breaks on.

    Read from the `break` rather than from the earlier membership test on the
    same line numbers: that one decides whether to *emit* a frame, and emitting
    is not stopping.
    """
    source = PYTHON_LOOP.read_text(encoding="utf-8")
    lines = source.splitlines()
    for index, line in enumerate(lines):
        if re.search(r"status\s+in\s+\(", line) and "break" in "\n".join(lines[index : index + 3]):
            return set(re.findall(r'"([a-z_]+)"', line))
    raise AssertionError(
        f"{PYTHON_LOOP.name} no longer breaks on a `status in (...)` tuple; "
        "this comparison has to be re-pointed rather than deleted"
    )


def _go_terminal_states() -> set:
    """The states `Snapshot.Terminal` returns true for."""
    source = GO_SNAPSHOT.read_text(encoding="utf-8")
    body = re.search(
        r"func \(s Snapshot\) Terminal\(\) bool \{(.*?)\n\}", source, re.DOTALL
    )
    if body is None:
        raise AssertionError("go/internal/jobs/snapshot.go no longer defines Snapshot.Terminal")
    return set(re.findall(r's\.State == "([a-z_]+)"', body.group(1)))


def _spa_terminal_states() -> set:
    """The states `isTerminal` returns true for."""
    source = SPA_PROGRESS.read_text(encoding="utf-8")
    body = re.search(
        r"export function isTerminal\(status: JobState\): boolean \{(.*?)\n\}", source, re.DOTALL
    )
    if body is None:
        raise AssertionError("webapp/src/lib/progress.ts no longer defines isTerminal")
    return set(re.findall(r'status === "([a-z_]+)"', body.group(1)))


class TerminalStateAgreementTests(unittest.TestCase):
    def test_all_three_stacks_stop_on_the_same_states(self):
        python = _python_break_states()
        self.assertTrue(python, "read no states out of the Python loop")
        self.assertEqual(
            _go_terminal_states(), python,
            "the Go streams close on a different set than Python's loop breaks on",
        )
        self.assertEqual(
            _spa_terminal_states(), python,
            "the SPA stops waiting on a different set than the API closes on",
        )

    def test_the_refused_state_is_one_of_them(self):
        # Named explicitly, because it is the one that was missing and the one
        # with no error attached: a user is owed the difference between "this
        # failed, try again" and "this will not be processed".
        self.assertIn("blocked", _python_break_states())
        self.assertIn("blocked", _go_terminal_states())
        self.assertIn("blocked", _spa_terminal_states())

    def test_the_spa_can_describe_every_state_it_stops_on(self):
        """A terminal state the JobState union does not list is a frame the
        client receives, cannot type, and renders as nothing."""
        union = re.search(
            r"export type JobState =(.*?);", SPA_PROGRESS.read_text(encoding="utf-8"), re.DOTALL
        )
        self.assertIsNotNone(union, "webapp/src/lib/progress.ts no longer declares JobState")
        declared = set(re.findall(r'"([a-z_]+)"', union.group(1)))
        self.assertLessEqual(
            _spa_terminal_states(), declared,
            "isTerminal names a state JobState does not declare",
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
