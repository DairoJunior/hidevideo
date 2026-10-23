"""Video reconstructor: reassemble perturbed frames into MP4 with audio."""

import logging
import shutil
import tempfile
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple

import cv2
import numpy as np

from backend.core.video_io import (
    extract_audio,
    extract_audio_wav,
    get_video_sar,
    mux_audio_video,
    reencode_to_h264,
)

logger = logging.getLogger(__name__)


def save_perturbed_frames(
    frames: List[np.ndarray],
    output_dir: str,
    start_index: int = 0,
):
    """Save perturbed frames to disk as numbered PNG files.

    Args:
        frames: List of BGR numpy frames.
        output_dir: Directory to save frames.
        start_index: Starting frame index for numbering.
    """
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    for i, frame in enumerate(frames):
        filename = output_path / f"frame_{start_index + i:06d}.png"
        cv2.imwrite(str(filename), frame)


def _perturb_audio_if_needed(
    original_video_path: str,
    temp_dir: Path,
    audio_perturb_config: Optional[dict],
    *,
    prepared_audio_path: Optional[str] = None,
) -> Optional[str]:
    """Extract and optionally perturb audio, returning the path to use for muxing.

    Returns:
        Path to audio file (AAC or WAV) to mux, or None if no audio.
    """
    if audio_perturb_config and audio_perturb_config.get("enabled"):
        # Extract as WAV for perturbation
        wav_path = str(temp_dir / "audio_original.wav")
        has_audio = extract_audio_wav(prepared_audio_path or original_video_path, wav_path)

        if has_audio:
            from backend.audio.audio_perturb import AudioPerturber

            perturber = AudioPerturber(
                intensity=audio_perturb_config.get("intensity", 0.5),
                mode=audio_perturb_config.get("mode", "combined"),
            )

            perturbed_wav = str(temp_dir / "audio_perturbed.wav")
            success = perturber.perturb_audio_file(wav_path, perturbed_wav)

            if success:
                logger.info("Audio perturbed successfully")
                return perturbed_wav
            if perturber.last_report.get("status") == "not_applied":
                logger.info(
                    "Audio perturbation not applicable: %s",
                    perturber.last_report.get("reason"),
                )
                return wav_path
            raise RuntimeError("Audio perturbation was requested but did not complete")
        else:
            return prepared_audio_path

    # Preparation only selects the mux input; it must not bypass requested
    # transforms above. Keep the lossless prepared input when disabled or on
    # transform failure instead of trying to copy ALAC into an AAC container.
    if prepared_audio_path:
        return prepared_audio_path

    # No perturbation — extract original audio as AAC
    audio_path = str(temp_dir / "audio.aac")
    has_audio = extract_audio(original_video_path, audio_path)
    return audio_path if has_audio else None


