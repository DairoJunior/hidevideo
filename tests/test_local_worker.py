"""What must hold for the local worker, without Docker and without a GPU.

Three things are pinned here, and each of them is a failure that would
otherwise be invisible until someone was watching a progress bar.

**The environment gate.** `scripts/local_worker.py` finds its work by reading
the database, which is the one thing about it that does not resemble
production, so the refusal to run anywhere but a local stack is not a
convenience — it is the only thing standing between this file and a deployed
worker holding a credential the queue contract says no worker may have. It is
tested at the constructor that holds the connection string, not just at `main`,
because that is where it has to be to stop an importer walking around it.

**The callback shapes.** The Go handlers decode with `DisallowUnknownFields`,
so an extra key is a 400 and the verdict is lost; a missing key decodes to a
zero value and is *silently* wrong, which is worse — a completed job with
`byte_size: 0`. The assertions below read the json tags out of
`go/internal/httpapi/internal_*.go` and compare them with the payloads this
worker actually builds, rather than restating the shape a third time in a
literal. Duplicating the shape in the test would only mean the test and the
worker could drift from Go together.

**The claim.** Two workers must not both run one job. Nothing enforces that in
Postgres for us — a job is claimed by a guarded `pending -> queued` update, and
if that guard were dropped the second worker would still get a row back and run
the same pipeline, producing two results for one job and two sets of callbacks.
The tests drive the claim through a connection double that answers the way
Postgres answers the loser of the race, which is zero rows affected.

What is deliberately not here: anything that needs the bucket, the pipeline,
PIL or torch. Those are injected, so this file runs in a bare venv with pytest
and SQLAlchemy — which is the only place it will get run often enough to matter.
"""

from __future__ import annotations

import json
import re
import unittest
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from engine.environment_policy import EnvironmentIsolationError
from scripts import local_worker

REPO_ROOT = Path(__file__).resolve().parent.parent
GO_HTTPAPI = REPO_ROOT / "go" / "internal" / "httpapi"


# ---------------------------------------------------------------------------
# Reading the Go side
# ---------------------------------------------------------------------------


def go_json_fields(source: Path, struct: str) -> List[str]:
    """Return the json tag names of a Go request struct, in order.

    Regex rather than a Go parser because the target is deliberately tiny: a
    flat struct of scalar fields with one tag each. If these ever grow nested
    types or tag options, this should fail loudly rather than guess, so a field
    line without a plain `json:"name"` tag is simply not matched and the
    comparison below reports the missing key.
    """
    text = source.read_text(encoding="utf-8")
    body = re.search(r"type\s+" + struct + r"\s+struct\s*\{(.*?)\n\}", text, re.S)
    assert body, f"{struct} not found in {source.name}"
    return re.findall(r'json:"([A-Za-z0-9_]+)"', body.group(1))


def go_internal_routes() -> List[str]:
    """Every /internal/ route the control plane registers, as a regex."""
    patterns = []
    for source in sorted(GO_HTTPAPI.glob("internal_*.go")):
        text = source.read_text(encoding="utf-8")
        for route in re.findall(r'mux\.Handle\(\s*"POST (/internal/[^"]+)"', text):
            patterns.append("^" + re.sub(r"\{[^}]+\}", "[^/]+", route) + "$")
    return patterns


def matches_a_registered_route(path: str) -> bool:
    return any(re.match(pattern, path) for pattern in go_internal_routes())


# ---------------------------------------------------------------------------
# Doubles
# ---------------------------------------------------------------------------


