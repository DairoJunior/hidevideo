"""Beam serverless-GPU task-queue handlers for the adversarial processing engine.

This is the DB-less worker side of the queue contract described in the
rebuild plan: the Go control plane is the sole Postgres writer, and workers
here never open a database connection at all. Beam's own `@task_queue` is the
"real queue" — a genuine distributed queue with retries, a dead-letter path
(via `retries`/`task_policy`), and a `QueueDepthAutoscaler` — so there is no
separate broker to run. The contract is:

    Go API  --.put(job)-->  Beam @task_queue  -->  a handler below
                                                       |
                            downloads input from R2 ---+--- runs engine.pipeline
                            uploads result to R2   <---+--- reports progress/
                                                            completion/failure
                                                            over HTTP to the
                                                            Go API (see
                                                            HttpCallbackProgressSink)

Three separate queues exist so each pulls only the resources its modules
need — this is "workers looking for the resources they need" at the Beam
level (the queue-routing/pool-claim level is the Go control plane's job):

    cpu      hide_video_2, hide_image_1, hide_image_2, compress   — no GPU, no model weights
             plus media_task_cpu: the compress and rescale re-encodes
    cuda     hide_video_1, hide_video_3                            — RTX 4090, full CV/CLIP/YOLO stack
             plus media_task_cuda: the reference-face embedding
    whisper  hide_video_4                                          — RTX 4090, Whisper weights only (~215MB)

Model readiness travels the same way as job state: the gated pools sync and
warm their weights in `on_start` and report each artifact to the control plane
over HTTP (see `engine/models/readiness_reporter.py`), because the table that
records it — `worker_model_inventory` — is one no worker here may write to.

The `face_mode="impersonate"` reference-face lookup used to reach for the
database in the same way, a DB-less worker asking where an upload lives. It
does not any more: the control plane puts the reference's object keys in the
job config, `_stage_face_reference` below brings them down next to the video,
and `engine/attacks/face_reference.py` resolves from those paths — the
`file_store` import survives there only for the desktop build, which has a
local store and no control plane.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import beam
from beam import Image, QueueDepthAutoscaler, Volume

from engine.jobs import Job
from engine.core.media_inspection import inspect_object
from engine.media_tasks import run_media_task
# The readiness reporter lives in engine/models/ rather than beside the other
# callbacks here because this module cannot be imported without beam-client, a
# deploy-only dependency (engine/requirements-beam.txt) that is absent from the
# runtime image and from CI — so a class defined here is a class the test suite
# skips over. The other callbacks are only ever exercised through tests that
# already accept that skip; a fail-closed readiness gate should not be.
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
    """

    def __init__(self, base_url: str, token: str, worker_id: str, timeout: float = 10.0):
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._worker_id = worker_id
        self._timeout = timeout

    def _post(self, path: str, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            f"{self._base_url}{path}",
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._token}",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout):
                pass
        except (urllib.error.URLError, OSError):
            # Progress is best-effort: a dropped callback must never crash a
            # job that would otherwise complete successfully. A timed-out or
            # refused connection can surface as a bare OSError (e.g.
            # socket.timeout) rather than always being wrapped in URLError,
            # so both must be caught. The Go-side
            # reconciler is the backstop for jobs that go quiet.
            pass

    def progress(self, job_id: str, percent: float, stage: str) -> None:
        self._post(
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
    upload stuck in `uploaded_unverified` forever, with nothing able to process
    it. So a failed post raises, which makes Beam retry the whole task; the
    validation is deterministic and the control plane treats a repeated verdict
    as a no-op, so running it twice is safe.
    """

    def __init__(self, base_url: str, token: str, worker_id: str, timeout: float = 15.0):
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._worker_id = worker_id
        self._timeout = timeout

    def _post(self, path: str, payload: dict) -> None:
        request = urllib.request.Request(
            f"{self._base_url}{path}",
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._token}",
            },
        )
        with urllib.request.urlopen(request, timeout=self._timeout):
            pass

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
                # Raises on a failed post, so Beam retries the task. A verdict
                # that never lands strands the upload.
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


def _on_start(pool: str):
    """Runs once per container, before it can claim tasks — the fail-closed
    model-readiness gate. Syncs and warms only the artifacts `pool`'s modules
    need (see `POOL_MODULES` and `ModelManifest.for_modules`), and reports what
    it found to the control plane, which is the only record an operator has of
    what a container is actually running.

    A pool whose modules need no weights (cpu) has nothing to sync and so
    nothing to report; its absence from the operator panel's inventory is
    correct rather than a lost callback.
    """

    def _start():
        worker_id = os.environ.get("HIDEVIDEO_WORKER_ID", f"beam-{pool}-{uuid.uuid4().hex[:8]}")
        release = os.environ.get("HIDEVIDEO_MODEL_RELEASE", "")
        store = ObjectStore.from_environment()
        # Indexed, not `.get()`: a container that cannot say whether it is ready
        # must not start, and a missing callback URL or secret is a deploy
        # mistake that should surface here rather than as a fleet that silently
        # reports nothing.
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

    return _start


# Container images per pool — the whole point of splitting these three
# queues is that the cpu pool never pulls in CUDA or ~2GB of model weights.
_CPU_IMAGE = Image(
    python_packages=[
        "numpy==2.0.2", "opencv-python-headless==4.13.0.92", "pillow==12.3.0",
        "scipy==1.13.1",
        # engine/core/ffmpeg_path.py looks for a system ffmpeg and falls back
        # to this one. Neither image had either, so every re-encode — the
        # pipeline's as much as media_tasks' — would have found nothing to run.
        "imageio-ffmpeg==0.6.0",
    ],
)
_CUDA_IMAGE = Image(
    python_packages=[
        "torch==2.13.0", "torchvision==0.28.0", "ultralytics==8.4.14",
        "numpy==2.0.2", "opencv-python-headless==4.13.0.92", "pillow==12.3.0",
        "scipy==1.13.1", "imageio-ffmpeg==0.6.0",
    ],
)
_WHISPER_IMAGE = Image(
    python_packages=[
        "torch==2.13.0", "openai-whisper==20250625", "numpy==2.0.2",
        "opencv-python-headless==4.13.0.92",
    ],
)

_MODEL_VOLUME_CPU = Volume(name="hidevideo-models-cpu", mount_path="/data/model_weights")
_MODEL_VOLUME_CUDA = Volume(name="hidevideo-models-cuda", mount_path="/data/model_weights")
_MODEL_VOLUME_WHISPER = Volume(name="hidevideo-models-whisper", mount_path="/data/model_weights")


@beam.task_queue(
    app="hidevideo-cpu",
    cpu=2,
    memory="4Gi",
    image=_CPU_IMAGE,
    volumes=[_MODEL_VOLUME_CPU],
    on_start=_on_start("cpu"),
    autoscaler=QueueDepthAutoscaler(max_containers=8, tasks_per_container=1, min_containers=0),
    keep_warm_seconds=10,
    timeout=600,
    retries=3,
)
def process_cpu(job_id: str, owner_id: str, video_id: str, input_key: str, config: dict, attempt: int = 0):
    worker_id = os.environ.get("HIDEVIDEO_WORKER_ID", "beam-cpu")
    return _run_job(
        job_id=job_id, owner_id=owner_id, video_id=video_id,
        input_key=input_key, config=config, attempt=attempt, worker_id=worker_id,
    )


@beam.task_queue(
    app="hidevideo-cpu",
    cpu=2,
    memory="4Gi",
    image=_CPU_IMAGE,
    # No model volume and no readiness gate: validation probes a file, it does
    # not run a model, so making it wait on a weight sync would delay every
    # upload for nothing.
    autoscaler=QueueDepthAutoscaler(max_containers=8, tasks_per_container=1, min_containers=0),
    keep_warm_seconds=30,
    # Bounded by the largest upload the API admits plus its probe, not by a
    # pipeline run.
    timeout=300,
    retries=3,
)
def validate_upload(upload_id: str, object_key: str, kind: str, expected_size: int):
    worker_id = os.environ.get("HIDEVIDEO_WORKER_ID", "beam-cpu")
    return _validate_upload(
        upload_id=upload_id, object_key=object_key, kind=kind,
        expected_size=expected_size, worker_id=worker_id,
    )


@beam.task_queue(
    app="hidevideo-cpu",
    cpu=2,
    memory="4Gi",
    image=_CPU_IMAGE,
    # No model volume and no readiness gate: an ffmpeg re-encode runs no model,
    # so waiting on a weight sync would delay every compression for nothing.
    autoscaler=QueueDepthAutoscaler(max_containers=8, tasks_per_container=1, min_containers=0),
    keep_warm_seconds=30,
    # Bounded by a re-encode of the largest upload the API admits, not by a
    # pipeline run.
    timeout=900,
    retries=3,
)
def media_task_cpu(task_id: str, kind: str, params: dict):
    """compress and rescale: ffmpeg, no GPU, no weights."""
    worker_id = os.environ.get("HIDEVIDEO_WORKER_ID", "beam-cpu")
    with tempfile.TemporaryDirectory(prefix=f"media-{task_id}-") as workspace:
        return run_media_task(
            task_id=task_id, kind=kind, params=params, worker_id=worker_id,
            object_store=ObjectStore.from_environment(), workspace=Path(workspace),
        )


@beam.task_queue(
    app="hidevideo-cuda",
    gpu="RTX4090",
    gpu_count=1,
    cpu=2,
    memory="8Gi",
    image=_CUDA_IMAGE,
    volumes=[_MODEL_VOLUME_CUDA],
    # Unlike the ffmpeg kinds this one *is* a model, so it takes the same
    # readiness gate the cuda pipeline pool takes — an embedding produced by a
    # container with the wrong weights would not match the ones the attack
    # compares it against.
    on_start=_on_start("cuda"),
    autoscaler=QueueDepthAutoscaler(max_containers=2, tasks_per_container=1, min_containers=0),
    keep_warm_seconds=10,
    # A single forward pass over one photo. The budget is the cold start.
    timeout=300,
    retries=3,
)
def media_task_cuda(task_id: str, kind: str, params: dict):
    """reference_face: the detector and the face network, so torch and weights."""
    worker_id = os.environ.get("HIDEVIDEO_WORKER_ID", "beam-cuda")
    with tempfile.TemporaryDirectory(prefix=f"media-{task_id}-") as workspace:
        return run_media_task(
            task_id=task_id, kind=kind, params=params, worker_id=worker_id,
            object_store=ObjectStore.from_environment(), workspace=Path(workspace),
        )


@beam.task_queue(
    app="hidevideo-cuda",
    gpu="RTX4090",
    gpu_count=1,
    cpu=4,
    memory="16Gi",
    image=_CUDA_IMAGE,
    volumes=[_MODEL_VOLUME_CUDA],
    on_start=_on_start("cuda"),
    autoscaler=QueueDepthAutoscaler(max_containers=4, tasks_per_container=1, min_containers=0),
    keep_warm_seconds=10,
    timeout=1800,
    retries=3,
)
def process_cuda(job_id: str, owner_id: str, video_id: str, input_key: str, config: dict, attempt: int = 0):
    worker_id = os.environ.get("HIDEVIDEO_WORKER_ID", "beam-cuda")
    return _run_job(
        job_id=job_id, owner_id=owner_id, video_id=video_id,
        input_key=input_key, config=config, attempt=attempt, worker_id=worker_id,
    )


@beam.task_queue(
    app="hidevideo-whisper",
    gpu="RTX4090",
    gpu_count=1,
    cpu=2,
    memory="8Gi",
    image=_WHISPER_IMAGE,
    volumes=[_MODEL_VOLUME_WHISPER],
    on_start=_on_start("whisper"),
    autoscaler=QueueDepthAutoscaler(max_containers=2, tasks_per_container=1, min_containers=0),
    keep_warm_seconds=10,
    timeout=1800,
    retries=3,
)
def process_whisper(job_id: str, owner_id: str, video_id: str, input_key: str, config: dict, attempt: int = 0):
    worker_id = os.environ.get("HIDEVIDEO_WORKER_ID", "beam-whisper")
    return _run_job(
        job_id=job_id, owner_id=owner_id, video_id=video_id,
        input_key=input_key, config=config, attempt=attempt, worker_id=worker_id,
    )
