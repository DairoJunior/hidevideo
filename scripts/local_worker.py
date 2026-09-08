#!/usr/bin/env python3
"""A worker for the local stack, so a machine with no Beam account can finish a job.

Without this, the local stack cannot complete a single unit of work. The Go
control plane dispatches rather than processes, and dispatch needs Beam
credentials that no local machine has, so `main.go` logs "no worker platform
configured" and never builds a dispatcher. Everything the control plane admits
then stops at the first hop: an upload is written `uploaded_unverified` and no
validation verdict ever arrives, so it never becomes `available` and cannot be
turned into a job; a job is written `pending` and nothing ever claims it; a
compress or rescale sits `pending` with a user watching it. The reconciler that
would normally notice all three is itself only started when a dispatcher exists
(see the `if dispatcher != nil` guard in `go/cmd/hidevideo-api/main.go`), which
is correct — there is nothing to re-dispatch to — but it means nothing local
sweeps either. So the local stack is not slow, it is silent, and nobody can see
their own change work.

This process is the missing dispatcher and the missing worker at once. It covers
all three kinds of work in `docs/architecture/queue-contract.md`, because
covering only jobs would leave uploads stuck before they could ever become jobs:

    uploaded_unverified   -> inspect the object -> POST /internal/uploads/{id}/validated
                                               or POST /internal/uploads/{id}/rejected
    jobs.state = pending  -> run_pipeline       -> POST /internal/jobs/{id}/progress
                                                       .../complete, .../fail
    media_tasks = pending -> run_media_task     -> POST /internal/media-tasks/{id}/complete
                                                       .../fail

Verdicts go over those callbacks and never into the database, even though this
process is holding a database connection and could write the row itself in one
statement. That would be faster and it would be wrong: the point of a local
stack is that a bug found here is a bug found in production, and a local worker
that wrote job state directly would exercise none of the guarded transitions,
none of the `applied: false` retry semantics, and none of the payload decoding
in `go/internal/httpapi/internal_*.go`. A callback bug would then only ever be
discovered by a paying user.


THE DATABASE CREDENTIAL, WHICH IS THE ONE THING HERE THAT DOES NOT RESEMBLE
PRODUCTION

A Beam worker holds no database credentials at all — that is the constraint the
whole queue contract is built on, because the fleet scales to zero and back and
a burst of containers each opening a connection would exhaust the pool and take
the control plane down with it. This process needs to *find* work, and finding
work means reading `hidevideo.jobs`, `hidevideo.uploads` and
`hidevideo.media_tasks`. So it holds the credential a real worker must not.

Discovering work without one was the preferred design and it is not currently
possible: the Go control plane exposes no work queue. Reading every route in
`go/internal/httpapi`, the `/internal/*` surface is exactly six endpoints and
all six are *verdict* endpoints — they accept a report about work whose id the
caller already knows. Everything that hands out work is session-authenticated
user API, which a worker has no session for. There is no endpoint a worker can
ask "what should I do next".

The endpoint that would make this file credential-free is a long poll, and its
shape is already fixed by the structs the platform is handed today:

    POST /internal/work/next            Authorization: Bearer <internal token>
    {"worker_id": "...", "pools": ["cpu"], "kinds": ["job","validation","media"],
     "wait_seconds": 30}

    -> 200 {"kind": "job",        "lease_seconds": 300, "work": <dispatch.Job>}
       200 {"kind": "validation", "lease_seconds": 300, "work": <dispatch.ValidationTask>}
       200 {"kind": "media",      "lease_seconds": 300, "work": <dispatch.MediaTask>}
       204 (nothing to do; poll again)

`dispatch.Job`, `dispatch.ValidationTask` and `dispatch.MediaTask` in
`go/internal/dispatch/dispatch.go` are already the exact payloads a worker
needs, because they are what Beam is posted; serving one of them over a pull
endpoint instead of pushing it is the whole change. The claim would move the
same rows to the same states the same guarded statements already move them to
(`Store.MarkDispatched` for a job, `MarkDispatched` for a media task,
`TouchValidation` for an upload), so the control plane stays the single writer
and this file loses its `DATABASE_URL` entirely. It is written up as the
follow-up in `docs/local-worker.md`.

Until then this process reads the database, and that read is fenced so it cannot
travel: `require_local_environment` refuses to run outside
`HIDEVIDEO_ENVIRONMENT=local` and the refusal is raised by `WorkQueue.__init__`,
the only thing here that holds a connection string. Not merely by `main` — a
gate in `main` is a gate an importer can walk around, and a worker that can be
accidentally deployed is worse than one that is loudly local-only. Being inside
the constructor also means the isolation checks in
`engine/environment_policy.py` run before the first connection, so a local
worker pointed at a production database or bucket dies before it can read
either.


WHAT IT DELIBERATELY DOES NOT DO

It does not weaken the isolation policy. `HIDEVIDEO_DIRECT_R2_UPLOAD` and
`HIDEVIDEO_DESKTOP_PAIRING` are still forbidden locally and this worker has no
opinion about either — it works entirely from object keys the control plane
already resolved, which is the chunked path, so it needs neither flag.

It does not need a GPU. Nothing here selects a device; `engine/core/device.py`
does, and its fallback chain is CUDA, then Apple MPS with a smoke test, then
CPU, so a CPU-only machine gets a slower run rather than a failure. Which
modules are realistically usable that way is in `docs/local-worker.md`.

It does not run the model-readiness gate `engine/beam_app.py` runs in
`on_start`. That gate exists to stop a container claiming work with the wrong
weights, and it syncs artifacts from the bucket, which the local bucket does not
hold — locally the weights come from `scripts/seed_local_models.py` onto disk. A
module whose weights are missing therefore fails as a job with the reason
visible in the UI, which is the feedback loop working, rather than as a worker
that refuses to start and explains nothing.

It does not reuse `engine/beam_app.py`'s `_run_job`, `_validate_upload` or its
three callback clients, and it should. That module cannot be imported without
the `beam` SDK, which is installed on no local machine, so the glue below is a
second copy of code that already exists. `tests/test_local_worker.py` pins the
payload shapes against the Go decoders so the two copies cannot drift silently,
but the real fix is to move the DB-less runtime out of `beam_app.py` into an
engine module that imports no SDK and have both callers use it; that is written
up in `docs/local-worker.md` as the change this file is waiting for.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import signal
import sys
import tempfile
import threading
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from engine.environment_policy import EnvironmentIsolationError, validate_environment

logger = logging.getLogger("hidevideo.local_worker")


# ---------------------------------------------------------------------------
# The environment gate
# ---------------------------------------------------------------------------


class NotLocalEnvironment(RuntimeError):
    """Raised when this worker is started anywhere but a local environment."""


def require_local_environment(environ: Optional[Dict[str, str]] = None) -> None:
    """Refuse to run outside a local environment, loudly.

    This is the fence around the one thing in this file that does not resemble
    production: the database credential. It is deliberately a hard refusal
    rather than a warning, and it is checked before anything opens a
    connection, because the failure it prevents is not a crash — it is a
    deployed worker quietly holding a credential the architecture says no
    worker may have.

    Delegates the rest to `engine/environment_policy.py` rather than repeating
    its checks, so a local worker pointed at a production database, bucket or
    origin is rejected by the same fail-closed policy the web tier uses, and
    the two can never disagree about what "local" means.
    """
    values = os.environ if environ is None else environ
    environment = values.get("HIDEVIDEO_ENVIRONMENT", "").strip().lower()
    if environment != "local":
        raise NotLocalEnvironment(
            "scripts/local_worker.py finds its work by reading the database, which a "
            "deployed worker must never do, so it only runs against a local stack. "
            "HIDEVIDEO_ENVIRONMENT is "
            f"{environment or '(unset)'!r}, not 'local'. See this module's docstring for "
            "the /internal/work/next endpoint that would remove the database credential "
            "and with it this restriction."
        )
    validate_environment(values)


# ---------------------------------------------------------------------------
# Callback payloads
# ---------------------------------------------------------------------------
#
# One pure function per callback, because the shape is the contract. The Go
# handlers decode with DisallowUnknownFields, so an extra key is a 400 and the
# verdict is lost; a missing key decodes to a zero value and is silently wrong,
# which is worse. Keeping each payload as a function of its arguments is what
# lets tests/test_local_worker.py compare these key sets against the json tags
# in go/internal/httpapi/internal_*.go instead of trusting that they match.


def job_progress_payload(worker_id: str, percent: float, stage: str) -> Dict[str, Any]:
    # Clamped here rather than trusted from the pipeline: a stage that reports
    # 105% would be rejected by the schema's `progress_percent between 0 and
    # 100` check and cost the job its progress, and the Go side clamps too but
    # only after this has already crossed the wire.
    return {
        "worker_id": worker_id,
        "percent": max(0, min(100, percent)),
        "stage": stage or "",
    }


def job_complete_payload(
    worker_id: str, *, object_key: str, byte_size: int, checksum: str, payload: Dict[str, Any]
) -> Dict[str, Any]:
    # No storage_backend: the worker does not know which bucket the control
    # plane is configured against, so `handleJobComplete` labels it from its own
    # config. Sending one would be an unknown field and a 400.
    return {
        "worker_id": worker_id,
        "object_key": object_key,
        "byte_size": byte_size,
        "checksum": checksum,
        "payload": payload,
    }


def job_fail_payload(worker_id: str, error: str) -> Dict[str, Any]:
    # Truncated at the same 4000 as engine/beam_app.py: a Python traceback can
    # be far longer than the column, and `error_summary` is Text so the
    # database would accept it — the limit is about what a user can read.
    return {"worker_id": worker_id, "error": error[:4000]}


def upload_validated_payload(
    worker_id: str, *, byte_size: int, checksum: str, media_facts: Dict[str, Any]
) -> Dict[str, Any]:
    return {
        "worker_id": worker_id,
        "byte_size": byte_size,
        "checksum": checksum,
        "media_facts": media_facts,
    }


def upload_rejected_payload(worker_id: str, reason: str) -> Dict[str, Any]:
    # 500 is what `MarkValidationFailed` truncates to anyway; doing it here too
    # means the reason a user sees is the same reason this process logged.
    return {"worker_id": worker_id, "reason": reason[:500]}


class ControlPlane:
    """Posts verdicts to the Go control plane over the worker callbacks.

    A copy of `engine/beam_app.py`'s two callback clients, for the reason in the
    module docstring, and it keeps their most important asymmetry: progress is
    best-effort and a verdict is not. A dropped progress tick is cosmetic —
    the next one supersedes it, and crashing a job that would otherwise finish
    because a cosmetic post failed is a poor trade. A dropped verdict strands
    the work forever, and locally there is no reconciler to notice, so a failed
    verdict raises and the caller decides.
    """

    def __init__(
        self,
        base_url: str,
        token: str,
        worker_id: str,
        timeout: float = 15.0,
        opener=urllib.request.urlopen,
    ):
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._worker_id = worker_id
        self._timeout = timeout
        # Injected so tests can pin what crosses the wire without a server, and
        # so an operator can point a dry run at something inert.
        self._opener = opener

    @property
    def worker_id(self) -> str:
        return self._worker_id

    def _post(self, path: str, payload: Dict[str, Any]) -> None:
        request = urllib.request.Request(
            f"{self._base_url}{path}",
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._token}",
            },
        )
        with self._opener(request, timeout=self._timeout):
            pass

    def _post_best_effort(self, path: str, payload: Dict[str, Any]) -> None:
        try:
            self._post(path, payload)
        except (urllib.error.URLError, OSError) as error:
            # Both, not just URLError: a refused or timed-out connection can
            # surface as a bare OSError rather than always being wrapped, and
            # engine/beam_app.py had to learn the same thing.
            logger.debug("dropped a progress callback to %s: %s", path, error)

    def job_progress(self, job_id: str, percent: float, stage: str) -> None:
        self._post_best_effort(
            f"/internal/jobs/{job_id}/progress",
            job_progress_payload(self._worker_id, percent, stage),
        )

    def job_complete(
        self, job_id: str, *, object_key: str, byte_size: int, checksum: str, payload: Dict[str, Any]
    ) -> None:
        self._post(
            f"/internal/jobs/{job_id}/complete",
            job_complete_payload(
                self._worker_id,
                object_key=object_key,
                byte_size=byte_size,
                checksum=checksum,
                payload=payload,
            ),
        )

    def job_fail(self, job_id: str, error: str) -> None:
        self._post(f"/internal/jobs/{job_id}/fail", job_fail_payload(self._worker_id, error))

    def upload_validated(
        self, upload_id: str, *, byte_size: int, checksum: str, media_facts: Dict[str, Any]
    ) -> None:
        self._post(
            f"/internal/uploads/{upload_id}/validated",
            upload_validated_payload(
                self._worker_id,
                byte_size=byte_size,
                checksum=checksum,
                media_facts=media_facts,
            ),
        )

    def upload_rejected(self, upload_id: str, reason: str) -> None:
        self._post(
            f"/internal/uploads/{upload_id}/rejected",
            upload_rejected_payload(self._worker_id, reason),
        )


class JobProgressSink:
    """Adapts the control plane to the `ProgressSink` `run_pipeline` expects.

    Completion and failure are no-ops on purpose, exactly as in
    `engine/beam_app.py` and the legacy `PostgresLeaseProgressSink`: neither is
    knowable until the result has been uploaded and hashed, so the runner below
    reports them once it has an object key rather than letting the sink guess.
    """

    def __init__(self, control_plane: ControlPlane):
        self._control_plane = control_plane

    def progress(self, job_id: str, percent: float, stage: str) -> None:
        self._control_plane.job_progress(job_id, percent, stage)

    def completed(self, job_id: str, results: Dict[str, Any]) -> None:
        pass

    def failed(self, job_id: str, error_message: str) -> None:
        pass


# ---------------------------------------------------------------------------
# Finding work
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ValidationWork:
    upload_id: str
    object_key: str
    kind: str
    expected_size: int


@dataclass(frozen=True)
class JobWork:
    job_id: str
    owner_id: str
    upload_id: str
    input_key: str
    config: Dict[str, Any] = field(default_factory=dict)
    attempt: int = 0


@dataclass(frozen=True)
class MediaTaskWork:
    task_id: str
    kind: str
    pool: str
    params: Dict[str, Any] = field(default_factory=dict)


# The claim statements. Kept as module constants, and kept as close to the Go
# writes they stand in for as the SQL allows, because that similarity is the
# only thing making the local claim behave like a real dispatch:
#
#   CLAIM_JOB_MARK   is jobs.Store.MarkDispatched       (pending -> queued)
#   CLAIM_MEDIA_MARK is mediatasks.Store.MarkDispatched (pending -> queued)
#   CLAIM_UPLOAD_CAS is uploads.Store.TouchValidation   (an optimistic bump)
#
# Every one is guarded on the state it expects to find, so a second worker's
# statement matches zero rows and it looks for other work instead. `for update
# skip locked` on the select is the cheaper half of the same guarantee: two
# workers polling at once do not even read the same candidate row, so the
# guarded update is the backstop rather than the mechanism.
#
# The upload select also refuses rows it could not judge fairly. A rejected
# validation *deletes the object*, so an upload with no key or no declared size
# — which should be impossible, since both are written when the session opens —
# must be left alone rather than measured against a zero it was never given and
# destroyed for failing.
CLAIM_UPLOAD_SELECT = """
    select id::text, coalesce(object_key, ''), kind, coalesce(expected_size, 0), updated_at
      from hidevideo.uploads
     where multipart_state = 'uploaded_unverified'
       and coalesce(object_key, '') <> ''
       and coalesce(expected_size, 0) > 0
     order by updated_at
     limit 1
       for update skip locked