LOCAL_ENVIRONMENT = {
    "HIDEVIDEO_ENVIRONMENT": "local",
    "DATABASE_URL": "postgresql+psycopg://hidevideo_local:pw@local-db:5432/hidevideo_local",
    "MIGRATION_DATABASE_URL": "postgresql+psycopg://hidevideo_local:pw@local-db:5432/hidevideo_local",
    "R2_ENDPOINT_URL": "http://local-object-store:9000",
    "R2_BUCKET": "hidevideo-local",
    "PUBLIC_BASE_URL": "http://127.0.0.1:8000",
    "ADVERSARIAL_VIDEO_ALLOWED_ORIGINS": "http://127.0.0.1:8081",
    "ADVERSARIAL_VIDEO_ALLOWED_HOSTS": "127.0.0.1,localhost",
    "AUTH_COOKIE_SECURE": "0",
    "HIDEVIDEO_DISTRIBUTED_WORKERS": "0",
    "HIDEVIDEO_DIRECT_R2_UPLOAD": "0",
    "HIDEVIDEO_DESKTOP_PAIRING": "0",
}


class _FakeResult:
    def __init__(self, rows=(), rowcount: int = 0):
        self._rows = list(rows)
        self.rowcount = rowcount

    def first(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


class _FakeConnection:
    """Answers the claim's two statements from a script, recording both."""

    def __init__(self, results: List[_FakeResult]):
        self._results = list(results)
        self.executed: List[Tuple[str, Dict[str, Any]]] = []

    def execute(self, statement, parameters=None):
        self.executed.append((str(statement), dict(parameters or {})))
        return self._results.pop(0)


class _FakeEngine:
    def __init__(self, results: List[_FakeResult]):
        self.connection = _FakeConnection(results)

    @contextmanager
    def begin(self):
        yield self.connection

    def dispose(self):
        pass


def queue_for(results: List[_FakeResult]) -> Tuple[local_worker.WorkQueue, _FakeEngine]:
    engine = _FakeEngine(results)
    return local_worker.WorkQueue(engine=engine, environ=LOCAL_ENVIRONMENT), engine


class _Capture:
    """Stands in for urlopen, recording every request instead of sending it."""

    def __init__(self):
        self.posts: List[Tuple[str, str, Dict[str, Any], Optional[str]]] = []

    def __call__(self, request, timeout=None):
        self.posts.append(
            (
                request.method,
                request.full_url,
                json.loads(request.data.decode("utf-8")),
                request.headers.get("Authorization"),
            )
        )
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_exception):
        return False

    def payload_for(self, suffix: str) -> Dict[str, Any]:
        for _method, url, payload, _auth in self.posts:
            if url.endswith(suffix):
                return payload
        raise AssertionError(f"nothing was posted to a path ending {suffix}: {self.posts}")


def control_plane(capture: _Capture) -> local_worker.ControlPlane:
    return local_worker.ControlPlane("http://api", "secret", "local-test", opener=capture)


class _FakeStore:
    """The bucket, reduced to what a job or a validation actually asks of it."""

    def __init__(self, *, download_bytes: bytes = b"video-bytes"):
        self.download_bytes = download_bytes
        self.put: Dict[str, int] = {}
        self.deleted: List[str] = []

    def download_file(self, key, destination):
        Path(destination).write_bytes(self.download_bytes)

    def put_file(self, key, path):
        self.put[key] = Path(path).stat().st_size

    def delete(self, key):
        self.deleted.append(key)
        return True


# ---------------------------------------------------------------------------
# The environment gate
# ---------------------------------------------------------------------------


