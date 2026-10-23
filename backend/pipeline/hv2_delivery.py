"""Single-pass encoding and delivery validation for Hide Video 2.

HV2 changes decoded BGR frames at bit level.  This module keeps the frame
transform streaming, performs exactly one video encode, and measures the MP4
that is actually delivered instead of claiming success from pre-encode data.
"""

import logging
import math
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

import cv2
import numpy as np

from backend.audio.audio_perturb import AudioPerturber
from backend.core.ffmpeg_path import get_ffmpeg
from backend.core.ffmpeg_encoder import (
    encoder_metadata,
    gpu_acceleration_enabled,
    select_video_encoder,
    video_encoder_options,
)
from backend.core.video_io import (
    extract_audio_wav,
    get_video_info,
    get_video_sar,
    has_audio_stream,
)

logger = logging.getLogger(__name__)


def build_hv2_lossless_ffmpeg_command(
    *,
    ffmpeg_path: str,
    width: int,
    height: int,
    fps: float,
    audio_source: Optional[str],
    output_path: str,
    sar: Optional[str],
) -> List[str]:
    """Build a raw-BGR-to-FFV1 command for an exact laboratory master."""
    command = [
        ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s:v",
        f"{int(width)}x{int(height)}",
        "-r",
        f"{float(fps):.6f}",
        "-i",
        "pipe:0",
    ]
    if audio_source:
        command += ["-i", str(audio_source)]

    command += [
        "-map",
        "0:v:0",
        "-c:v",
        "ffv1",
        "-level",
        "3",
        "-coder",
        "1",
        "-context",
        "1",
        "-g",
        "1",
        "-pix_fmt",
        "bgr0",
    ]
    if sar:
        command += ["-vf", f"setsar={sar.replace(':', '/')}"]
    if audio_source:
        command += ["-map", "1:a:0", "-c:a", "copy", "-shortest"]
    else:
        command += ["-an"]
    command += ["-map_metadata", "-1", "-y", str(output_path)]
    return command


def build_hv2_delivery_from_master_command(
    *,
    ffmpeg_path: str,
    master_path: str,
    output_path: str,
    video_encoder: Optional[str] = None,
) -> List[str]:
    """Build the single lossy transcode from the validated master to MP4."""
    selected_encoder = video_encoder or select_video_encoder(gpu_enabled=gpu_acceleration_enabled())
    return [
        ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(master_path),
        "-map",
        "0:v:0",
        "-map",
        "0:a?",
        *video_encoder_options(selected_encoder),
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "copy",
        "-movflags",
        "+faststart",
        "-map_metadata",
        "-1",
        "-y",
        str(output_path),
    ]


def build_hv2_ffmpeg_command(
    *,
    ffmpeg_path: str,
    width: int,
    height: int,
    fps: float,
    audio_source: Optional[str],
    audio_was_perturbed: bool,
    output_path: str,
    sar: Optional[str],
    video_encoder: Optional[str] = None,
) -> List[str]:
    """Build the one-pass raw-BGR-to-H.264 command used by HV2."""
    selected_encoder = video_encoder or select_video_encoder(gpu_enabled=gpu_acceleration_enabled())
    command = [
        ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s:v",
        f"{int(width)}x{int(height)}",
        "-r",
        f"{float(fps):.6f}",
        "-i",
        "pipe:0",
    ]
    if audio_source:
        command += ["-i", str(audio_source)]

    command += [
        "-map",
        "0:v:0",
        *video_encoder_options(selected_encoder),
        "-pix_fmt",
        "yuv420p",
    ]
    if sar:
        command += ["-vf", f"setsar={sar.replace(':', '/')}"]

    if audio_source:
        command += [
            "-map",
            "1:a:0",
            "-c:a",
            "aac" if audio_was_perturbed else "copy",
            "-shortest",
        ]
    else:
        command += ["-an"]

    command += [
        "-movflags",
        "+faststart",
        "-map_metadata",
        "-1",
        "-y",
        str(output_path),
    ]
    return command


def select_hv2_sample_indices(total_frames: int, limit: int = 8) -> List[int]:
    """Return stable, evenly-spaced frame indices for delivery validation."""
    total = max(int(total_frames), 0)
    count = min(max(int(limit), 1), total)
    if count == 0:
        return []
    if count == 1:
        return [0]
    return [
        int(round(index * (total - 1) / (count - 1)))
        for index in range(count)
    ]


