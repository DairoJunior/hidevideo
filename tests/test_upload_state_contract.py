"""What the two upload state columns have to keep meaning, in both stacks.

``uploads`` carries ``state`` and ``multipart_state``, and the bug this file
exists to prevent was them describing the same thing badly. Completing a
multipart upload wrote ``multipart_state='uploaded_unverified'`` and left
``state='missing'`` — but the object *is* in the bucket at that point, so the
storage column was simply false.

Nothing enforced the distinction, and two unrelated systems were reading the
false value. ``ReserveMultipart`` charges ``missing`` rows against a user's
upload limit, and none of the retention sweeps match a row that is
``missing`` *and* ``uploaded_unverified``. So an upload whose verdict never
arrived held one of three quota slots permanently, invisible to every sweep
that could have reclaimed it — which is exactly what happened when the
``validate`` worker pool turned out not to exist. Three of them and the
account could not upload again.

Read as source rather than executed, like tests/test_cloudflare_edge.py and
tests/test_terminal_states.py: there is no Postgres in this suite, and
``go/internal/uploads`` has no Go test of its own for the same reason.
"""

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
GO_UPLOADS = REPO_ROOT / "go" / "internal" / "uploads" / "uploads.go"
GO_PROCESS = REPO_ROOT / "go" / "internal" / "httpapi" / "process.go"
GO_MEDIATASKS = REPO_ROOT / "go" / "internal" / "httpapi" / "mediatasks.go"
PY_REPO = REPO_ROOT / "backend" / "storage" / "upload_repository.py"


def _go_func(source: str, name: str) -> str:
    """The body of a Go method, from its signature to the next top-level `}`."""
    match = re.search(rf"\nfunc \([^)]*\) {re.escape(name)}\(.*?\n\}}\n", source, re.DOTALL)
    if match is None:
        raise AssertionError(f"{name} is no longer a method in the file that defines it")
    return match.group(0)


def _py_method(source: str, name: str) -> str:
    match = re.search(rf"\n    def {re.escape(name)}\(.*?(?=\n    def |\nclass |\Z)", source, re.DOTALL)
    if match is None:
        raise AssertionError(f"{name} is no longer a method of the repository")
    return match.group(0)


class AssembledUploadsAreAvailableTests(unittest.TestCase):
    """`state` answers "are the bytes there", and after assembly they are."""

    def test_go_marks_the_row_available(self):
        body = _go_func(GO_UPLOADS.read_text(encoding="utf-8"), "MarkUploadedUnverified")
        self.assertIn(
            "state = 'available'", body,
            "MarkUploadedUnverified left `state` alone, so an assembled object is "
            "recorded as missing — it will be charged against the owner's upload "
            "quota and no retention sweep will ever match it",
        )

    def test_python_agrees(self):
        # The edge sends all of /api/ to Go, so only Go writes these rows in
        # production. The parity rule in AGENTS.md is what keeps the local
        # stack from behaving differently from the one being debugged.
        body = _py_method(PY_REPO.read_text(encoding="utf-8"), "mark_uploaded_unverified")
        self.assertIn(
            'state="available"', body,
            "the Python repository and go/internal/uploads disagree about what an "
            "assembled-but-unverified upload's `state` is",
        )


class TheVerdictIsReadFromTheOtherColumnTests(unittest.TestCase):
    """Now that `state` says 'available' sooner, every gate that meant "a worker
    has opened this" has to say so explicitly."""

    def test_process_checks_the_verdict_column(self):
        source = GO_PROCESS.read_text(encoding="utf-8")
        self.assertIn(
            "upload.MultipartState == uploads.StateUnverified", source,
            "POST /api/process no longer distinguishes an unverified upload from a "
            "verified one; `state` alone stopped carrying that meaning",
        )
        # A bare literal is how the old gate drifted out of step with the
        # constants it was supposed to track.
        self.assertNotIn(
            'upload.State != "available"', source,
            "process.go compares `state` to a string literal; use uploads.StateAvailable",
        )

    def test_media_tasks_require_a_verdict_unconditionally(self):
        # Not behind RequireUploadValidation: a media task needs a worker
        # regardless, and compress writes back through ReplaceObject, which
        # requires multipart_state 'available'.
        body = _go_func(GO_MEDIATASKS.read_text(encoding="utf-8"), "readableUpload")
        self.assertIn(
            "uploads.StateUnverified", body,
            "readableUpload admits an upload nothing has opened; compress would "
            "burn a container and then fail to adopt its own result",
        )


class QuotaCannotBeHeldForeverTests(unittest.TestCase):
    def test_go_reserve_ignores_expired_rows(self):
        body = _go_func(GO_UPLOADS.read_text(encoding="utf-8"), "ReserveMultipart")
        self.assertEqual(
            2, body.count("expires_at is null or expires_at >"),
            "both quota queries in ReserveMultipart — the global byte sum and the "
            "per-owner incomplete count — must ignore rows past retention, so a "
            "stranding this package has not thought of yet cannot brick an account",
        )

    def test_python_reserve_ignores_expired_rows(self):
        source = PY_REPO.read_text(encoding="utf-8")
        self.assertIn("def _within_retention(", source)
        # Two reserve paths (resumable and multipart), two queries each.
        self.assertGreaterEqual(
            source.count("_within_retention()"), 4,
            "a reserve path still counts rows that are past their retention window",
        )


class RetentionCanSeeAnUnverifiedUploadTests(unittest.TestCase):
    """The hole itself: no sweep matched the shape the code was writing."""

    def test_a_sweep_matches_an_available_unverified_row(self):
        source = PY_REPO.read_text(encoding="utf-8")
        unreferenced = _py_method(source, "expired_unreferenced")
        # `expired_unreferenced` is the one that can now reach these rows, and
        # it can only because `state` became 'available'. If that predicate is
        # ever narrowed by multipart_state, the hole reopens.
        self.assertIn('uploads.c.state == "available"', unreferenced)
        self.assertNotIn(
            "multipart_state", unreferenced,
            "expired_unreferenced now filters on multipart_state, which would "
            "exclude exactly the unverified rows it is the only sweep able to collect",
        )


if __name__ == "__main__":
    unittest.main()