class EnvironmentGateTests(unittest.TestCase):
    def test_a_missing_environment_is_refused(self):
        with self.assertRaises(local_worker.NotLocalEnvironment):
            local_worker.require_local_environment({})

    def test_every_non_local_environment_is_refused(self):
        for environment in ("production", "staging", "development", "LOCALHOST", ""):
            values = dict(LOCAL_ENVIRONMENT, HIDEVIDEO_ENVIRONMENT=environment)
            with self.subTest(environment=environment):
                with self.assertRaises(local_worker.NotLocalEnvironment):
                    local_worker.require_local_environment(values)

    def test_local_is_accepted_case_insensitively(self):
        local_worker.require_local_environment(dict(LOCAL_ENVIRONMENT, HIDEVIDEO_ENVIRONMENT="Local"))

    def test_the_gate_delegates_the_rest_to_the_isolation_policy(self):
        """A worker claiming to be local while addressing a real database is
        rejected by engine/environment_policy.py, not by a second opinion here.
        A copy of those checks in this file could disagree with the web tier's,
        and then "local" would mean two things."""
        production = dict(
            LOCAL_ENVIRONMENT,
            DATABASE_URL="postgresql+psycopg://user:pw@db.hidevideo.pro:5432/hidevideo",
            MIGRATION_DATABASE_URL="postgresql+psycopg://user:pw@db.hidevideo.pro:5432/hidevideo",
        )
        with self.assertRaises(EnvironmentIsolationError):
            local_worker.require_local_environment(production)

    def test_the_connection_cannot_be_obtained_outside_a_local_stack(self):
        """The refusal has to sit in the constructor that holds the credential.

        In `main` it would be a gate any importer could walk around, and this
        module is importable from anywhere. Passing an engine in does not help:
        the check runs before the engine is even looked at.
        """
        engine = _FakeEngine([])
        with self.assertRaises(local_worker.NotLocalEnvironment):
            local_worker.WorkQueue(
                engine=engine,
                environ=dict(LOCAL_ENVIRONMENT, HIDEVIDEO_ENVIRONMENT="production"),
            )

    def test_a_local_stack_still_needs_somewhere_to_look(self):
        """An unset DATABASE_URL is refused by the isolation policy, which is
        why this file carries no check of its own for it: a second check would
        only be a worse message for the same refusal."""
        with self.assertRaises(EnvironmentIsolationError):
            local_worker.WorkQueue(
                engine=_FakeEngine([]),
                environ=dict(LOCAL_ENVIRONMENT, DATABASE_URL="", MIGRATION_DATABASE_URL=""),
            )


# ---------------------------------------------------------------------------
# The callback shapes
# ---------------------------------------------------------------------------


