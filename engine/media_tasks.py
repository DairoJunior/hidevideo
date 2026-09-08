"""The short compute that is not a pipeline run.

Three of the product's surfaces used to do their work inside the HTTP request
that asked for them: re-encoding an upload to shrink it, rescaling a finished
result on the way out, and turning a reference photo into a face embedding. A
control plane that dispatches rather than processes cannot answer any of those
synchronously, so each became a task on the same queues the pipeline uses, and
this module is what a worker runs when it picks one up.

DB-less like the rest of the worker side: everything a task needs travels in
its params — the key to read, the key to write — and the verdict goes back over
HTTP to the Go control plane, which is the only thing that writes Postgres.

The one rule that shapes all three: nothing here deletes an object the control
plane's row still points at. A compression writes its output to a *new* key and
says so; moving the upload onto it, and deleting what it replaced, is a
decision only the row's owner can make in the right order.
"""

from __future__ import annotations

import hashlib
import logging
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from engine.callbacks import deliver
from engine.core.ffmpeg_path import get_ffmpeg
from engine.core.video_io import get_video_info, validate_video_facts

logger = logging.getLogger(__name__)

# Bounds the ffmpeg kinds. Runpod's own task timeout is the outer limit; this one
# exists so a pathological input is reported as a failure the user can see
# rather than as a container that vanished.
FFMPEG_TIMEOUT_SECONDS = 600

# Matches the Python route's setting: H.264 at CRF 18 is visually lossless, and
# the whole point of the feature is that the user does not trade quality for
# size.
COMPRESS_CRF = "18"


class MediaTaskCallback:
    """Reports a media task's verdict to the Go control plane.

    Not best-effort, for the same reason the upload verdict is not: a lost
    verdict leaves the task queued with a user watching it, until the
    reconciler's media sweep dispatches it again.

    So a post that cannot be delivered retries, and then raises
    `CallbackDeliveryError` — the type every `@task_queue` names in
    `retry_for`, which is what makes Runpod run the task again rather than record
    it as failed. Running one twice is safe: every kind here is deterministic
    and writes to a key derived from its subject, so it produces the same
    object, and the control plane answers a verdict for a task that has already
    finished with a 200 and `applied: false`.
    """

    def __init__(self, base_url: str, token: str, worker_id: str, timeout: float = 15.0):
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._worker_id = worker_id
        self._timeout = timeout

    def _post(self, path: str, payload: dict) -> None:
        deliver(f"{self._base_url}{path}", payload, token=self._token, timeout=self._timeout)

    def completed(self, task_id: str, result: dict) -> None:
        self._post(
            f"/internal/media-tasks/{task_id}/complete",
            {"worker_id": self._worker_id, "result": result},
        )

    def failed(self, task_id: str, reason: str) -> None:
        self._post(
            f"/internal/media-tasks/{task_id}/fail",
            {"worker_id": self._worker_id, "reason": reason[:500]},
        )


@dataclass(frozen=True)
class Stored:
    object_key: str
    byte_size: int
    checksum: str


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _store(object_store, key: str, path: Path) -> Stored:
    object_store.put_file(key, path)
    return Stored(object_key=key, byte_size=path.stat().st_size, checksum=_sha256(path))


def _run_ffmpeg(arguments: list[str], *, what: str) -> None:
    """Run ffmpeg, turning both kinds of failure into one message.

    stderr is deliberately not passed on to the caller's verdict: it names
    codecs, filters and file paths, and the control plane hands a task's error
    straight to whoever asked. It goes to the log instead, which is where an
    operator can already read everything else about the job.
    """
    command = [get_ffmpeg(), *arguments]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=FFMPEG_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        raise TimeoutError(f"{what}_timeout")
    if result.returncode != 0:
        logger.error("ffmpeg failed during %s: %s", what, (result.stderr or "")[:2000])
        raise RuntimeError(f"{what}_failed")