def reconstruct_from_frames(
    frames: List[np.ndarray],
    output_path: str,
    fps: float,
    original_video_path: str = None,
    progress_callback: Optional[Callable] = None,
    progress_base: float = 90.0,
    progress_range: float = 10.0,
    audio_perturb_config: Optional[dict] = None,
    prepared_audio_path: Optional[str] = None,
) -> str:
    """Reconstruct video from perturbed frames and optionally add audio.

    Args:
        frames: List of BGR numpy frames in order.
        output_path: Final output video path.
        fps: Target FPS.
        original_video_path: Original video for audio extraction. None = no audio.
        progress_callback: fn(percent, message).
        progress_base: Starting progress percent.
        progress_range: Progress range for this stage.
        audio_perturb_config: Optional dict with audio perturbation settings
            {"enabled": bool, "intensity": float, "mode": str}.
        prepared_audio_path: Optional private, already-prepared mux input.

    Returns:
        Path to the final video file.
    """
    if not frames:
        raise ValueError("No frames to reconstruct")

    h, w = frames[0].shape[:2]
    temp_dir = Path(tempfile.mkdtemp())

    try:
        # Write video without audio
        video_only_path = str(temp_dir / "video_only.mp4")
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(video_only_path, fourcc, fps, (w, h))

        total = len(frames)
        for i, frame in enumerate(frames):
            if frame.shape[0] != h or frame.shape[1] != w:
                frame = cv2.resize(frame, (w, h))
            writer.write(frame)

            if progress_callback and i % 100 == 0:
                progress = progress_base + progress_range * 0.7 * (i / total)
                progress_callback(progress, f"Writing frame {i}/{total}")

        writer.release()

        if progress_callback:
            progress_callback(progress_base + progress_range * 0.7, "Video written, adding audio...")

        # Detect SAR from original video to preserve aspect ratio
        sar = get_video_sar(original_video_path) if original_video_path else None

        # Add audio from original video, re-encode to H.264 for browsers
        if original_video_path:
            audio_path = _perturb_audio_if_needed(
                original_video_path, temp_dir, audio_perturb_config,
                prepared_audio_path=prepared_audio_path,
            )

            if audio_path:
                final_path = mux_audio_video(video_only_path, audio_path, output_path, sar=sar)
            else:
                final_path = reencode_to_h264(video_only_path, output_path, sar=sar)
        else:
            final_path = reencode_to_h264(video_only_path, output_path)

        if progress_callback:
            progress_callback(progress_base + progress_range, "Video reconstruction complete")

        logger.info(f"Final video: {final_path} ({total} frames at {fps} fps)")
        return final_path

    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def reconstruct_streaming(
    video_path: str,
    output_path: str,
    fps: float,
    apply_fn: Callable[[np.ndarray], np.ndarray],
    original_video_path: str = None,
    progress_callback: Optional[Callable] = None,
    progress_base: float = 70.0,
    progress_range: float = 25.0,
    sample_indices: Set[int] = None,
    audio_perturb_config: Optional[dict] = None,
) -> Tuple[str, List[np.ndarray]]:
    """Stream frames from source, apply transformation, write to output.

    Reads one frame at a time from the source video, applies apply_fn,
    and writes directly to the output. Never holds more than 2 frames in RAM.

    Args:
        video_path: Source video path (to read frames from).
        output_path: Final output video path.
        fps: Target FPS.
        apply_fn: Function that takes a BGR frame and returns perturbed BGR frame.
        original_video_path: Original video for audio extraction (can be same as video_path).
        progress_callback: fn(percent, message).
        progress_base: Starting progress percent.
        progress_range: Progress range for this stage.
        sample_indices: Set of frame indices to collect for verification.
        audio_perturb_config: Optional dict with audio perturbation settings
            {"enabled": bool, "intensity": float, "mode": str}.

    Returns:
        (output_path, sampled_perturbed_frames) tuple.
    """
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise ValueError(f"Cannot open video: {video_path}")

    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    temp_dir = Path(tempfile.mkdtemp())
    sampled_frames = []

    try:
        video_only_path = str(temp_dir / "video_only.mp4")
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(video_only_path, fourcc, fps, (w, h))

        frame_idx = 0
        last_progress_at = time.monotonic()
        while True:
            ret, frame = cap.read()
            if not ret:
                break

            # Apply perturbation
            perturbed = apply_fn(frame)

            # Collect sample if needed
            if sample_indices and frame_idx in sample_indices:
                sampled_frames.append(perturbed.copy())

            # Write directly to output
            if perturbed.shape[0] != h or perturbed.shape[1] != w:
                perturbed = cv2.resize(perturbed, (w, h))
            writer.write(perturbed)

            frame_idx += 1
            now = time.monotonic()
            should_report = (
                frame_idx == 1
                or frame_idx == total_frames
                or now - last_progress_at >= 1.0
            )
            if progress_callback and should_report:
                pct = progress_base + progress_range * 0.7 * (frame_idx / max(total_frames, 1))
                progress_callback(pct, f"Streaming frame {frame_idx}/{total_frames}")
                last_progress_at = now

        writer.release()
        cap.release()

        if progress_callback:
            progress_callback(
                progress_base + progress_range * 0.7,
                "Video written, adding audio...",
            )

        # Detect SAR from original video to preserve aspect ratio
        sar = get_video_sar(original_video_path) if original_video_path else None

        # Add audio, re-encode to H.264 for browsers
        final_path = output_path
        if original_video_path:
            audio_path = _perturb_audio_if_needed(
                original_video_path, temp_dir, audio_perturb_config,
            )
            if audio_path:
                final_path = mux_audio_video(video_only_path, audio_path, output_path, sar=sar)
            else:
                final_path = reencode_to_h264(video_only_path, output_path, sar=sar)
        else:
            final_path = reencode_to_h264(video_only_path, output_path)

        if progress_callback:
            progress_callback(
                progress_base + progress_range,
                "Streaming reconstruction complete",
            )

        logger.info(f"Streaming video: {final_path} ({frame_idx} frames at {fps} fps)")
        return final_path, sampled_frames

    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