class CallbackShapeTests(unittest.TestCase):
    """Every payload compared against the struct the Go handler decodes into.

    `DisallowUnknownFields` makes this an equality, not a subset: an extra key
    is a 400 and a lost verdict, and a missing one is a zero value written to
    the row as though the worker had reported it.
    """

    def assert_shape(self, payload: Dict[str, Any], source: str, struct: str):
        self.assertEqual(
            sorted(payload),
            sorted(go_json_fields(GO_HTTPAPI / source, struct)),
            f"payload does not match {struct} in {source}",
        )

    def test_job_progress_matches_the_handler(self):
        self.assert_shape(
            local_worker.job_progress_payload("w", 41.5, "perturbing"),
            "internal_jobs.go",
            "progressRequest",
        )

    def test_job_completion_matches_the_handler(self):
        self.assert_shape(
            local_worker.job_complete_payload(
                "w", object_key="results/o/j/attempt-0/output.mp4",
                byte_size=10, checksum="a" * 64, payload={"schema_version": 1},
            ),
            "internal_jobs.go",
            "completeRequest",
        )

    def test_job_failure_matches_the_handler(self):
        self.assert_shape(
            local_worker.job_fail_payload("w", "ValueError: no"),
            "internal_jobs.go",
            "failRequest",
        )

    def test_upload_verdicts_match_the_handlers(self):
        self.assert_shape(
            local_worker.upload_validated_payload(
                "w", byte_size=1, checksum="b" * 64, media_facts={"width": 640}
            ),
            "internal_uploads.go",
            "validatedRequest",
        )
        self.assert_shape(
            local_worker.upload_rejected_payload("w", "bad signature"),
            "internal_uploads.go",
            "rejectedRequest",
        )

    def test_the_media_task_verdicts_match_too(self):
        """The media-task payloads are `engine/media_tasks.py`'s, not this
        worker's — it hands the whole task to `run_media_task`, which posts its
        own verdict. Pinned here anyway, because that shared code is now driven
        by two callers and the local one is the only one a test can run."""
        from unittest.mock import patch

        from engine.media_tasks import MediaTaskCallback

        capture = _Capture()
        callback = MediaTaskCallback("http://api", "secret", "local-test")
        with patch("urllib.request.urlopen", capture):
            callback.completed("task-1", {"compressed": True})
            callback.failed("task-2", "ffmpeg_failed")

        self.assert_shape(
            capture.payload_for("/complete"), "internal_mediatasks.go", "mediaCompleteRequest"
        )
        self.assert_shape(
            capture.payload_for("/fail"), "internal_mediatasks.go", "mediaFailRequest"
        )

    def test_every_path_posted_to_is_a_route_the_control_plane_registers(self):
        capture = _Capture()
        plane = control_plane(capture)
        plane.job_progress("job-1", 10, "stage")
        plane.job_complete("job-1", object_key="k", byte_size=1, checksum="c", payload={})
        plane.job_fail("job-2", "boom")
        plane.upload_validated("up-1", byte_size=1, checksum="c", media_facts={})
        plane.upload_rejected("up-2", "no")

        posted = [url[len("http://api"):] for _m, url, _p, _a in capture.posts]
        self.assertEqual(len(posted), 5)
        for path in posted:
            with self.subTest(path=path):
                self.assertTrue(
                    matches_a_registered_route(path),
                    f"{path} is not a route registered in go/internal/httpapi",
                )

    def test_every_callback_carries_the_shared_secret(self):
        """`requireInternalToken` fails closed, so a callback without the
        bearer token is a 401 and the work is silently lost."""
        capture = _Capture()
        control_plane(capture).job_fail("job-1", "boom")
        self.assertEqual(capture.posts[0][3], "Bearer secret")
        self.assertEqual(capture.posts[0][0], "POST")

    def test_progress_is_clamped_to_what_the_schema_admits(self):
        """`ck_jobs_progress` is `between 0 and 100`. Go clamps too, but only
        after a bad value has already crossed the wire."""
        self.assertEqual(local_worker.job_progress_payload("w", 140, "s")["percent"], 100)
        self.assertEqual(local_worker.job_progress_payload("w", -3, "s")["percent"], 0)

    def test_reasons_are_truncated_to_the_lengths_the_control_plane_keeps(self):
        long = "x" * 9000
        self.assertEqual(len(local_worker.job_fail_payload("w", long)["error"]), 4000)
        self.assertEqual(len(local_worker.upload_rejected_payload("w", long)["reason"]), 500)

    def test_a_dropped_progress_tick_does_not_end_the_job(self):
        """Progress is best-effort on purpose: killing a job that would
        otherwise finish, because a cosmetic post failed, is a poor trade. A
        verdict is not, so it raises and lets the caller decide."""

        def refuse(_request, timeout=None):
            raise OSError("connection refused")

        plane = local_worker.ControlPlane("http://api", "secret", "w", opener=refuse)
        plane.job_progress("job-1", 10, "stage")  # must not raise
        with self.assertRaises(OSError):
            plane.job_fail("job-1", "boom")


# ---------------------------------------------------------------------------
# The claim
# ---------------------------------------------------------------------------


JOB_ROW = ("job-1", "owner-1", "upload-1", "uploads/owner-1/upload-1.mp4",
           {"schema_version": 1, "hide_mode": "hide_video_2"}, 0)