"""

CLAIM_UPLOAD_CAS = """
    update hidevideo.uploads
       set updated_at = now()
     where id = cast(:upload_id as uuid)
       and multipart_state = 'uploaded_unverified'
       and updated_at = :seen
"""

CLAIM_JOB_SELECT = """
    select j.id::text, j.owner_id::text, j.upload_id::text,
           coalesce(u.object_key, ''), j.config, j.attempt_count
      from hidevideo.jobs j
      join hidevideo.uploads u on u.id = j.upload_id
     where j.state = 'pending'
     order by j.priority desc, j.queue_sequence
     limit 1
       for update of j skip locked
"""

CLAIM_JOB_MARK = """
    update hidevideo.jobs
       set state = 'queued',
           external_task_id = :external_id,
           dispatched_at = now(),
           updated_at = now()
     where id = cast(:job_id as uuid)
       and state = 'pending'
"""

CLAIM_MEDIA_SELECT = """
    select id::text, kind, coalesce(pool, 'cpu'), params
      from hidevideo.media_tasks
     where state = 'pending'
     order by created_at
     limit 1
       for update skip locked
"""

CLAIM_MEDIA_MARK = """
    update hidevideo.media_tasks
       set state = 'queued',
           external_task_id = :external_id,
           dispatched_at = now(),
           updated_at = now(),
           attempts = attempts + 1
     where id = cast(:task_id as uuid)
       and state = 'pending'