def _prepare_audio_source(
    original_video_path: str,
    temp_dir: Path,
    audio_perturb_config: Optional[dict],
    evidence_out: Optional[dict] = None,
) -> Tuple[Optional[str], bool]:
    if not has_audio_stream(original_video_path):
        if evidence_out is not None and audio_perturb_config and audio_perturb_config.get("enabled"):
            evidence_out.update(status="not_applied", reason="no_audio_stream")
        return None, False
    if not (audio_perturb_config and audio_perturb_config.get("enabled")):
        return original_video_path, False

    original_wav = str(temp_dir / "audio_original.wav")
    if not extract_audio_wav(original_video_path, original_wav):
        raise RuntimeError("HV2 could not extract the audio selected for perturbation")

    perturbed_wav = str(temp_dir / "audio_perturbed.wav")
    perturber = AudioPerturber(
        intensity=audio_perturb_config.get("intensity", 0.5),
        mode=audio_perturb_config.get("mode", "combined"),
        seed=audio_perturb_config.get("seed"),
    )
    applied = perturber.perturb_audio_file(original_wav, perturbed_wav)
    if evidence_out is not None:
        evidence_out.update(perturber.last_report)
    if not applied and perturber.last_report.get("status") == "not_applied":
        return original_video_path, False
    if not applied:
        raise RuntimeError("HV2 audio perturbation was requested but did not complete")
    return perturbed_wav, True


def reconstruct_hv2_streaming(
    *,
    video_path: str,
    output_path: str,
    fps: float,
    apply_fn: Callable[[np.ndarray], np.ndarray],
    original_video_path: Optional[str] = None,
    progress_callback: Optional[Callable] = None,
    progress_base: float = 25.0,
    progress_range: float = 70.0,
    audio_perturb_config: Optional[dict] = None,
    sample_limit: int = 8,
    video_profile: str = "h264",
    prepared_audio_path: Optional[str] = None,
    encoder_metadata_out: Optional[dict] = None,
    audio_metadata_out: Optional[dict] = None,
) -> Tuple[str, List[np.ndarray], List[int]]:
    """Transform frames and feed them straight to one H.264 encoder."""
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise ValueError(f"Cannot open video: {video_path}")

    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    if width <= 0 or height <= 0 or fps <= 0:
        cap.release()
        raise ValueError("HV2 source has invalid video dimensions or frame rate")

    sample_indices = select_hv2_sample_indices(total_frames, sample_limit)
    sample_set: Set[int] = set(sample_indices)
    intended_samples: List[np.ndarray] = []
    temp_dir = Path(tempfile.mkdtemp(prefix="hidevideo-hv2-"))
    process = None
    error_file = None

    try:
        audio_source = None
        audio_was_perturbed = False
        source_for_audio = original_video_path or video_path
        if source_for_audio or prepared_audio_path:
            audio_source, audio_was_perturbed = _prepare_audio_source(
                prepared_audio_path or source_for_audio,
                temp_dir,
                audio_perturb_config,
                audio_metadata_out,
            )

        command_args = {
            "ffmpeg_path": get_ffmpeg(),
            "width": width,
            "height": height,
            "fps": fps,
            "audio_source": audio_source,
            "output_path": output_path,
            "sar": get_video_sar(source_for_audio) if source_for_audio else None,
        }
        if video_profile == "lossless":
            if audio_was_perturbed:
                raise ValueError(
                    "HV2 lossless laboratory master expects an unmodified audio stream"
                )
            command = build_hv2_lossless_ffmpeg_command(**command_args)
        elif video_profile in {"h264", "h264_signature_v1"}:
            command = build_hv2_ffmpeg_command(
                **command_args,
                audio_was_perturbed=audio_was_perturbed,
            )
            if video_profile == "h264_signature_v1":
                command[command.index("-preset") + 1] = (
                    "p5" if command[command.index("-c:v") + 1] == "h264_nvenc" else "medium"
                )
        else:
            raise ValueError(f"Unsupported HV2 video profile: {video_profile}")
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        error_file = tempfile.TemporaryFile(mode="w+b")
        process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=error_file,
        )
        if process.stdin is None:
            raise RuntimeError("HV2 encoder did not expose its frame input")

        frame_index = 0
        last_progress_at = time.monotonic()
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            transformed = apply_fn(frame)
            if transformed.shape[:2] != (height, width):
                transformed = cv2.resize(transformed, (width, height))
            if transformed.dtype != np.uint8:
                transformed = np.clip(transformed, 0, 255).astype(np.uint8)
            if frame_index in sample_set:
                intended_samples.append(transformed.copy())
            try:
                process.stdin.write(np.ascontiguousarray(transformed).tobytes())
            except BrokenPipeError as exc:
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)
                error_file.seek(0)
                stderr = error_file.read().decode("utf-8", errors="replace").strip()
                detail = stderr[-2000:] or "FFmpeg returned no diagnostic output"
                raise RuntimeError(
                    f"HV2 H.264 encoder stopped while receiving frames: {detail}"
                ) from exc

            frame_index += 1
            now = time.monotonic()
            if progress_callback and (
                frame_index == 1
                or frame_index == total_frames
                or now - last_progress_at >= 1.0
            ):
                fraction = frame_index / max(total_frames, 1)
                progress_callback(
                    progress_base + progress_range * 0.9 * fraction,
                    f"Encoding HV2 frame {frame_index}/{total_frames}",
                )
                last_progress_at = now

        if frame_index == 0:
            raise ValueError("HV2 source contains no decodable frames")

        process.stdin.close()
        return_code = process.wait(timeout=300)
        error_file.seek(0)
        stderr = error_file.read().decode("utf-8", errors="replace").strip()
        if return_code != 0:
            raise RuntimeError(
                f"HV2 H.264 encoder failed with exit code {return_code}: {stderr[-2000:]}"
            )
        if not Path(output_path).is_file() or Path(output_path).stat().st_size <= 0:
            raise RuntimeError("HV2 H.264 encoder produced no output file")

        if encoder_metadata_out is not None:
            encoder_metadata_out.update(encoder_metadata(
                command[command.index("-c:v") + 1],
                gpu_enabled=gpu_acceleration_enabled(),
            ))

        if progress_callback:
            progress_callback(
                progress_base + progress_range,
                "HV2 single-pass encoding complete",
            )
        return output_path, intended_samples, sample_indices
    except Exception:
        Path(output_path).unlink(missing_ok=True)
        if process is not None and process.poll() is None:
            process.kill()
            process.wait(timeout=10)
        raise
    finally:
        cap.release()
        if error_file is not None:
            error_file.close()
        shutil.rmtree(temp_dir, ignore_errors=True)


