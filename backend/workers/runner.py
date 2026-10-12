"""Standalone single-job GPU worker using R2 files and PostgreSQL leases."""

import logging
import threading
import hashlib
import os
import re
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from backend.workers.workspace import job_workspace
from backend.models.errors import ModelCapabilityUnavailable
from backend.models.worker_readiness import preflight_process_capabilities

logger = logging.getLogger(__name__)


class LeaseLost(RuntimeError):
    pass


@dataclass(frozen=True)
class WorkerCapabilities:
    worker_class: str
    allowed_modules: tuple[str, ...]
    requires_gpu: bool


_WORKER_CLASSES = {
    "cpu-video": WorkerCapabilities(
        "cpu-video", ("hide_video_2", "hide_video_6", "hide_video_7", "media_tools"), False
    ),
    "gpu-video": WorkerCapabilities(
        "gpu-video", ("hide_video_2", "hide_video_7"), True
    ),
    "cpu-audio": WorkerCapabilities("cpu-audio", (), False),
    "model-lab": WorkerCapabilities(
        "model-lab",
        (
            "hide_video_1", "hide_video_3", "hide_video_4", "hide_video_5",
            "hide_image_1", "hide_image_2",
        ),
        True,
    ),
}


def resolve_worker_capabilities(worker_class: str) -> WorkerCapabilities:
    try:
        return _WORKER_CLASSES[str(worker_class)]
    except KeyError as exc:
        raise ValueError("unsupported_worker_class") from exc


def _set_video_acceleration(worker_class):
    if worker_class == "gpu-video":
        os.environ["HIDEVIDEO_GPU_ACCELERATION"] = "1"
    else:
        os.environ.pop("HIDEVIDEO_GPU_ACCELERATION", None)


@contextmanager
def _video_acceleration_environment(worker_class):
    """Scope media acceleration even for directly constructed worker runners."""
    previous = os.environ.get("HIDEVIDEO_GPU_ACCELERATION")
    _set_video_acceleration(worker_class)
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("HIDEVIDEO_GPU_ACCELERATION", None)
        else:
            os.environ["HIDEVIDEO_GPU_ACCELERATION"] = previous


@contextmanager
def _heartbeat(repository, job_id, worker_id, lease_seconds, interval):
    stopped = threading.Event()
    lost = threading.Event()

    def renew():
        while not stopped.wait(interval):
            if not repository.renew_lease(job_id, worker_id, lease_seconds):
                lost.set()
                return

    thread = threading.Thread(target=renew, name=f"lease-{job_id}", daemon=True)
    thread.start()
    try:
        yield lost
    finally:
        stopped.set()
        thread.join(timeout=max(1.0, interval * 2))