"""

# The local stand-in for the reconciler, which does not run here because it is
# only started when a dispatcher exists. Without this, one Ctrl-C in the middle
# of a pipeline run leaves a job `queued` or `processing` with nothing that will
# ever touch it again — the exact permanent-limbo failure this whole file exists
# to remove, reintroduced by the worker itself.
#
# Scoped to rows this worker family claimed (`local-worker:%`), so it can never
# reach a job a real dispatcher handed to Beam. `attempt_count` is deliberately
# left alone: the attempt number is part of the result object key, and bumping
# it here would be claiming a retry policy this worker does not implement.
RECOVER_JOBS = """
    update hidevideo.jobs
       set state = 'pending',
           external_task_id = null,
           dispatched_at = null,
           worker_id = null,
           updated_at = now()
     where state in ('queued', 'processing')
       and external_task_id like 'local-worker:%'
       and updated_at < now() - make_interval(secs => :seconds)
    returning id::text
"""

RECOVER_MEDIA_TASKS = """
    update hidevideo.media_tasks
       set state = 'pending',
           external_task_id = null,
           dispatched_at = null,
           updated_at = now()
     where state = 'queued'
       and external_task_id like 'local-worker:%'
       and updated_at < now() - make_interval(secs => :seconds)
    returning id::text
