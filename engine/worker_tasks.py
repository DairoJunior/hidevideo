"""Provider-neutral remote worker tasks.

The Go control plane remains the sole Postgres writer. Workers download input
from R2, execute compute, upload results, and report authenticated lifecycle
callbacks without ever receiving database credentials. Provider adapters only
translate their queue envelope into the functions in this module.
"""

from __future__ import annotations

import hashlib
import logging
import os
import tempfile
import uuid
from pathlib import Path

from engine.callbacks import CallbackDeliveryError, deliver, deliver_best_effort
from engine.jobs import Job
from engine.core.media_inspection import inspect_object
from engine.media_tasks import run_media_task
# The readiness reporter is provider-neutral and can be exercised without a
# deployment SDK installed.
from engine.models.readiness_reporter import HttpModelRepository
from engine.models.worker_readiness import prepare_worker_models
from engine.pipeline.orchestrator import ProgressSink, run_pipeline
from engine.storage.object_store import ObjectStore

logger = logging.getLogger(__name__)

# Mirrors backend/core/execution_policy.py's per-module resource profiles —
# kept as a separate, small, engine-local map rather than importing that
# (web-only) module, since engine may not import backend.
POOL_MODULES = {
    "cpu": ("hide_video_2", "hide_image_1", "hide_image_2", "compress"),
    "cuda": ("hide_video_1", "hide_video_3", "hide_video_5"),
    "whisper": ("hide_video_4",),
}


class HttpCallbackProgressSink(ProgressSink):
    """Reports progress to the Go control plane over HTTP.

    The worker has no database credentials at all — every lifecycle event
    (progress, completion, failure) is a callback to an API endpoint
    authenticated by a shared secret, never a direct write. Only `progress()`
    is used as a `ProgressSink`; completion/failure go through
    `report_completion`/`report_failure` below instead, once the result's R2
    key and checksum are known (mirroring how the legacy
    `PostgresLeaseProgressSink` in `backend/workers/runner.py` also leaves
    completion to its caller rather than to the sink itself).

    The two kinds of report are delivered differently on purpose. Progress is
    best-effort: losing one costs a bar that moves late. Completion and failure
    are not: losing one means a finished job nothing knows is finished, and
    minutes of GPU thrown away when the reconciler eventually re-dispatches it.
    So those retry, and raise `CallbackDeliveryError` when they cannot land —
    the one exception type these queues ask the worker platform to retry a task for.
    """

    def __init__(self, base_url: str, token: str, worker_id: str, timeout: float = 10.0):
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._worker_id = worker_id
        self._timeout = timeout

    def _post_best_effort(self, path: str, payload: dict) -> None:
        deliver_best_effort(
            f"{self._base_url}{path}", payload, token=self._token, timeout=self._timeout,
        )

    def _post(self, path: str, payload: dict) -> None:
        deliver(f"{self._base_url}{path}", payload, token=self._token, timeout=self._timeout)

    def progress(self, job_id: str, percent: float, stage: str) -> None:
        self._post_best_effort(
            f"/internal/jobs/{job_id}/progress",
            {"worker_id": self._worker_id, "percent": max(0, min(100, percent)), "stage": stage},
        )

    def completed(self, job_id: str, results: dict) -> None:
        pass

    def failed(self, job_id: str, error_message: str) -> None:
        pass

    def report_completion(self, job_id: str, *, object_key: str, byte_size: int, checksum: str, payload: dict) -> None:
        self._post(
            f"/internal/jobs/{job_id}/complete",
            {
                "worker_id": self._worker_id,
                "object_key": object_key,
                "byte_size": byte_size,
                "checksum": checksum,
                "payload": payload,
            },
        )

    def report_failure(self, job_id: str, error_message: str) -> None:
        self._post(
            f"/internal/jobs/{job_id}/fail",
            {"worker_id": self._worker_id, "error": error_message[:4000]},
        )