class ClaimTests(unittest.TestCase):
    def test_claiming_a_job_marks_it_dispatched_the_way_the_dispatcher_does(self):
        queue, engine = queue_for([_FakeResult([JOB_ROW]), _FakeResult(rowcount=1)])
        work = queue.claim_job("local-worker:w1")

        self.assertEqual(work.job_id, "job-1")
        self.assertEqual(work.input_key, "uploads/owner-1/upload-1.mp4")
        self.assertEqual(work.config["hide_mode"], "hide_video_2")

        select, update = engine.connection.executed
        self.assertIn("for update of j skip locked", select[0])
        self.assertIn("state = 'queued'", update[0])
        self.assertIn("dispatched_at = now()", update[0])
        self.assertEqual(update[1]["external_id"], "local-worker:w1")

    def test_a_job_claim_is_guarded_on_the_state_it_expects(self):
        """This guard is the whole mechanism. Without `and state = 'pending'`
        the update would succeed for every worker that read the row, and two
        workers would run one job — two pipelines, two results at two object
        keys, two sets of callbacks for the same id."""
        self.assertIn("and state = 'pending'", local_worker.CLAIM_JOB_MARK)
        self.assertIn("where j.state = 'pending'", local_worker.CLAIM_JOB_SELECT)

    def test_the_second_worker_to_reach_a_job_gets_nothing(self):
        """Postgres answers the loser with zero rows affected. That has to read
        as "no work", never as "work I may run anyway"."""
        queue, _engine = queue_for([_FakeResult([JOB_ROW]), _FakeResult(rowcount=0)])
        self.assertIsNone(queue.claim_job("local-worker:w2"))

    def test_an_empty_queue_never_reaches_the_update(self):
        queue, engine = queue_for([_FakeResult([])])
        self.assertIsNone(queue.claim_job("local-worker:w1"))
        self.assertEqual(len(engine.connection.executed), 1)

    def test_a_media_task_claim_is_guarded_and_counted(self):
        row = ("task-1", "compress", "cpu", {"input_key": "uploads/a.mp4"})
        queue, engine = queue_for([_FakeResult([row]), _FakeResult(rowcount=1)])
        work = queue.claim_media_task("local-worker:w1")

        self.assertEqual((work.task_id, work.kind, work.pool), ("task-1", "compress", "cpu"))
        _select, update = engine.connection.executed
        self.assertIn("and state = 'pending'", update[0])
        # attempts is what the schema caps at 10, so a task that keeps being
        # reclaimed cannot loop forever.
        self.assertIn("attempts = attempts + 1", update[0])

    def test_the_second_worker_to_reach_a_media_task_gets_nothing(self):
        row = ("task-1", "compress", "cpu", {})
        queue, _engine = queue_for([_FakeResult([row]), _FakeResult(rowcount=0)])
        self.assertIsNone(queue.claim_media_task("local-worker:w2"))

    def test_a_validation_claim_is_a_compare_and_set_on_updated_at(self):
        """An upload has no in-flight state to claim into — it is
        `uploaded_unverified` until a verdict moves it — so the claim is
        optimistic, exactly like `uploads.Store.TouchValidation`. The
        compare-and-set separates two workers that start together; one that
        starts later duplicates a deterministic inspection, and the second
        verdict is the no-op the Go handler already treats a Runpod retry as."""
        row = ("upload-1", "uploads/o/upload-1.mp4", "video", 4096, "2026-08-25T00:00:00Z")
        queue, engine = queue_for([_FakeResult([row]), _FakeResult(rowcount=1)])
        work = queue.claim_validation()

        self.assertEqual(work.upload_id, "upload-1")
        self.assertEqual(work.expected_size, 4096)
        _select, update = engine.connection.executed
        self.assertIn("and updated_at = :seen", update[0])
        self.assertIn("multipart_state = 'uploaded_unverified'", update[0])
        self.assertEqual(update[1]["seen"], "2026-08-25T00:00:00Z")

    def test_the_second_worker_to_reach_an_upload_gets_nothing(self):
        row = ("upload-1", "uploads/o/upload-1.mp4", "video", 4096, "2026-08-25T00:00:00Z")
        queue, _engine = queue_for([_FakeResult([row]), _FakeResult(rowcount=0)])
        self.assertIsNone(queue.claim_validation())

    def test_an_upload_it_could_not_judge_fairly_is_not_claimable(self):
        """A rejection deletes the object. So a row with no key or no declared
        size — which the upload session should always have written — is left
        alone rather than measured against a zero it never declared and
        destroyed for failing."""
        self.assertIn("coalesce(object_key, '') <> ''", local_worker.CLAIM_UPLOAD_SELECT)
        self.assertIn("coalesce(expected_size, 0) > 0", local_worker.CLAIM_UPLOAD_SELECT)

    def test_a_jsonb_column_is_accepted_decoded_or_as_text(self):
        row = ("task-1", "rescale", "cpu", json.dumps({"width": 1080}))
        queue, _engine = queue_for([_FakeResult([row]), _FakeResult(rowcount=1)])
        self.assertEqual(queue.claim_media_task("x").params, {"width": 1080})

    def test_recovery_only_reaches_work_this_worker_family_left_behind(self):
        """The reconciler does not run locally — it is only started when a
        dispatcher exists — so this is the only thing that will ever un-wedge a
        job whose worker was killed mid-pipeline. It must never reach a job a
        real dispatcher handed to Runpod."""
        for statement in (local_worker.RECOVER_JOBS, local_worker.RECOVER_MEDIA_TASKS):
            self.assertIn("external_task_id like 'local-worker:%'", statement)
            self.assertIn("updated_at < now() - make_interval(secs => :seconds)", statement)
        self.assertNotIn("attempt_count", local_worker.RECOVER_JOBS)

        queue, engine = queue_for([_FakeResult([("job-9",)]), _FakeResult([])])
        self.assertEqual(queue.recover_abandoned(3600), {"jobs": 1, "media_tasks": 0})
        self.assertEqual(engine.connection.executed[0][1], {"seconds": 3600})


