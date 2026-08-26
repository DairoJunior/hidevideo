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
import logging
import os
import tempfile
import uuid
from pathlib import Path

import beam
from beam import Image, QueueDepthAutoscaler, Volume

from engine.callbacks import CallbackDeliveryError, deliver, deliver_best_effort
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

    The two kinds of report are delivered differently on purpose. Progress is
    best-effort: losing one costs a bar that moves late. Completion and failure
    are not: losing one means a finished job nothing knows is finished, and
    minutes of GPU thrown away when the reconciler eventually re-dispatches it.
    So those retry, and raise `CallbackDeliveryError` when they cannot land —
    the one exception type these queues ask Beam to retry a task for.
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
    Beam run the task again rather than record it as failed. Running it twice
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
                # land — which is what `retry_for` makes Beam run the task again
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

    Called only by the three `on_start_*` functions below, which is a shape the
    Beam SDK forces rather than a preference — see the comment on them.
    """
    worker_id = os.environ.get("HIDEVIDEO_WORKER_ID", f"beam-{pool}-{uuid.uuid4().hex[:8]}")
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


# One module-level hook per pool, rather than the `_on_start(pool)` factory
# these replace. Beam serialises an `on_start=` callable as
# `<module>:<function.__name__>` and the container resolves it by importing the
# module and looking that name up — `_map_callable_to_attr` in
# beta9/abstractions/base/runner.py. A closure returned by a factory therefore
# serialises to `engine.beam_app:_start`, which is not an attribute of this
# module, and every gated container crash-loops before it claims a task.
# Nothing in a factory's signature warns about that, so `tests/
# test_beam_deployment.py` asserts that every `on_start=` in this file names a
# function defined at module level, and does it by reading the source, which is
# the only way to check it without beam-client installed.
#
# The module half of that name is `os.path.relpath(module.__file__,
# start=os.getcwd())`, so `beam deploy` has to run from the repository root or
# the hook resolves against a module path that does not exist either.
def on_start_cpu() -> dict:
    return _prepare_pool("cpu")


def on_start_cuda() -> dict:
    return _prepare_pool("cuda")


def on_start_whisper() -> dict:
    return _prepare_pool("whisper")


# Every environment variable the handlers and the readiness gate read, as the
# names of Beam secrets. `secrets=` is the only thing that puts them in a
# container, so a queue that omits this list is a queue whose handlers raise on
# their first line: `get_r2_settings()` raises ValueError naming whichever R2
# value is absent, and the three `HIDEVIDEO_*` reads are indexed, so a KeyError.
#
# Every queue takes the whole list rather than a per-pool subset. The gated
# pools need the R2 credentials in `on_start` to sync weights and the API pair
# to report what they warmed; the ungated ones need the same credentials to move
# a job's bytes. Nothing here is read by only some pools.
#
# `HIDEVIDEO_MODEL_RELEASE` is not a secret and is in this list anyway, because
# `secrets=` is the only channel that carries a value an operator sets: `env=`
# values are written in this file, and one written here would be pinned to the
# same commit as the manifest it is supposed to be an independent check on.
#
# `HIDEVIDEO_API_BASE_URL` must name the Fly hostname directly, not the public
# one. The callbacks all live under `/internal/*`, which is deliberately not
# routed at the edge.
#
# Create them once per Beam workspace, before the first deploy:
#
#     beam secret create R2_ENDPOINT_URL          https://<account-id>.r2.cloudflarestorage.com
#     beam secret create R2_BUCKET                hidevideo-media
#     beam secret create R2_ACCESS_KEY_ID         <r2 token id>
#     beam secret create R2_SECRET_ACCESS_KEY     <r2 token secret>
#     beam secret create HIDEVIDEO_API_BASE_URL   https://<app>.fly.dev
#     beam secret create HIDEVIDEO_INTERNAL_API_TOKEN <the value Fly has>
#     beam secret create HIDEVIDEO_MODEL_RELEASE  <packaging/model_manifest.json's release>
_WORKER_SECRETS = [
    "R2_ENDPOINT_URL",
    "R2_BUCKET",
    "R2_ACCESS_KEY_ID",
    "R2_SECRET_ACCESS_KEY",
    "HIDEVIDEO_API_BASE_URL",
    "HIDEVIDEO_INTERNAL_API_TOKEN",
    "HIDEVIDEO_MODEL_RELEASE",
]

# One constant for the mount path and for the variable that points at it,
# because the sync and the loaders find the weights by two different routes and
# both have to land on the volume:
#
#   - `prepare_worker_models` writes under `ADVERSARIAL_VIDEO_MODEL_DIR`,
#     defaulting to /var/lib/hidevideo/models (engine/models/worker_readiness.py).
#   - every loader resolves through engine/core/model_paths.py, which without
#     that variable falls back to ~/.cache/{whisper,clip,torch,yolo}.
#
# Unset, those are two different container-local directories and neither one is
# the mounted volume — so the gate would re-download every artifact on every
# cold start, into a directory the pipeline does not read.
#
# `MODEL_OFFLINE_REQUIRED` is the other half. Unset, `assert_offline_artifact`
# returns a missing path instead of raising and the loaders fall back to
# fetching weights from a public provider at run time, which is the exact thing
# the manifest and the readiness gate exist to prevent.
_MODEL_MOUNT_PATH = "/data/model_weights"
_MODEL_ENV = {
    "ADVERSARIAL_VIDEO_MODEL_DIR": _MODEL_MOUNT_PATH,
    "MODEL_OFFLINE_REQUIRED": "1",
}

# Container images per pool. The split exists so the cpu pool does not pay for
# CUDA or for ~2GB of weights, but it is worth being exact about what it can
# buy: importing this module reaches `torch` at module level, through
# engine.pipeline.orchestrator -> engine.pipeline.classifier ->
# engine.models.yolo_wrapper, and Beam imports this module in every container to
# find the handler. `HttpCallbackProgressSink` subclasses `ProgressSink` from
# that same orchestrator, so the import cannot be deferred into the handlers
# without moving `ProgressSink` to a module of its own.
#
# So torch is not optional in any image. What the cpu image avoids is the CUDA
# build of it: PyPI's linux wheel bundles the nvidia runtime, while the same
# version from PyTorch's cpu index is roughly an order of magnitude smaller.
# That install has to be a shell command rather than an entry in
# `python_packages`, because it needs its own `--index-url`. The two GPU images
# take the PyPI build, since a cpu-only torch on a pool that asks for an RTX
# 4090 would run on the CPU of a container being billed for a GPU.
_TORCH_VERSION = "2.13.0"
_TORCH_CPU_INSTALL = (
    "pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu "
    f"torch=={_TORCH_VERSION}"
)

# Read by every handler in this file: `ObjectStore.from_environment()` for the
# job's bytes, and `_prepare_pool` for the weights. `engine/storage/
# object_store.py` imports boto3 inside `_build_client` rather than at module
# level, so leaving it out of an image surfaces as every task failing rather
# than as a container that will not start — which is the slower way to find out.
_BOTO3 = "boto3==1.43.55"
# engine/core/ffmpeg_path.py looks for a system ffmpeg and falls back to this
# one. Without either, every re-encode finds nothing to run: the pipeline's, the
# media tasks', and the audio extraction that `engine/audio/asr_attack.py` does
# before it can hand a waveform to whisper.
_FFMPEG = "imageio-ffmpeg==0.6.0"

_CPU_IMAGE = Image(
    python_packages=[
        "numpy==2.0.2", "opencv-python-headless==4.13.0.92", "pillow==12.3.0",
        "scipy==1.13.1", _FFMPEG, _BOTO3,
    ],
).add_commands([_TORCH_CPU_INSTALL])
_CUDA_IMAGE = Image(
    python_packages=[
        f"torch=={_TORCH_VERSION}", "torchvision==0.28.0", "ultralytics==8.4.14",
        "numpy==2.0.2", "opencv-python-headless==4.13.0.92", "pillow==12.3.0",
        "scipy==1.13.1", _FFMPEG, _BOTO3,
    ],
)
_WHISPER_IMAGE = Image(
    python_packages=[
        # The CUDA build here, from PyPI, exactly as the cuda image takes it:
        # this pool asks for an RTX 4090, and whisper on a cpu-only torch would
        # run on the CPU of a container being billed for a GPU. It is also
        # openai-whisper's own dependency, so leaving it implicit would install
        # whichever build pip resolved to rather than the pinned one.
        f"torch=={_TORCH_VERSION}", "openai-whisper==20250625", "numpy==2.0.2",
        # pillow is not whisper's: importing this module reaches PIL through
        # engine.core.media_inspection -> engine.core.image_safety, so without
        # it the whisper container cannot import its own handler.
        "opencv-python-headless==4.13.0.92", "pillow==12.3.0",
        _FFMPEG, _BOTO3,
    ],
)

_MODEL_VOLUME_CPU = Volume(name="hidevideo-models-cpu", mount_path=_MODEL_MOUNT_PATH)
_MODEL_VOLUME_CUDA = Volume(name="hidevideo-models-cuda", mount_path=_MODEL_MOUNT_PATH)
_MODEL_VOLUME_WHISPER = Volume(name="hidevideo-models-whisper", mount_path=_MODEL_MOUNT_PATH)


# What `retries=3` covers, and what it does not.
#
# It is not "three attempts at anything that goes wrong". Beam's runner asks for
# a retry only when the raised exception's type appears in `retry_for`, and the
# comparison is `type(error) is listed` — an exact match, not `isinstance`. With
# `retry_for` unset, `retries` covers container-level death only: an OOM kill, a
# SIGKILL, a heartbeat that stops. Every application exception is terminal.
#
# That mattered, because three docstrings in this repository claimed a failed
# callback would make Beam retry the task, and none of it was true: an
# undeliverable verdict marked the task failed and left the job, upload or media
# task waiting for the reconciler.
#
# So the list names exactly one type. `CallbackDeliveryError` is raised by
# `engine/callbacks.py` when the control plane could not be reached after its
# own retries — which is the one failure where running the whole task again is
# the only way to find out whether the work landed. Everything else stays
# terminal on purpose: an unreadable file fails the same way the second time,
# and re-running a pipeline job to re-learn that costs GPU minutes.
#
# It must not be widened to a base class. `Exception` here would catch nothing
# at all, because no exception's type *is* `Exception`, and a list that looks
# like a catch-all while matching nothing is worse than an empty one.
_RETRY_FOR = [CallbackDeliveryError]


# `app=` and `name=` are different things, and only one of them separates
# deployments. `app` is a grouping — several queues can and do share one — while
# `name` is the deployment, taken from this argument or from `--name` on the
# command line and from nothing else (`deploy()` in beta9/abstractions/
# mixins.py). Three queues here share `app="hidevideo-cpu"` and two share
# `app="hidevideo-cuda"`, so without a distinct `name=` each they either land on
# one deployment or the deploy stops on "You must specify an app name". Each
# name is also what the deployment's URL is built from, so it is the value that
# has to match the `HIDEVIDEO_BEAM_URL_*` the Go control plane is given.
@beam.task_queue(
    app="hidevideo-cpu",
    name="hidevideo-process-cpu",
    cpu=2,
    memory="4Gi",
    image=_CPU_IMAGE,
    volumes=[_MODEL_VOLUME_CPU],
    secrets=_WORKER_SECRETS,
    env=_MODEL_ENV,
    on_start=on_start_cpu,
    autoscaler=QueueDepthAutoscaler(max_containers=8, tasks_per_container=1, min_containers=0),
    keep_warm_seconds=10,
    timeout=600,
    retries=3,
    retry_for=_RETRY_FOR,
)
def process_cpu(job_id: str, owner_id: str, video_id: str, input_key: str, config: dict, attempt: int = 0):
    worker_id = os.environ.get("HIDEVIDEO_WORKER_ID", "beam-cpu")
    return _run_job(
        job_id=job_id, owner_id=owner_id, video_id=video_id,
        input_key=input_key, config=config, attempt=attempt, worker_id=worker_id,
    )


@beam.task_queue(
    app="hidevideo-cpu",
    name="hidevideo-validate-upload",
    cpu=2,
    memory="4Gi",
    image=_CPU_IMAGE,
    secrets=_WORKER_SECRETS,
    # No model volume and no readiness gate: validation probes a file, it does
    # not run a model, so making it wait on a weight sync would delay every
    # upload for nothing. No `env=_MODEL_ENV` either, for the same reason —
    # pointing a container at a mount it does not have would be a lie in the
    # environment, and this one has nothing to read there.
    autoscaler=QueueDepthAutoscaler(max_containers=8, tasks_per_container=1, min_containers=0),
    keep_warm_seconds=30,
    # Bounded by the largest upload the API admits plus its probe, not by a
    # pipeline run.
    timeout=300,
    retries=3,
    retry_for=_RETRY_FOR,
)
def validate_upload(upload_id: str, object_key: str, kind: str, expected_size: int):
    worker_id = os.environ.get("HIDEVIDEO_WORKER_ID", "beam-cpu")
    return _validate_upload(
        upload_id=upload_id, object_key=object_key, kind=kind,
        expected_size=expected_size, worker_id=worker_id,
    )


@beam.task_queue(
    app="hidevideo-cpu",
    name="hidevideo-media-cpu",
    cpu=2,
    memory="4Gi",
    image=_CPU_IMAGE,
    secrets=_WORKER_SECRETS,
    # No model volume and no readiness gate: an ffmpeg re-encode runs no model,
    # so waiting on a weight sync would delay every compression for nothing.
    autoscaler=QueueDepthAutoscaler(max_containers=8, tasks_per_container=1, min_containers=0),
    keep_warm_seconds=30,
    # Bounded by a re-encode of the largest upload the API admits, not by a
    # pipeline run.
    timeout=900,
    retries=3,
    retry_for=_RETRY_FOR,
)
def media_task_cpu(task_id: str, kind: str, params: dict):
    """compress and rescale: ffmpeg, no GPU, no weights."""
    worker_id = os.environ.get("HIDEVIDEO_WORKER_ID", "beam-cpu")
    with tempfile.TemporaryDirectory(prefix=f"media-{task_id}-") as workspace:
        return run_media_task(
            task_id=task_id, kind=kind, params=params, worker_id=worker_id,
            object_store=ObjectStore.from_environment(), workspace=Path(workspace),
        )


# The three GPU queues below sum their `max_containers` to the concurrent-GPU
# cap of the plan this deploys on — 1 + 3 + 1 against the Developer plan's 5.
# Over that, the excess does not queue politely: it surfaces as
# `concurrency_limit_reached` with nothing in the task payload to say so. The
# pipeline pool takes the largest share because it is the only one whose tasks
# are measured in minutes. Raising the plan's cap means raising these too, and
# the pipeline pool is where the first spare container should go.
@beam.task_queue(
    app="hidevideo-cuda",
    name="hidevideo-media-cuda",
    gpu="RTX4090",
    gpu_count=1,
    cpu=2,
    memory="8Gi",
    image=_CUDA_IMAGE,
    volumes=[_MODEL_VOLUME_CUDA],
    secrets=_WORKER_SECRETS,
    env=_MODEL_ENV,
    # Unlike the ffmpeg kinds this one *is* a model, so it takes the same
    # readiness gate the cuda pipeline pool takes — an embedding produced by a
    # container with the wrong weights would not match the ones the attack
    # compares it against.
    on_start=on_start_cuda,
    autoscaler=QueueDepthAutoscaler(max_containers=1, tasks_per_container=1, min_containers=0),
    keep_warm_seconds=10,
    # A single forward pass over one photo. The budget is the cold start.
    timeout=300,
    retries=3,
    retry_for=_RETRY_FOR,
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
    name="hidevideo-process-cuda",
    gpu="RTX4090",
    gpu_count=1,
    cpu=4,
    memory="16Gi",
    image=_CUDA_IMAGE,
    volumes=[_MODEL_VOLUME_CUDA],
    secrets=_WORKER_SECRETS,
    env=_MODEL_ENV,
    on_start=on_start_cuda,
    autoscaler=QueueDepthAutoscaler(max_containers=3, tasks_per_container=1, min_containers=0),
    keep_warm_seconds=10,
    timeout=1800,
    retries=3,
    retry_for=_RETRY_FOR,
)
def process_cuda(job_id: str, owner_id: str, video_id: str, input_key: str, config: dict, attempt: int = 0):
    worker_id = os.environ.get("HIDEVIDEO_WORKER_ID", "beam-cuda")
    return _run_job(
        job_id=job_id, owner_id=owner_id, video_id=video_id,
        input_key=input_key, config=config, attempt=attempt, worker_id=worker_id,
    )


@beam.task_queue(
    app="hidevideo-whisper",
    name="hidevideo-process-whisper",
    gpu="RTX4090",
    gpu_count=1,
    cpu=2,
    memory="8Gi",
    image=_WHISPER_IMAGE,
    volumes=[_MODEL_VOLUME_WHISPER],
    secrets=_WORKER_SECRETS,
    env=_MODEL_ENV,
    on_start=on_start_whisper,
    autoscaler=QueueDepthAutoscaler(max_containers=1, tasks_per_container=1, min_containers=0),
    keep_warm_seconds=10,
    timeout=1800,
    retries=3,
    retry_for=_RETRY_FOR,
)
def process_whisper(job_id: str, owner_id: str, video_id: str, input_key: str, config: dict, attempt: int = 0):
    worker_id = os.environ.get("HIDEVIDEO_WORKER_ID", "beam-whisper")
    return _run_job(
        job_id=job_id, owner_id=owner_id, video_id=video_id,
        input_key=input_key, config=config, attempt=attempt, worker_id=worker_id,
    )