class UploadValidationCallback:
    """Reports an upload's validation verdict to the Go control plane.

    Unlike progress, this one is *not* best-effort. Progress that goes missing
    is cosmetic — the next report supersedes it — but a lost verdict leaves the
    upload in `uploaded_unverified` with nothing able to process it, until the
    reconciler's validation sweep asks again.

    So a post that cannot be delivered retries, and then raises
    `CallbackDeliveryError` — the type `retry_for` names, which is what makes
    the worker platform run the task again rather than record it as failed. Running it twice
    is safe: the validation is deterministic, and the control plane answers a
    verdict for an upload that has already moved on with a 200 and
    `applied: false`.
    """

    def __init__(self, base_url: str, token: str, worker_id: str, timeout: float = 15.0):
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._worker_id = worker_id
        self._timeout = timeout

    def _post(self, path: str, payload: dict) -> None:
        deliver(f"{self._base_url}{path}", payload, token=self._token, timeout=self._timeout)

    def validated(self, upload_id: str, *, byte_size: int, checksum: str, media_facts: dict) -> None:
        self._post(
            f"/internal/uploads/{upload_id}/validated",
            {
                "worker_id": self._worker_id,
                "byte_size": byte_size,
                "checksum": checksum,
                "media_facts": media_facts,
            },
        )

    def rejected(self, upload_id: str, reason: str) -> None:
        self._post(
            f"/internal/uploads/{upload_id}/rejected",
            {"worker_id": self._worker_id, "reason": reason[:500]},
        )


def _validate_upload(*, upload_id: str, object_key: str, kind: str, expected_size: int, worker_id: str) -> dict:
    """Inspect an uploaded object and report the verdict.

    This is the work that used to run inside the completion request: download
    the object, confirm it is the size that was declared, hash it, check its
    magic bytes against the declared extension, and probe it with the same
    OpenCV/PIL the pipeline will use. It moved here because it is compute, and
    because the numbers it produces have to be the ones the pipeline sees —
    reproducing `cv2.VideoCapture`'s frame counts anywhere else would mean a
    file one tier accepts and another rejects.

    A rejected upload has its object deleted: the bytes failed validation, so
    nothing may read them, and leaving them costs storage.
    """
    callback = UploadValidationCallback(
        base_url=os.environ["HIDEVIDEO_API_BASE_URL"],
        token=os.environ["HIDEVIDEO_INTERNAL_API_TOKEN"],
        worker_id=worker_id,
    )
    store = ObjectStore.from_environment()
    upload = {"object_key": object_key, "kind": kind, "expected_size": int(expected_size)}

    with tempfile.TemporaryDirectory(prefix=f"validate-{upload_id}-") as workspace:
        try:
            inspection = inspect_object(upload, store, Path(workspace))
        except Exception as error:
            reason = f"{type(error).__name__}: {error}"
            try:
                store.delete(object_key)
            finally:
                # Retries, then raises CallbackDeliveryError if it still cannot
                # land — which is what `retry_for` makes the worker platform run the task again
                # for. A verdict that never lands leaves the upload unverified
                # until the reconciler's validation sweep asks again.
                callback.rejected(upload_id, reason)
            return {"upload_id": upload_id, "state": "rejected", "reason": reason}

    callback.validated(
        upload_id,
        byte_size=inspection.byte_size,
        checksum=inspection.sha256,
        media_facts=inspection.media_facts,
    )
    return {"upload_id": upload_id, "state": "available", "byte_size": inspection.byte_size}


def _progress_sink(worker_id: str) -> HttpCallbackProgressSink:
    return HttpCallbackProgressSink(
        base_url=os.environ["HIDEVIDEO_API_BASE_URL"],
        token=os.environ["HIDEVIDEO_INTERNAL_API_TOKEN"],
        worker_id=worker_id,
    )


def _output_path(job: Job, results: dict) -> Path:
    # run_pipeline's results dict carries "output_video" or "output_image",
    # not a single normalized key — reconstruct it the same way the legacy
    # worker's `_run_job_pipeline` does (backend/workers/runner.py). Fixing
    # the orchestrator to always return "output_path" directly is a small,
    # separate cleanup that both callers could then drop.
    value = results.get("output_video") or results.get("output_image")
    if value:
        return Path(value)
    is_image = job.config.get("hide_mode", "").startswith("hide_image")
    return job.output_image_path if is_image else job.output_video_path