def _read_frames_at_indices(video_path: str, indices: Sequence[int]) -> List[np.ndarray]:
    wanted = set(int(index) for index in indices)
    if not wanted:
        return []
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise ValueError(f"Cannot open video for HV2 validation: {video_path}")
    samples: List[np.ndarray] = []
    last_index = max(wanted)
    try:
        frame_index = 0
        while frame_index <= last_index:
            ok, frame = cap.read()
            if not ok:
                break
            if frame_index in wanted:
                samples.append(frame)
            frame_index += 1
    finally:
        cap.release()
    if len(samples) != len(wanted):
        raise RuntimeError("HV2 final MP4 could not decode all validation frames")
    return samples


def _perceptual_hash(frame: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    resized = cv2.resize(gray, (32, 32), interpolation=cv2.INTER_AREA)
    dct = cv2.dct(resized.astype(np.float32))[:8, :8]
    values = dct.flatten()[1:]
    return values > np.median(values)


def compare_hv2_samples(
    *,
    original_samples: Sequence[np.ndarray],
    intended_samples: Sequence[np.ndarray],
    delivered_samples: Sequence[np.ndarray],
    affect_bits: int,
) -> Dict[str, object]:
    """Compare pre-encode intent with decoded delivery using literal metrics."""
    if not original_samples or not intended_samples or not delivered_samples:
        return {
            "sample_count": 0,
            "effect_status": "not_measured",
            "effect_survived": False,
        }
    if not (
        len(original_samples) == len(intended_samples) == len(delivered_samples)
    ):
        raise ValueError("HV2 validation sample counts do not match")

    mask = (1 << max(1, min(int(affect_bits), 3))) - 1
    retained = 0
    bit_values = 0
    changed_values = 0
    total_values = 0
    absolute_delta = 0.0
    squared_delta = 0.0
    maximum_delta = 0
    hash_distances: List[int] = []

    for original, intended, delivered in zip(
        original_samples,
        intended_samples,
        delivered_samples,
    ):
        if original.shape != intended.shape or intended.shape != delivered.shape:
            raise ValueError("HV2 validation sample dimensions do not match")
        original_i16 = original.astype(np.int16)
        delivered_i16 = delivered.astype(np.int16)
        delta = np.abs(delivered_i16 - original_i16)
        absolute_delta += float(delta.sum())
        squared_delta += float(np.square(delta.astype(np.float64)).sum())
        maximum_delta = max(maximum_delta, int(delta.max(initial=0)))
        changed_values += int(np.count_nonzero(delta))
        total_values += int(delta.size)

        bit_match = (intended & mask) == (delivered & mask)
        retained += int(np.count_nonzero(bit_match))
        bit_values += int(bit_match.size)
        hash_distances.append(
            int(np.count_nonzero(_perceptual_hash(original) != _perceptual_hash(delivered)))
        )

    retention_ratio = retained / max(bit_values, 1)
    if retention_ratio >= 0.75:
        effect_status = "retained"
    elif retention_ratio >= 0.60:
        effect_status = "degraded"
    else:
        effect_status = "not_retained"

    mse = squared_delta / max(total_values, 1)
    psnr = None if mse <= 0 else 20.0 * math.log10(255.0 / math.sqrt(mse))
    return {
        "sample_count": len(delivered_samples),
        "lsb_retention_ratio": round(retention_ratio, 6),
        "changed_value_ratio": round(changed_values / max(total_values, 1), 6),
        "mean_absolute_delta": round(absolute_delta / max(total_values, 1), 6),
        "maximum_absolute_delta": maximum_delta,
        "psnr_db": None if psnr is None else round(psnr, 3),
        "perceptual_hash_hamming_mean": round(float(np.mean(hash_distances)), 3),
        "effect_status": effect_status,
        "effect_survived": retention_ratio >= 0.60,
    }


def validate_hv2_delivery(
    *,
    original_path: str,
    output_path: str,
    sample_indices: Sequence[int],
    intended_samples: Sequence[np.ndarray],
    affect_bits: int,
) -> Dict[str, object]:
    """Validate the final, post-metadata HV2 artifact and its measured effect."""
    output = Path(output_path)
    if not output.is_file() or output.stat().st_size <= 0:
        raise RuntimeError("HV2 output file is missing or empty")

    output_info = get_video_info(output_path)
    if (
        float(output_info.get("duration_sec") or 0) <= 0
        or int(output_info.get("total_frames") or 0) <= 0
        or int(output_info.get("width") or 0) <= 0
        or int(output_info.get("height") or 0) <= 0
    ):
        raise RuntimeError("HV2 output video is not decodable")

    original_info = get_video_info(original_path)
    original_has_audio = has_audio_stream(original_path)
    output_has_audio = has_audio_stream(output_path)
    if original_has_audio and not output_has_audio:
        raise RuntimeError("HV2 audio stream was not preserved")

    duration_delta = abs(
        float(output_info["duration_sec"]) - float(original_info.get("duration_sec") or 0)
    )
    allowed_duration_delta = max(
        1.0,
        float(original_info.get("duration_sec") or 0) * 0.02,
    )
    if duration_delta > allowed_duration_delta:
        raise RuntimeError("HV2 output duration differs materially from the source")

    original_samples = _read_frames_at_indices(original_path, sample_indices)
    delivered_samples = _read_frames_at_indices(output_path, sample_indices)
    effect = compare_hv2_samples(
        original_samples=original_samples,
        intended_samples=intended_samples,
        delivered_samples=delivered_samples,
        affect_bits=affect_bits,
    )
    return {
        "technical_status": "passed",
        "file_size_bytes": output.stat().st_size,
        "duration_sec": round(float(output_info["duration_sec"]), 6),
        "duration_delta_sec": round(duration_delta, 6),
        "resolution": [int(output_info["width"]), int(output_info["height"])],
        "resolution_preserved": (
            int(output_info["width"]) == int(original_info.get("width") or 0)
            and int(output_info["height"]) == int(original_info.get("height") or 0)
        ),
        "audio_expected": original_has_audio,
        "audio_preserved": (not original_has_audio) or output_has_audio,
        **effect,
    }