# ---------------------------------------------------------------------------
# Running the work
# ---------------------------------------------------------------------------


class _Inspection:
    def __init__(self):
        self.byte_size = 4096
        self.sha256 = "d" * 64
        self.media_facts = {"width": 640, "height": 480}


class RunWorkTests(unittest.TestCase):
    """The three runners, with the bucket and the pipeline injected.

    Everything asserted here is about what reaches the control plane, because
    that is all the rest of the stack can see.
    """

    def test_a_finished_job_reports_the_key_the_export_routes_will_serve(self):
        capture = _Capture()
        store = _FakeStore()

        def pipeline(job, source, progress_sink=None):
            progress_sink.progress(job.job_id, 50, "perturbing")
            output = job.output_video_path
            output.write_bytes(b"result-bytes")
            return {"output_video": str(output), "modules": ["hide_video_2"]}

        work = local_worker.JobWork(
            job_id="job-1", owner_id="owner-1", upload_id="upload-1",
            input_key="uploads/owner-1/upload-1.mp4",
            config={"schema_version": 1, "hide_mode": "hide_video_2"},
        )
        outcome = local_worker.run_job(
            work, control_plane=control_plane(capture), store=store, pipeline=pipeline
        )

        self.assertEqual(outcome["state"], "completed")
        # The layout `PostgresJobRepository` and the Go export routes both
        # expect: owner, job, attempt, then the pipeline's own suffix.
        self.assertEqual(
            outcome["object_key"], "results/owner-1/job-1/attempt-0/output.mp4"
        )
        self.assertEqual(store.put[outcome["object_key"]], len(b"result-bytes"))

        completion = capture.payload_for("/complete")
        self.assertEqual(completion["object_key"], outcome["object_key"])
        self.assertEqual(completion["byte_size"], len(b"result-bytes"))
        self.assertEqual(len(completion["checksum"]), 64)
        # The output path is not part of the payload: it names a directory
        # inside a container that no longer exists by the time anyone reads it.
        self.assertNotIn("output_video", completion["payload"])
        self.assertEqual(completion["payload"]["schema_version"], 1)
        self.assertEqual(capture.payload_for("/progress")["percent"], 50)

    def test_a_pipeline_that_raises_still_reports_a_verdict(self):
        """The failure the user sees has to arrive before the exception is
        handled, because locally nothing sweeps a job that went quiet."""
        capture = _Capture()

        def pipeline(job, source, progress_sink=None):
            raise ValueError("out of memory decoding frames")

        work = local_worker.JobWork(
            job_id="job-1", owner_id="o", upload_id="u", input_key="k", config={}
        )
        outcome = local_worker.run_job(
            work, control_plane=control_plane(capture), store=_FakeStore(), pipeline=pipeline
        )
        self.assertEqual(outcome["state"], "failed")
        self.assertIn("out of memory", capture.payload_for("/fail")["error"])

    def test_a_job_whose_upload_has_no_object_is_failed_not_left_pending(self):
        """It was claimed precisely so it could be failed. Left `pending` it
        would be the invisible work this worker exists to abolish."""
        capture = _Capture()
        work = local_worker.JobWork(
            job_id="job-1", owner_id="o", upload_id="upload-1", input_key="", config={}
        )
        outcome = local_worker.run_job(
            work, control_plane=control_plane(capture), store=_FakeStore(),
            pipeline=lambda *a, **k: self.fail("the pipeline must not run"),
        )
        self.assertEqual(outcome["state"], "failed")
        self.assertIn("upload-1", capture.payload_for("/fail")["error"])

    def test_media_refused_by_the_content_policy_reports_its_reason_code(self):
        """HV5 can refuse the media outright: a terminal decision with no
        output. Reported through /fail carrying the code, because the callback
        surface has no `blocked` verdict — the alternative was
        `pipeline_output_missing:/tmp/...`, which tells the user nothing about
        why their upload was refused."""
        capture = _Capture()

        def blocked(job, source, progress_sink=None):
            return {"terminal_state": "blocked", "reason_code": "content_policy_blocked"}

        work = local_worker.JobWork(
            job_id="job-1", owner_id="o", upload_id="u", input_key="k",
            config={"hide_mode": "hide_video_5"},
        )
        outcome = local_worker.run_job(
            work, control_plane=control_plane(capture), store=_FakeStore(), pipeline=blocked
        )
        self.assertEqual(outcome["state"], "blocked")
        self.assertEqual(capture.payload_for("/fail")["error"], "content_policy_blocked")

    def test_an_image_module_uploads_the_suffix_the_pipeline_wrote(self):
        capture = _Capture()

        def image_pipeline(job, source, progress_sink=None):
            output = job.output_image_path
            output.write_bytes(b"png")
            return {"output_image": str(output)}

        work = local_worker.JobWork(
            job_id="job-2", owner_id="owner-2", upload_id="u", input_key="k",
            config={"hide_mode": "hide_image_1"}, attempt=1,
        )
        outcome = local_worker.run_job(
            work, control_plane=control_plane(capture), store=_FakeStore(),
            pipeline=image_pipeline,
        )
        self.assertEqual(
            outcome["object_key"], "results/owner-2/job-2/attempt-1/output.png"
        )

    def test_a_valid_upload_is_reported_with_the_facts_the_pipeline_will_read(self):
        capture = _Capture()
        work = local_worker.ValidationWork(
            upload_id="upload-1", object_key="uploads/o/upload-1.mp4",
            kind="video", expected_size=4096,
        )
        outcome = local_worker.run_validation(
            work, control_plane=control_plane(capture), store=_FakeStore(),
            inspector=lambda upload, store, workspace: _Inspection(),
        )
        self.assertEqual(outcome["state"], "available")
        verdict = capture.payload_for("/validated")
        self.assertEqual(verdict["media_facts"], {"width": 640, "height": 480})
        self.assertEqual(verdict["byte_size"], 4096)

    def test_a_rejected_upload_loses_its_object_before_the_verdict_is_posted(self):
        """`MarkValidationFailed` closes the row assuming the bytes are gone.
        Posting first and deleting after would leave a window where the row
        says deleted and the object is still readable."""
        capture = _Capture()
        store = _FakeStore()

        def refuse(upload, _store, _workspace):
            raise ValueError("Media signature does not match its declared format")

        work = local_worker.ValidationWork(
            upload_id="upload-1", object_key="uploads/o/upload-1.mp4",
            kind="video", expected_size=4096,
        )
        outcome = local_worker.run_validation(
            work, control_plane=control_plane(capture), store=store, inspector=refuse
        )
        self.assertEqual(outcome["state"], "rejected")
        self.assertEqual(store.deleted, ["uploads/o/upload-1.mp4"])
        self.assertIn("signature", capture.payload_for("/rejected")["reason"])

    def test_a_media_task_is_handed_to_the_engine_unchanged(self):
        """The one kind of work where the local worker and a Runpod worker run
        the same code: `run_media_task` posts its own verdict."""
        seen = {}

        def runner(*, task_id, kind, params, worker_id, object_store, workspace):
            seen.update(task_id=task_id, kind=kind, params=params, worker_id=worker_id)
            return {"compressed": True}

        work = local_worker.MediaTaskWork(
            task_id="task-1", kind="compress", pool="cpu",
            params={"input_key": "uploads/a.mp4"},
        )
        outcome = local_worker.run_media(
            work, worker_id="local-test", store=_FakeStore(), runner=runner
        )
        self.assertEqual(outcome["state"], "completed")
        self.assertEqual(seen["kind"], "compress")
        self.assertEqual(seen["params"], {"input_key": "uploads/a.mp4"})
        self.assertEqual(seen["worker_id"], "local-test")