def _stage_face_reference(config: dict, store, workspace: Path) -> None:
    """Bring an impersonation reference down next to the video.

    `face_mode="impersonate"` needs the embedding the reference-face task
    produced, and the ensemble path needs the photo itself. The control plane
    puts both object keys in the config, because a worker holding no database
    credentials cannot look up where an upload lives — and until this existed
    the attacks tried to, through a module a DB-less worker has no business
    importing (see engine/attacks/face_reference.py).

    A key that will not download is not fatal. The attack falls back to the
    untargeted mode it would have used with no reference at all, which is a
    weaker result rather than a lost job.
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
        destination = workspace / f"face-reference-{name}{Path(key).suffix}"
        try:
            store.download_file(key, destination)
        except Exception as error:
            # Logged, not raised: see the docstring.
            logger.warning(
                "Could not stage the %s of face reference %s: %s: %s",
                name, key, type(error).__name__, error,
            )
            continue
        paths[name] = str(destination)

    if paths:
        config["face_reference_paths"] = paths


def _run_job(*, job_id: str, owner_id: str, video_id: str, input_key: str, config: dict, attempt: int, worker_id: str) -> dict:
    sink = _progress_sink(worker_id)
    store = ObjectStore.from_environment()
    with tempfile.TemporaryDirectory(prefix=f"hidevideo-{job_id}-") as workspace:
        job = Job(
            job_id=job_id, video_id=video_id, owner_id=owner_id,
            config=config, workspace_root=Path(workspace), attempt_count=attempt,
        )
        source = Path(workspace) / "input"
        store.download_file(input_key, source)
        _stage_face_reference(job.config, store, Path(workspace))

        try:
            results = run_pipeline(job, str(source), progress_sink=sink)
        except Exception as error:
            sink.report_failure(job_id, f"{type(error).__name__}: {error}")
            raise

        output = _output_path(job, results)
        if not output.is_file():
            error = f"pipeline_output_missing:{output}"
            sink.report_failure(job_id, error)
            raise FileNotFoundError(error)

        suffix = output.suffix or ".bin"
        object_key = f"results/{owner_id}/{job_id}/attempt-{attempt}/output{suffix}"
        store.put_file(object_key, output)

        digest = hashlib.sha256()
        with output.open("rb") as result_file:
            for chunk in iter(lambda: result_file.read(1024 * 1024), b""):
                digest.update(chunk)

        payload = {k: v for k, v in results.items() if k not in ("output_video", "output_image")}
        payload.setdefault("schema_version", 1)
        sink.report_completion(
            job_id, object_key=object_key, byte_size=output.stat().st_size,
            checksum=digest.hexdigest(), payload=payload,
        )
        return {"object_key": object_key, "byte_size": output.stat().st_size, "checksum": digest.hexdigest()}


def _prepare_pool(pool: str) -> dict:
    """Runs once per container, before it can claim tasks — the fail-closed
    model-readiness gate. Syncs and warms only the artifacts `pool`'s modules
    need (see `POOL_MODULES` and `ModelManifest.for_modules`), and reports what
    it found to the control plane, which is the only record an operator has of
    what a container is actually running.

    A pool whose modules need no weights (cpu) has nothing to sync and so
    nothing to report; its absence from the operator panel's inventory is
    correct rather than a lost callback.

    Called once by a provider adapter before it accepts work in a container.
    """
    worker_id = os.environ.get("HIDEVIDEO_WORKER_ID", f"worker-{pool}-{uuid.uuid4().hex[:8]}")
    store = ObjectStore.from_environment()
    # All three indexed, not `.get()`: a container that cannot say whether it is
    # ready must not start, and a missing callback URL, shared secret or release
    # is a deploy mistake that should surface here rather than as a fleet that
    # silently reports nothing.
    #
    # HIDEVIDEO_MODEL_RELEASE must not have a default, and specifically not
    # either of the two that look reasonable. It used to default to `""`, which
    # turned an unset variable into `active_release_mismatch` at the gate below
    # — the symptom of an image built against the wrong release, so the operator
    # is sent to rebuild an image that was correct while every job sits queued.
    # Defaulting to the manifest's own release would be worse: the comparison
    # exists precisely because the release and the image are set independently
    # (see `HttpModelRepository.active_release`), so a default read off the
    # manifest compares it to itself and can never fail.
    release = os.environ["HIDEVIDEO_MODEL_RELEASE"]
    readiness = prepare_worker_models(
        worker_id=worker_id,
        object_store=store,
        model_repository=HttpModelRepository(
            base_url=os.environ["HIDEVIDEO_API_BASE_URL"],
            token=os.environ["HIDEVIDEO_INTERNAL_API_TOKEN"],
            release=release,
        ),
        modules=POOL_MODULES[pool],
    )
    if not readiness.ready:
        raise RuntimeError(f"model_readiness_blocked:{pool}:{readiness.errors}")
    return {"worker_id": worker_id, "pool": pool}


# Named hooks keep startup behavior explicit for each resource profile.
def on_start_cpu() -> dict:
    return _prepare_pool("cpu")


def on_start_cuda() -> dict:
    return _prepare_pool("cuda")


def on_start_whisper() -> dict:
    return _prepare_pool("whisper")