def compress(*, params: dict, object_store, workspace: Path) -> dict:
    """Re-encode a video smaller, and only claim to have done so if it is.

    The original is never touched. If the re-encode came out no smaller — an
    already-optimised upload, which is common — the output is dropped here and
    the verdict says so, which is exactly what the Python route did before
    deciding whether to replace the stored file.
    """
    input_key = str(params["input_key"])
    output_key = str(params["output_key"])

    source = workspace / f"input{Path(input_key).suffix or '.mp4'}"
    object_store.download_file(input_key, source)
    original_size = source.stat().st_size

    output = workspace / "compressed.mp4"
    _run_ffmpeg([
        "-i", str(source),
        "-c:v", "libx264",
        "-preset", "slow",
        "-crf", COMPRESS_CRF,
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        "-y", str(output),
    ], what="compress")

    if not output.is_file():
        raise RuntimeError("compress_produced_no_output")

    new_size = output.stat().st_size
    original_mb = round(original_size / (1024 * 1024), 2)
    new_mb = round(new_size / (1024 * 1024), 2)

    if new_size >= original_size:
        return {
            "compressed": False,
            "original_size_mb": original_mb,
            "new_size_mb": original_mb,
            "saved_mb": 0,
            "saved_percent": 0,
            "message": "O video ja esta otimizado; nenhuma reducao aplicada.",
        }

    stored = _store(object_store, output_key, output)
    saved_mb = round(original_mb - new_mb, 2)
    saved_percent = round((1 - new_size / original_size) * 100, 1)

    return {
        "compressed": True,
        "object_key": stored.object_key,
        "byte_size": stored.byte_size,
        "checksum": stored.checksum,
        # Re-probed, not carried over: a re-encode changes the bitrate and can
        # move the reported duration by a frame, and the pipeline reads these.
        "media_facts": validate_video_facts(get_video_info(str(output))),
        "original_size_mb": original_mb,
        "new_size_mb": new_mb,
        "saved_mb": saved_mb,
        "saved_percent": saved_percent,
        "message": f"Video compactado: {original_mb} MB -> {new_mb} MB (-{saved_percent}%)",
    }


def rescale(*, params: dict, object_store, workspace: Path) -> dict:
    """Produce a finished result at a different resolution.

    The dimensions arrive as integers the control plane parsed out of a bounded
    ``WxH`` pattern, and are formatted into the filter here rather than passed
    through as text — a scale filter is a small language, and nothing a user
    typed should reach it.
    """
    input_key = str(params["input_key"])
    output_key = str(params["output_key"])
    width = int(params["width"])
    height = int(params["height"])
    if width <= 0 or height <= 0 or width > 9999 or height > 9999:
        raise ValueError("rescale_dimensions_out_of_range")

    source = workspace / f"input{Path(input_key).suffix or '.mp4'}"
    object_store.download_file(input_key, source)

    output = workspace / "scaled.mp4"
    _run_ffmpeg([
        "-i", str(source),
        # force_original_aspect_ratio=decrease then a pad keeps the frame the
        # size that was asked for without stretching anyone's face.
        "-vf", (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1"
        ),
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", "20",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        "-y", str(output),
    ], what="rescale")

    if not output.is_file():
        raise RuntimeError("rescale_produced_no_output")

    stored = _store(object_store, output_key, output)
    return {
        "object_key": stored.object_key,
        "byte_size": stored.byte_size,
        "checksum": stored.checksum,
        "width": width,
        "height": height,
        "filename": str(params.get("filename", "")),
    }