class LoopTests(unittest.TestCase):
    def test_validations_are_taken_before_jobs(self):
        """An upload with no verdict cannot become a job at all, so validating
        is what unblocks the queue; a job claimed first would delay every
        upload behind it by the length of a pipeline run."""
        self.assertEqual(local_worker.KIND_ORDER, ("uploads", "jobs", "media"))

    def test_a_worker_restricted_to_one_kind_only_claims_that_kind(self):
        """Two processes with disjoint kinds is how a long CPU-only job is kept
        from delaying validations, so the restriction has to actually hold."""

        class _Refusing:
            def claim_validation(self):
                raise AssertionError("uploads were not requested")

            def claim_job(self, external_id):
                return None

            def claim_media_task(self, external_id):
                raise AssertionError("media tasks were not requested")

        worker = local_worker.LocalWorker(
            _Refusing(), control_plane(_Capture()), kinds=("jobs",)
        )
        self.assertFalse(worker.run_once())

    def test_kinds_are_ordered_by_the_policy_not_by_the_command_line(self):
        worker = local_worker.LocalWorker(
            None, control_plane(_Capture()), kinds=("media", "uploads")
        )
        self.assertEqual(worker.kinds, ("uploads", "media"))

    def test_a_misspelled_kind_is_refused_rather_than_ignored(self):
        """Filtering it out silently would leave a worker that starts, polls
        nothing, logs nothing and is indistinguishable from an empty queue."""
        for kinds in (("job",), ("uploads", "jbos"), ()):
            with self.subTest(kinds=kinds):
                with self.assertRaises(ValueError):
                    local_worker.LocalWorker(None, control_plane(_Capture()), kinds=kinds)

    def test_the_bucket_client_is_not_needed_to_poll_an_empty_queue(self):
        """The store is built on first use, which is what lets an idle worker
        run without bucket credentials — and what lets this test exist at all,
        since boto3 is not installed where these run."""

        class _Empty:
            def claim_validation(self):
                return None

            def claim_job(self, external_id):
                return None

            def claim_media_task(self, external_id):
                return None

        worker = local_worker.LocalWorker(_Empty(), control_plane(_Capture()))
        self.assertFalse(worker.run_once())


if __name__ == "__main__":
    unittest.main()