@contextmanager
def _capability_inventory_heartbeat(refresh, interval=None):
    if refresh is None:
        yield
        return
    from backend.models.artifact_repository import CAPABILITY_HEARTBEAT_MAX_AGE_SECONDS
    interval = interval or min(60, CAPABILITY_HEARTBEAT_MAX_AGE_SECONDS / 3)
    stopped = threading.Event()

    def renew():
        while not stopped.wait(interval):
            try:
                refresh()
            except Exception:
                logger.warning("Worker capability inventory refresh failed")

    thread = threading.Thread(target=renew, name="capability-inventory", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stopped.set()
        thread.join(timeout=1.0)


class WorkerRunner:
    def __init__(
        self, *, worker_id, job_repository, upload_repository, object_store,
        pipeline, workspace_root=Path("/var/lib/hidevideo/work"),
        empty_device_cache=None, lease_seconds=300, heartbeat_seconds=None,
        readiness=None, worker_class=None, allowed_modules=None,
        model_root=None,
    ):
        if not worker_id.strip():
            raise ValueError("worker_id is required")
        self.worker_id = worker_id
        self.jobs = job_repository
        self.uploads = upload_repository
        self.store = object_store
        self.pipeline = pipeline
        self.workspace_root = Path(workspace_root)
        self.empty_device_cache = empty_device_cache or (lambda: None)
        self.lease_seconds = lease_seconds
        self.heartbeat_seconds = heartbeat_seconds or max(1.0, lease_seconds / 3)
        self.readiness = readiness
        self.worker_class = worker_class
        self.model_root = model_root
        self.allowed_modules = (
            tuple(allowed_modules) if allowed_modules is not None else None
        )

    def _stage_hv7_audio(self, job, workspace):
        if job.config.get("hide_mode") != "hide_video_7":
            return
        upload_id = str(job.config.get("hv7_audio_upload_id") or "")
        record = self.uploads.get(upload_id)
        if (
            not record or not record.get("object_key")
            or not job.owner_id or record.get("owner_id") != job.owner_id
            or record.get("state") != "available"
            or record.get("kind") != "audio"
            or Path(str(record.get("filename", ""))).suffix.lower() != ".mp3"
        ):
            raise FileNotFoundError("hv7_secondary_audio_missing")
        destination = workspace / "hide-audio.mp3"
        self.store.download_file(record["object_key"], destination)
        job.config["_hv7_audio_path"] = str(destination)

    def run_once(self) -> bool:
        if self.readiness is not None and not self.readiness.ready:
            return False
        if self.allowed_modules is None and self.worker_class is None:
            job = self.jobs.claim_next(self.worker_id, self.lease_seconds)
        else:
            job = self.jobs.claim_next(
                self.worker_id,
                self.lease_seconds,
                allowed_modules=self.allowed_modules,
                worker_class=self.worker_class,
            )
        if job is None:
            return False
        # A reclaimed attempt must resolve its own inputs, never a path from
        # another worker or a previously removed workspace.
        job.config.pop("_hv7_audio_path", None)
        try:
            preflight_process_capabilities(
                job.config, distributed=False, repository=None,
                model_root=self.model_root,
                device_class="cpu" if self.worker_class in {"cpu-video", "cpu-audio"} else "gpu",
            )
            with job_workspace(self.workspace_root, job.job_id) as workspace:
                upload = self.uploads.get(job.video_id)
                if not upload or not upload.get("object_key"):
                    raise FileNotFoundError(f"Upload {job.video_id} has no shared object")
                source = workspace / "input"
                self.store.download_file(upload["object_key"], source)
                self._stage_hv7_audio(job, workspace)
                if not self.jobs.renew_lease(job.job_id, self.worker_id, self.lease_seconds):
                    raise LeaseLost(job.job_id)
                # Job.job_dir appends job_id, so anchor it at the workspace's
                # parent to make the active workspace itself the job directory.
                job.workspace_root = workspace.parent
                with _heartbeat(
                    self.jobs, job.job_id, self.worker_id,
                    self.lease_seconds, self.heartbeat_seconds,
                ) as lease_lost:
                    with _video_acceleration_environment(self.worker_class):
                        pipeline_result = self.pipeline(job, source, workspace)
                if lease_lost.is_set():
                    raise LeaseLost(job.job_id)
                if isinstance(pipeline_result, dict):
                    payload = dict(pipeline_result)
                    if payload.get("terminal_state") == "blocked":
                        reason_code = payload.get("reason_code")
                        if reason_code != "content_policy_blocked":
                            raise ValueError("Invalid blocked pipeline result")
                        if not self.jobs.block_owned(
                            job.job_id, self.worker_id, reason_code
                        ):
                            raise LeaseLost(job.job_id)
                        return True
                    output_value = payload.pop("output_path", None)
                    if not output_value:
                        raise ValueError("Pipeline result is missing output_path")
                    output = Path(output_value)
                    artifact_specs = payload.pop("artifacts", [])
                else:
                    output = Path(pipeline_result)
                    payload = {}
                    artifact_specs = []
                payload.setdefault("schema_version", 1)
                payload.setdefault("worker_class", self.worker_class or "legacy")
                workspace_root = workspace.resolve()

                def safe_workspace_file(value, error_code):
                    candidate = Path(value).resolve()
                    try:
                        candidate.relative_to(workspace_root)
                    except ValueError as exc:
                        raise ValueError(error_code) from exc
                    if not candidate.is_file():
                        raise FileNotFoundError(candidate)
                    return candidate

                def checksum(path):
                    digest = hashlib.sha256()
                    with path.open("rb") as result_file:
                        for chunk in iter(lambda: result_file.read(1024 * 1024), b""):
                            digest.update(chunk)
                    return digest.hexdigest()

                output = safe_workspace_file(output, "output_path_outside_workspace")
                suffix = output.suffix or ".bin"
                result_prefix = (
                    f"results/{job.owner_id}/{job.job_id}/attempt-{job.attempt_count}"
                )
                result_key = f"{result_prefix}/output{suffix}"
                uploaded_keys = []
                artifact_records = []
                try:
                    self.store.put_file(result_key, output)
                    uploaded_keys.append(result_key)
                    for artifact in artifact_specs:
                        artifact_id = str(artifact.get("artifact_id", ""))
                        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", artifact_id):
                            raise ValueError("invalid_artifact_id")
                        artifact_path = safe_workspace_file(
                            artifact.get("path", ""), "artifact_path_outside_workspace"
                        )
                        filename = str(artifact.get("filename") or artifact_path.name)
                        if Path(filename).name != filename:
                            raise ValueError("invalid_artifact_filename")
                        artifact_key = (
                            f"{result_prefix}/artifacts/{artifact_id}"
                            f"{artifact_path.suffix or '.bin'}"
                        )
                        self.store.put_file(artifact_key, artifact_path)
                        uploaded_keys.append(artifact_key)
                        artifact_records.append({
                            "artifact_id": artifact_id,
                            "kind": str(artifact.get("kind", "variation")),
                            "filename": filename,
                            "relative_path": artifact_path.relative_to(workspace_root).as_posix(),
                            "object_key": artifact_key,
                            "byte_size": artifact_path.stat().st_size,
                            "checksum": checksum(artifact_path),
                            "state": "available",
                        })
                    if not self.jobs.complete_owned(
                        job.job_id, self.worker_id, result_key=result_key,
                        byte_size=output.stat().st_size, checksum=checksum(output),
                        payload=payload, artifacts=artifact_records,
                    ):
                        raise LeaseLost(job.job_id)
                except Exception:
                    for uploaded_key in reversed(uploaded_keys):
                        try:
                            self.store.delete(uploaded_key)
                        except Exception:
                            logger.warning("Unable to remove incomplete worker artifact %s", uploaded_key)
                    raise
                return True
        except ModelCapabilityUnavailable:
            if not self.jobs.fail_owned(job.job_id, self.worker_id, "model_capability_unavailable"):
                raise LeaseLost(job.job_id)
            return True
        finally:
            job.config.pop("_hv7_audio_path", None)
            self.empty_device_cache()


def _configure_worker_environment(device_index, worker_class="model-lab"):
    capabilities = resolve_worker_capabilities(worker_class)
    _set_video_acceleration(worker_class)
    if capabilities.requires_gpu and device_index is not None:
        os.environ["CUDA_VISIBLE_DEVICES"] = str(device_index)
        from backend.core.model_paths import configure_model_environment
        configure_model_environment()
    else:
        os.environ.pop("CUDA_VISIBLE_DEVICES", None)


def _run_job_pipeline(job, source, workspace, pipeline_runner=None):
    if pipeline_runner is None:
        from backend.pipeline.orchestrator import run_pipeline
        pipeline_runner = run_pipeline
    # The distributed executor owns lifecycle transitions, but progress still
    # belongs in the shared repository so the browser is not stuck at 0%.
    from backend.core.job_manager import job_manager

    def publish_progress(percent, message=""):
        job_manager.update_progress(job.job_id, percent=percent, stage=message)

    result = pipeline_runner(
        job,
        str(source),
        progress_callback=publish_progress,
        manage_job_lifecycle=False,
    )
    if result.get("terminal_state") == "blocked":
        return result
    if not result.get("output_path"):
        result = dict(result)
        result["output_path"] = str(
            job.output_image_path
            if job.config.get("hide_mode", "").startswith("hide_image")
            else job.output_video_path
        )
    return result


def run_worker(worker_id, device_index, stop_event, worker_class="model-lab"):
    """Run one bounded job at a time until systemd requests shutdown."""
    capabilities = resolve_worker_capabilities(worker_class)
    _configure_worker_environment(device_index, worker_class)

    from backend.persistence.database import get_database
    from backend.storage.job_repository import PostgresJobRepository
    from backend.storage.object_store import ObjectStore
    from backend.storage.upload_repository import UploadRepository

    database = get_database()

    pipeline_identity = object()

    def pipeline(job, source, workspace):
        nonlocal pipeline_identity
        if refresh_inventory is not None and job.config.get("hide_mode") in {"hide_video_2", "hide_video_7"}:
            from backend.models.capability_catalog import required_processor_capabilities
            from backend.models.worker_readiness import invalidate_model_caches
            required = tuple(dict.fromkeys((*required_processor_capabilities(job.config),
                                           *job.config.get("_required_model_capabilities", ()))))
            # Reverify after claiming to close release/file-change races. The
            # heartbeat may run during an old-release job; cache invalidation
            # belongs at this serial job boundary, never during that job.
            identity = refresh_inventory(required=required)
            if identity != pipeline_identity:
                invalidate_model_caches()
                pipeline_identity = identity
        return _run_job_pipeline(job, source, workspace)

    store = ObjectStore.from_environment()
    readiness = None
    refresh_inventory = None
    if capabilities.requires_gpu:
        from backend.core.device import empty_cache
    else:
        empty_cache = lambda: None
    # CUDA media workers use FFmpeg/OpenCV, not model-release artifacts.
    if capabilities.worker_class == "model-lab":
        from backend.models.artifact_repository import PostgresModelRepository
        from backend.models.worker_readiness import prepare_worker_models
        readiness = prepare_worker_models(
            worker_id=worker_id,
            object_store=store,
            model_repository=PostgresModelRepository(database),
        )
        if not readiness.ready:
            logger.error("Worker model preparation blocked: %s", readiness.errors)
            return
    else:
        from backend.config import MODELS_DIR
        from backend.models.artifact_repository import PostgresModelRepository
        from backend.models.worker_readiness import record_worker_capabilities
        model_repository = PostgresModelRepository(database)
        inventory_identity = None

        def refresh_inventory(required=()):
            nonlocal inventory_identity
            active_release = model_repository.active_release()
            if active_release is not None:
                inventory_identity = record_worker_capabilities(
                    worker_id=worker_id, model_repository=model_repository,
                    active_release=active_release,
                    root=Path(os.environ.get("ADVERSARIAL_VIDEO_MODEL_DIR") or MODELS_DIR),
                    device_class="gpu" if capabilities.requires_gpu else "cpu",
                    worker_class=capabilities.worker_class,
                    cache_identity=inventory_identity, required=required,
                    invalidate_caches=False,
                )
            elif required:
                from backend.models.errors import ModelCapabilityUnavailable
                raise ModelCapabilityUnavailable(required)
            else:
                inventory_identity = None
            return inventory_identity

        refresh_inventory()
    runner = WorkerRunner(
        worker_id=worker_id,
        job_repository=PostgresJobRepository(database),
        upload_repository=UploadRepository(database),
        object_store=store,
        pipeline=pipeline,
        empty_device_cache=empty_cache,
        readiness=readiness,
        worker_class=capabilities.worker_class,
        allowed_modules=capabilities.allowed_modules,
    )
    with _capability_inventory_heartbeat(refresh_inventory):
        while not stop_event.is_set():
            try:
                worked = runner.run_once()
            except Exception:
                logger.exception("Worker job failed")
                worked = True
            if not worked:
                stop_event.wait(2)