def reference_face(*, params: dict, object_store, workspace: Path) -> dict:
    """Turn a reference photo into the face embedding the attacks compare against.

    The same steps the FastAPI route ran in process — detect, take the largest
    face, expand the box by the 25% margin the attack pipeline uses, normalise,
    embed — moved to a worker because they need torch and the face network.

    The result is a ``.pt`` in the bucket. Nothing about it is written next to
    the image any more: the attacks receive its key through the job config, so
    a DB-less worker never has to look up where a reference lives.
    """
    # Imported here, not at module scope: the ffmpeg kinds run in an image with
    # no torch in it, and importing this at the top would break them.
    import cv2
    import numpy as np
    import torch
    import torch.nn.functional as functional

    from engine.core.device import get_device
    from engine.models.face_wrapper import (
        FACE_INPUT_SIZE,
        FACE_MEAN,
        FACE_STD,
        detect_faces_cv,
        face_forward_with_grad,
    )

    input_key = str(params["input_key"])
    output_key = str(params["output_key"])

    source = workspace / f"reference{Path(input_key).suffix or '.jpg'}"
    object_store.download_file(input_key, source)

    image = cv2.imdecode(np.frombuffer(source.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("reference_unreadable")

    boxes = detect_faces_cv(image)
    if not boxes:
        # A stable reason code rather than a sentence: this is the one failure
        # a user can actually fix, and the client is what phrases it.
        raise ValueError("reference_no_face_detected")

    x1, y1, x2, y2 = max(boxes, key=lambda box: (box[2] - box[0]) * (box[3] - box[1]))
    box_width, box_height = x2 - x1, y2 - y1
    margin_x, margin_y = int(box_width * 0.25), int(box_height * 0.25)
    image_height, image_width = image.shape[:2]
    x1 = max(0, x1 - margin_x)
    y1 = max(0, y1 - margin_y)
    x2 = min(image_width, x2 + margin_x)
    y2 = min(image_height, y2 + margin_y)

    crop = cv2.cvtColor(image[y1:y2, x1:x2], cv2.COLOR_BGR2RGB)
    tensor = torch.from_numpy(crop).float().permute(2, 0, 1).unsqueeze(0) / 255.0

    device = get_device()
    tensor = functional.interpolate(
        tensor.to(device), size=(FACE_INPUT_SIZE, FACE_INPUT_SIZE),
        mode="bilinear", align_corners=False,
    )
    normalised = (tensor - FACE_MEAN.to(device)) / FACE_STD.to(device)

    with torch.no_grad():
        embedding = face_forward_with_grad(normalised)

    local = workspace / "embedding.pt"
    torch.save(embedding.cpu(), str(local))
    stored = _store(object_store, output_key, local)

    return {
        "object_key": stored.object_key,
        "byte_size": stored.byte_size,
        "checksum": stored.checksum,
        "faces_detected": len(boxes),
        "embedding_dim": int(embedding.shape[-1]),
    }


HANDLERS = {
    "compress": compress,
    "rescale": rescale,
    "reference_face": reference_face,
}


def run_media_task(*, task_id: str, kind: str, params: dict, worker_id: str, object_store, workspace: Path) -> dict:
    """Run one task and report its verdict.

    Failure is reported and then re-raised. Reporting first is what a user
    needs — the task stops being "queued" and says why. Re-raising is what the
    platform needs, so the task is marked failed there too and the dashboard
    agrees with the row.

    Note what re-raising does *not* do: it does not ask for a retry. Runpod
    retries only the exception types listed in `retry_for`, and the one type
    listed there is `CallbackDeliveryError` — so a deterministic failure like
    an unreadable file is recorded once, as it should be, and only an
    undeliverable verdict runs the task again.
    """
    callback = MediaTaskCallback(
        base_url=os.environ["HIDEVIDEO_API_BASE_URL"],
        token=os.environ["HIDEVIDEO_INTERNAL_API_TOKEN"],
        worker_id=worker_id,
    )
    handler = HANDLERS.get(kind)
    if handler is None:
        callback.failed(task_id, f"unsupported_media_task:{kind}")
        raise ValueError(f"unsupported_media_task:{kind}")

    try:
        result = handler(params=params, object_store=object_store, workspace=Path(workspace))
    except Exception as error:
        callback.failed(task_id, f"{type(error).__name__}: {error}")
        raise

    callback.completed(task_id, result)
    return result