"""


class WorkQueue:
    """Finds work by reading the database, which only a local worker may do.

    Constructing this is what needs the credential, so this is where the
    environment gate lives. A caller that imports this module inside a deployed
    worker gets a `NotLocalEnvironment` at the moment it tries to obtain a
    connection, not a subtly working worker that violates the queue contract.
    """

    def __init__(self, database_url: Optional[str] = None, *, engine=None, environ=None):
        require_local_environment(environ)
        values = os.environ if environ is None else environ
        # No "is it set" check: the gate above has already required a
        # `DATABASE_URL` naming a local host, so an unset or empty one was
        # rejected by the isolation policy before this line, with a better
        # message than a second one here could give. Kept in a local rather
        # than on the instance, because it carries a password and nothing here
        # needs it twice.
        url = database_url or values["DATABASE_URL"]
        if engine is None:
            from sqlalchemy import create_engine

            # A tiny pool with pre-ping: this process holds one connection for
            # short claim transactions and can sit idle for a long pipeline run,
            # during which Postgres or Docker may drop it underneath us.
            engine = create_engine(url, pool_size=1, max_overflow=1, pool_pre_ping=True)
        self._engine = engine

    def _text(self, statement: str):
        from sqlalchemy import text

        return text(statement)

    def claim_validation(self) -> Optional[ValidationWork]:
        """Take the oldest upload still waiting for a verdict.

        The claim is optimistic rather than exclusive, because the schema has no
        in-flight state for a validation: an upload is `uploaded_unverified`
        until a verdict moves it, and inventing a `validating` state would be a
        migration, which belongs to the control plane and not to a local aid.
        So two workers starting at the same instant are separated by the
        compare-and-set on `updated_at`, and one starting later duplicates the
        inspection — wasteful, but harmless, because the inspection is
        deterministic and `MarkAvailable` treats the second verdict as the
        no-op it treats a Beam retry as.
        """
        with self._engine.begin() as connection:
            row = connection.execute(self._text(CLAIM_UPLOAD_SELECT)).first()
            if row is None:
                return None
            upload_id, object_key, kind, expected_size, seen = row
            claimed = connection.execute(
                self._text(CLAIM_UPLOAD_CAS), {"upload_id": upload_id, "seen": seen}
            )
            if claimed.rowcount != 1:
                return None
            return ValidationWork(
                upload_id=str(upload_id),
                object_key=object_key,
                kind=kind,
                expected_size=int(expected_size),
            )

    def claim_job(self, external_id: str) -> Optional[JobWork]:
        """Take the highest-priority pending job and mark it dispatched.

        `pending -> queued` rather than straight to `processing`, because that
        is what a dispatch is: the row now belongs to a worker. Promoting it to
        `processing` is the first progress callback's job, and doing it here
        would mean this worker wrote a state transition the control plane owns —
        and would hide a broken progress callback, since the job would look
        picked up whether or not one ever arrived.

        A job whose upload has no object is claimed rather than skipped. It can
        never run, and leaving it `pending` would be exactly the invisible work
        this file exists to abolish; the caller reports it failed, with a reason
        the user can read.
        """
        with self._engine.begin() as connection:
            row = connection.execute(self._text(CLAIM_JOB_SELECT)).first()
            if row is None:
                return None
            job_id, owner_id, upload_id, input_key, config, attempt = row
            claimed = connection.execute(
                self._text(CLAIM_JOB_MARK), {"job_id": job_id, "external_id": external_id}
            )
            if claimed.rowcount != 1:
                # Another worker got between the select and the update. Not an
                # error and not worth retrying in this pass — the next poll
                # finds whatever is left.
                return None
            return JobWork(
                job_id=str(job_id),
                owner_id=str(owner_id),
                upload_id=str(upload_id),
                input_key=input_key,
                config=_as_mapping(config),
                attempt=int(attempt or 0),
            )

    def claim_media_task(self, external_id: str) -> Optional[MediaTaskWork]:
        with self._engine.begin() as connection:
            row = connection.execute(self._text(CLAIM_MEDIA_SELECT)).first()
            if row is None:
                return None
            task_id, kind, pool, params = row
            claimed = connection.execute(
                self._text(CLAIM_MEDIA_MARK), {"task_id": task_id, "external_id": external_id}
            )
            if claimed.rowcount != 1:
                return None
            return MediaTaskWork(
                task_id=str(task_id),
                kind=kind,
                pool=pool,
                params=_as_mapping(params),
            )

    def recover_abandoned(self, older_than_seconds: int) -> Dict[str, int]:
        """Return work a previous run of this worker abandoned to `pending`.

        Runs once at startup, not on a timer: a job in the middle of a long
        CPU-only pipeline stage can legitimately go a long time without a
        progress tick, and a sweep running alongside the work it is judging
        would eventually snatch a job out from under a worker that was fine.
        Once at startup is enough for the failure that actually happens, which
        is stopping the worker and starting it again.
        """
        recovered = {}
        with self._engine.begin() as connection:
            for name, statement in (("jobs", RECOVER_JOBS), ("media_tasks", RECOVER_MEDIA_TASKS)):
                rows = connection.execute(
                    self._text(statement), {"seconds": older_than_seconds}
                ).fetchall()
                recovered[name] = len(rows)
        return recovered

    def dispose(self) -> None:
        self._engine.dispose()


def _as_mapping(value: Any) -> Dict[str, Any]:
    """Read a jsonb column that may arrive decoded or as text.

    psycopg returns jsonb already decoded, but a test double or another driver
    may hand back the string. Accepting both is two lines here and avoids a
    crash whose message would be about types rather than about the job.
    """
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, (bytes, str)):
        return json.loads(value)
    return {}


# ---------------------------------------------------------------------------
# Doing the work
# ---------------------------------------------------------------------------


def _object_store():
    """Build the bucket client, importing it late.

    `engine.storage.object_store` needs boto3 and the pipeline needs torch and
    PIL; importing either at module scope would mean this file could not be
    imported — or tested — without the whole worker dependency set installed.
    The legacy worker (`backend/workers/runner.py`) defers its imports for the
    same reason.
    """
    from engine.storage.object_store import ObjectStore

    return ObjectStore.from_environment()


def run_validation(
    work: ValidationWork, *, control_plane: ControlPlane, store=None, inspector=None
) -> Dict[str, Any]:
    """Inspect an uploaded object and report the verdict.

    The inspection is `engine.core.media_inspection.inspect_object`, the same
    call `validate_upload` makes on Beam, and that sameness is the point: the
    frame counts and durations a local run records have to be the ones the
    pipeline will later read, and reproducing `cv2.VideoCapture`'s numbers
    anywhere else would give a file one tier accepts and another rejects.

    A rejected upload has its object deleted before the verdict is posted,
    matching `engine/beam_app.py`: the bytes failed validation so nothing may
    read them, and the control plane's `MarkValidationFailed` closes the row on
    the assumption that the worker has already removed them.
    """
    if inspector is None:
        # Named `inspector` rather than `inspect` so it cannot be confused with
        # the standard library module of that name.
        from engine.core.media_inspection import inspect_object

        inspector = inspect_object
    if store is None:
        store = _object_store()
    upload = {
        "object_key": work.object_key,
        "kind": work.kind,
        "expected_size": work.expected_size,
    }

    with tempfile.TemporaryDirectory(prefix=f"validate-{work.upload_id}-") as workspace:
        try:
            inspection = inspector(upload, store, Path(workspace))
        except Exception as error:
            reason = f"{type(error).__name__}: {error}"
            try:
                store.delete(work.object_key)
            finally:
                control_plane.upload_rejected(work.upload_id, reason)
            logger.info("upload %s rejected: %s", work.upload_id, reason)
            return {"upload_id": work.upload_id, "state": "rejected", "reason": reason}

    control_plane.upload_validated(
        work.upload_id,
        byte_size=inspection.byte_size,
        checksum=inspection.sha256,
        media_facts=inspection.media_facts,
    )
    logger.info("upload %s available (%d bytes)", work.upload_id, inspection.byte_size)
    return {"upload_id": work.upload_id, "state": "available", "byte_size": inspection.byte_size}


def _pipeline_output(job, results: Dict[str, Any]) -> Path:
    """Find the file the pipeline wrote.

    `run_pipeline` returns "output_video" or "output_image" rather than one
    normalised key, so this reconstructs it the way both existing runners do
    (`_output_path` in `engine/beam_app.py`, `_run_job_pipeline` in
    `backend/workers/runner.py`). Normalising it in the orchestrator instead is
    a small separate cleanup that would let all three callers drop this.
    """
    value = results.get("output_video") or results.get("output_image")
    if value:
        return Path(value)
    is_image = str(job.config.get("hide_mode", "")).startswith("hide_image")
    return job.output_image_path if is_image else job.output_video_path


def _stage_face_reference(config: Dict[str, Any], store, workspace: Path) -> None:
    """Bring an impersonation reference down next to the video.

    The control plane puts the reference's object keys in the job config
    because a worker cannot look up where an upload lives, and the attacks
    resolve from local paths. A key that will not download is logged rather
    than raised: the attack falls back to the untargeted mode it would have
    used with no reference at all, which is a weaker result instead of a lost
    job.
    """
    keys = {
        "embedding": config.get("face_reference_embedding_key"),
        "image": config.get("face_reference_image_key"),
    }
    if not any(keys.values()):
        return

    paths = {}
    for name, key in keys.items():
        if not key:
            continue
        destination = workspace / f"face-reference-{name}{Path(str(key)).suffix}"
        try:
            store.download_file(key, destination)
        except Exception as error:
            logger.warning(
                "could not stage the %s of face reference %s: %s: %s",
                name,
                key,
                type(error).__name__,
                error,
            )
            continue
        paths[name] = str(destination)

    if paths:
        config["face_reference_paths"] = paths


def run_job(work: JobWork, *, control_plane: ControlPlane, store=None, pipeline=None) -> Dict[str, Any]:
    """Run one pipeline job and report it through the job callbacks.

    Failure is reported before it is raised, in every branch. A worker that
    dies without a verdict leaves a user watching a progress bar that will
    never move, and locally there is no reconciler behind it — the failure
    report is the only thing that will ever tell them.
    """
    from engine.jobs import Job

    if store is None:
        store = _object_store()
    if pipeline is None:
        from engine.pipeline.orchestrator import run_pipeline

        pipeline = run_pipeline

    if not work.input_key:
        # Claimed precisely so it could be failed: see `claim_job`.
        error = f"upload_has_no_object:{work.upload_id}"
        control_plane.job_fail(work.job_id, error)
        logger.error("job %s cannot run: %s", work.job_id, error)
        return {"job_id": work.job_id, "state": "failed", "error": error}

    sink = JobProgressSink(control_plane)
    with tempfile.TemporaryDirectory(prefix=f"hidevideo-{work.job_id}-") as workspace:
        job = Job(
            job_id=work.job_id,
            video_id=work.upload_id,
            owner_id=work.owner_id,
            config=dict(work.config),
            workspace_root=Path(workspace),
            attempt_count=work.attempt,
        )
        source = Path(workspace) / "input"
        try:
            store.download_file(work.input_key, source)
            _stage_face_reference(job.config, store, Path(workspace))
            results = pipeline(job, str(source), progress_sink=sink)
        except Exception as error:
            message = f"{type(error).__name__}: {error}"
            control_plane.job_fail(work.job_id, message)
            logger.exception("job %s failed", work.job_id)
            return {"job_id": work.job_id, "state": "failed", "error": message}

        # HV5's content screening can refuse the media outright. That is a
        # policy decision the pipeline has already made and there is no output
        # to upload, so it must not be treated as a completion. It is reported
        # through `/fail` carrying the reason code, because the callback surface
        # has no `blocked` verdict — the schema has the state (migration 0009)
        # but nothing can reach it, which is a real gap and is written up in
        # docs/local-worker.md. Reporting the code at least tells the user their
        # media was refused rather than that the pipeline lost its output file.
        if isinstance(results, dict) and results.get("terminal_state") == "blocked":
            reason = str(results.get("reason_code") or "content_policy_blocked")
            control_plane.job_fail(work.job_id, reason)
            logger.info("job %s blocked by content policy: %s", work.job_id, reason)
            return {"job_id": work.job_id, "state": "blocked", "reason": reason}

        output = _pipeline_output(job, results)
        if not output.is_file():
            error = f"pipeline_output_missing:{output}"
            control_plane.job_fail(work.job_id, error)
            logger.error("job %s produced no output", work.job_id)
            return {"job_id": work.job_id, "state": "failed", "error": error}

        suffix = output.suffix or ".bin"
        object_key = (
            f"results/{work.owner_id}/{work.job_id}/attempt-{work.attempt}/output{suffix}"
        )
        byte_size = output.stat().st_size
        try:
            store.put_file(object_key, output)
        except Exception as error:
            message = f"result_upload_failed:{type(error).__name__}: {error}"
            control_plane.job_fail(work.job_id, message)
            logger.exception("job %s could not store its result", work.job_id)
            return {"job_id": work.job_id, "state": "failed", "error": message}

        digest = hashlib.sha256()
        with output.open("rb") as result_file:
            for chunk in iter(lambda: result_file.read(1024 * 1024), b""):
                digest.update(chunk)

        payload = {
            key: value
            for key, value in results.items()
            if key not in ("output_video", "output_image")
        }
        payload.setdefault("schema_version", 1)
        control_plane.job_complete(
            work.job_id,
            object_key=object_key,
            byte_size=byte_size,
            checksum=digest.hexdigest(),
            payload=payload,
        )
        logger.info("job %s complete (%s, %d bytes)", work.job_id, object_key, byte_size)
        return {"job_id": work.job_id, "state": "completed", "object_key": object_key}


def run_media(work: MediaTaskWork, *, worker_id: str, store=None, runner=None) -> Dict[str, Any]:
    """Run one media task.

    Thin on purpose: `engine.media_tasks.run_media_task` already posts its own
    verdict through the same `/internal/media-tasks/*` callbacks a Beam worker
    uses, and reads `HIDEVIDEO_API_BASE_URL` and `HIDEVIDEO_INTERNAL_API_TOKEN`
    from the environment to do it. Passing a callback in from here would mean a
    second verdict path to keep in step with the first, so this is the one kind
    of work where the local worker and Beam run byte-for-byte the same code.
    """
    if store is None:
        store = _object_store()
    if runner is None:
        from engine.media_tasks import run_media_task

        runner = run_media_task

    with tempfile.TemporaryDirectory(prefix=f"media-{work.task_id}-") as workspace:
        try:
            result = runner(
                task_id=work.task_id,
                kind=work.kind,
                params=dict(work.params),
                worker_id=worker_id,
                object_store=store,
                workspace=Path(workspace),
            )
        except Exception as error:
            # run_media_task has already reported the failure; it re-raises so
            # that Beam retries. There is no Beam here, so the task stays failed
            # and this only has to keep the loop alive.
            logger.error(
                "media task %s (%s) failed: %s: %s",
                work.task_id,
                work.kind,
                type(error).__name__,
                error,
            )
            return {"task_id": work.task_id, "state": "failed"}
    logger.info("media task %s (%s) complete", work.task_id, work.kind)
    return {"task_id": work.task_id, "state": "completed", "result": result}


# ---------------------------------------------------------------------------
# The loop
# ---------------------------------------------------------------------------

# Uploads first, then jobs, then media tasks. Not arbitrary: an upload with no
# verdict cannot become a job at all, so validating is what unblocks the queue,
# and a user waiting on a compression is waiting on something that takes
# seconds while a job takes minutes.
KIND_ORDER = ("uploads", "jobs", "media")


class LocalWorker:
    def __init__(
        self,
        queue: WorkQueue,
        control_plane: ControlPlane,
        *,
        kinds=KIND_ORDER,
        poll_interval: float = 2.0,
        store=None,
    ):
        unknown = sorted(set(kinds) - set(KIND_ORDER))
        if unknown or not kinds:
            # Loud, because the alternative is a worker that starts, polls
            # nothing, logs nothing and looks exactly like an empty queue.
            raise ValueError(
                f"unknown kinds of work {unknown or list(kinds)}; expected a subset of "
                f"{list(KIND_ORDER)}"
            )
        self.queue = queue
        self.control_plane = control_plane
        # Ordered by KIND_ORDER rather than by the command line: which kind
        # unblocks the others is a property of the queue, not something a
        # caller should be able to get wrong by listing them differently.
        self.kinds = tuple(kind for kind in KIND_ORDER if kind in kinds)
        self.poll_interval = poll_interval
        self._external_id = f"local-worker:{control_plane.worker_id}"
        self._store = store

    @property
    def store(self):
        """One bucket client for the process, built on first use.

        Built lazily rather than in the constructor so an idle worker never
        needs boto3 credentials to poll, and so `run_once` can be exercised
        without a bucket at all — which is what makes the loop testable.
        """
        if self._store is None:
            self._store = _object_store()
        return self._store

    def run_once(self) -> bool:
        """Do at most one piece of work. Reports whether it found any."""
        for kind in self.kinds:
            if kind == "uploads":
                work = self.queue.claim_validation()
                if work is not None:
                    run_validation(work, control_plane=self.control_plane, store=self.store)
                    return True
            elif kind == "jobs":
                job = self.queue.claim_job(self._external_id)
                if job is not None:
                    run_job(job, control_plane=self.control_plane, store=self.store)
                    return True
            elif kind == "media":
                task = self.queue.claim_media_task(self._external_id)
                if task is not None:
                    run_media(
                        task, worker_id=self.control_plane.worker_id, store=self.store
                    )
                    return True
        return False

    def run_forever(self, stop) -> None:
        while not stop.is_set():
            try:
                worked = self.run_once()
            except Exception:
                # One bad row must not end the worker. Every kind of work
                # reports its own verdict before raising, so the row is not
                # left silent; sleeping keeps a persistent fault from becoming
                # a busy loop against the database.
                logger.exception("a work item raised past its own verdict")
                worked = False
            if not worked:
                stop.wait(self.poll_interval)


def _log_device() -> None:
    """Say which device the pipeline will pick, if torch is even installed.

    Worth a line at startup because the answer changes how long everything
    takes by an order of magnitude, and a CPU-only machine looking like a hung
    worker is the most likely first impression this file gives. Best-effort: the
    CPU-only modules need no torch, and refusing to start because a diagnostic
    import failed would be absurd.
    """
    try:
        from engine.core.device import get_device

        logger.info("pipeline device: %s", get_device())
    except Exception as error:
        logger.info("could not determine the pipeline device (%s); CPU is the fallback", error)


def build_worker(arguments) -> LocalWorker:
    # Checked first so the one refusal that is a design statement is the first
    # thing a misdirected worker hears. `WorkQueue` checks it again, and that
    # second check is the one that actually enforces it — this one only decides
    # which message comes out when several things are wrong at once.
    require_local_environment()

    base_url = os.environ.get("HIDEVIDEO_API_BASE_URL", "").strip()
    if not base_url:
        raise ValueError(
            "HIDEVIDEO_API_BASE_URL must name the Go control plane, which is the only "
            "thing serving /internal/* — the FastAPI app on :8000 has no such routes and "
            "would 404 every verdict."
        )
    token = os.environ.get("HIDEVIDEO_INTERNAL_API_TOKEN", "").strip()
    if not token:
        raise ValueError(
            "HIDEVIDEO_INTERNAL_API_TOKEN must match the token the control plane was "
            "started with; without it every callback is a 401 and the work is lost."
        )
    worker_id = arguments.worker_id or f"local-{uuid.uuid4().hex[:8]}"
    return LocalWorker(
        WorkQueue(),
        ControlPlane(base_url, token, worker_id),
        kinds=arguments.kinds,
        poll_interval=arguments.poll_interval,
    )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run local work the Beam pools would run.")
    parser.add_argument("--worker-id", default="", help="Identifies this worker in job events.")
    parser.add_argument(
        "--kinds",
        default=",".join(KIND_ORDER),
        help="Comma-separated subset of uploads,jobs,media. Two processes with "
        "disjoint kinds is how to stop a long job delaying validations.",
    )
    parser.add_argument("--poll-interval", type=float, default=2.0)
    parser.add_argument(
        "--once",
        action="store_true",
        help="Do at most one piece of work and exit. For seeing whether it works.",
    )
    parser.add_argument(
        "--recover-after",
        type=int,
        default=3600,
        help="At startup, return work this worker family left in flight for longer "
        "than this many seconds to pending. An hour by default because a CPU-only "
        "pipeline stage can be silent for a long time and there is no reconciler "
        "locally to arbitrate.",
    )
    arguments = parser.parse_args(argv)
    arguments.kinds = tuple(
        item.strip() for item in arguments.kinds.split(",") if item.strip()
    )
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )

    try:
        worker = build_worker(arguments)
    except (NotLocalEnvironment, EnvironmentIsolationError, ValueError) as error:
        # These deserve their own branch: they are the isolation boundary or a
        # missing variable answering, not a bug, and a stack trace would bury
        # the one sentence that says which variable is wrong and why it
        # matters. `build_worker` raises ValueError for nothing else.
        logger.error("%s", error)
        return 2

    _log_device()
    if arguments.recover_after > 0:
        recovered = worker.queue.recover_abandoned(arguments.recover_after)
        if any(recovered.values()):
            logger.info("returned abandoned work to pending: %s", recovered)

    stop = _stop_on_signals()
    try:
        if arguments.once:
            worked = worker.run_once()
            logger.info("found work: %s", worked)
        else:
            logger.info(
                "polling for %s as %s", ",".join(worker.kinds), worker.control_plane.worker_id
            )
            worker.run_forever(stop)
    finally:
        worker.queue.dispose()
    return 0


def _stop_on_signals():
    """Stop on SIGINT/SIGTERM between work items rather than mid-pipeline.

    A `docker compose down` sends SIGTERM, and killing a pipeline halfway
    leaves a job in flight for the startup recovery above to find. Finishing
    the current item first means the ordinary case never needs recovering.
    """
    stop = threading.Event()

    def handle(signum, _frame):
        logger.info("signal %s received; finishing the current item and stopping", signum)
        stop.set()

    for received in (signal.SIGINT, signal.SIGTERM):
        signal.signal(received, handle)
    return stop


if __name__ == "__main__":
    raise SystemExit(main())
