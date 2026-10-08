"""Video I/O: frame extraction, video reconstruction, and audio muxing."""

import logging
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Generator, Optional, Tuple

import cv2
import numpy as np

from backend.core.ffmpeg_path import get_ffmpeg
from backend.config import (
    MAX_DECODED_VIDEO_BYTES,
    MAX_VIDEO_DURATION_SEC,
    PROCESSING_MAX_LONG_SIDE,
)

logger = logging.getLogger(__name__)


def get_video_info(video_path: str) -> dict:
    """Extract video metadata."""
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise ValueError(f"Cannot open video: {video_path}")

    fps = cap.get(cv2.CAP_PROP_FPS)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    info = {
        "fps": fps,
        "width": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
        "height": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
        "total_frames": total_frames,
        "duration_sec": total_frames / fps if fps > 0 else 0,
        "codec": int(cap.get(cv2.CAP_PROP_FOURCC)),
    }
    cap.release()
    return info


def has_audio_stream(video_path: str) -> bool:
    """Return whether ffmpeg detects at least one audio stream."""
    try:
        probe = subprocess.run(
            [get_ffmpeg(), "-hide_banner", "-i", video_path],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("audio_stream_probe_failed") from exc
    return bool(re.search(r"Stream\s+#\S+:\s+Audio:", probe.stderr))


def validate_video_facts(info: dict) -> dict:
    fps = float(info.get("fps") or 0)
    width = int(info.get("width") or 0)
    height = int(info.get("height") or 0)
    frames = int(info.get("total_frames") or 0)
    duration = float(info.get("duration_sec") or 0)
    if fps <= 0 or width <= 0 or height <= 0 or frames <= 0 or duration <= 0:
        raise ValueError("Invalid video stream metadata")
    if duration > MAX_VIDEO_DURATION_SEC:
        raise ValueError(f"Video exceeds {MAX_VIDEO_DURATION_SEC} second limit")
    scale = min(1.0, PROCESSING_MAX_LONG_SIDE / max(width, height))
    decoded_bytes = int(width * scale) * int(height * scale) * 3 * frames
    if decoded_bytes > MAX_DECODED_VIDEO_BYTES:
        raise ValueError("Decoded video exceeds processing memory budget")
    return info


def get_video_sar(video_path: str) -> Optional[str]:
    """Detect SAR (Sample Aspect Ratio) from video using ffmpeg.

    Returns:
        SAR as "N:M" string (e.g. "9:16"), or None if SAR is 1:1 or undetectable.
    """
    try:
        result = subprocess.run(
            [get_ffmpeg(), "-i", video_path],
            capture_output=True,
            text=True,
            timeout=15,
        )
        # ffmpeg -i outputs to stderr; look for SAR pattern like [SAR 9:16 DAR 9:16]
        match = re.search(r'\[SAR\s+(\d+:\d+)\s+DAR\s+\d+:\d+\]', result.stderr)
        if match:
            sar = match.group(1)
            if sar != "1:1":
                logger.info(f"Detected SAR {sar} in {video_path}")
                return sar
        return None
    except Exception as e:
        logger.warning(f"SAR detection failed: {e}")
        return None


def extract_frames(
    video_path: str,
    sample_rate: int = 1,
) -> Generator[Tuple[int, np.ndarray], None, None]:
    """Lazily extract frames from a video file.

    Args:
        video_path: Path to the video file.
        sample_rate: Process every Nth frame (1 = every frame).

    Yields:
        (frame_index, frame_bgr) tuples.
    """
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise ValueError(f"Cannot open video: {video_path}")

    frame_idx = 0
    try:
        while True:
            ret, frame = cap.read()
            if not ret:
                break
            if frame_idx % sample_rate == 0:
                yield frame_idx, frame
            frame_idx += 1
    finally:
        cap.release()


def save_frames_to_disk(
    video_path: str,
    output_dir: str,
    sample_rate: int = 1,
) -> Tuple[int, dict]:
    """Extract frames from video and save to disk as PNG files.

    Returns:
        (total_extracted, video_info) tuple.
    """
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    info = get_video_info(video_path)
    count = 0

    for frame_idx, frame in extract_frames(video_path, sample_rate):
        filename = output_path / f"frame_{frame_idx:06d}.png"
        cv2.imwrite(str(filename), frame)
        count += 1

    logger.info(f"Extracted {count} frames to {output_dir}")
    return count, info


def reconstruct_video(
    frames_dir: str,
    output_path: str,
    fps: float,
    width: int,
    height: int,
) -> str:
    """Reconstruct video from numbered frame files.

    Args:
        frames_dir: Directory containing frame_XXXXXX.png files.
        output_path: Output video file path.
        fps: Target frames per second.
        width: Frame width.
        height: Frame height.

    Returns:
        Path to the output video.
    """
    frames_path = Path(frames_dir)
    frame_files = sorted(frames_path.glob("frame_*.png"))

    if not frame_files:
        raise ValueError(f"No frame files found in {frames_dir}")

    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(output_path, fourcc, fps, (width, height))

    try:
        for frame_file in frame_files:
            frame = cv2.imread(str(frame_file))
            if frame is not None:
                if frame.shape[1] != width or frame.shape[0] != height:
                    frame = cv2.resize(frame, (width, height))
                writer.write(frame)
    finally:
        writer.release()

    logger.info(f"Reconstructed video: {output_path} ({len(frame_files)} frames)")
    return output_path


def extract_audio(video_path: str, audio_path: str) -> bool:
    """Extract audio track from video using ffmpeg.

    Returns:
        True if audio was extracted, False if video has no audio.
    """
    try:
        result = subprocess.run(
            [
                get_ffmpeg(),
                "-i", video_path,
                "-vn",
                "-acodec", "copy",
                "-y",
                audio_path,
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if result.returncode == 0 and Path(audio_path).exists():
            logger.info(f"Audio extracted to {audio_path}")
            return True
        else:
            logger.info("No audio track found or extraction failed")
            return False
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        logger.warning(f"Audio extraction failed: {e}")
        return False


def extract_audio_wav(video_path: str, wav_path: str) -> bool:
    """Extract audio track from video as WAV PCM 16-bit.

    Returns:
        True if audio was extracted, False if video has no audio.
    """
    try:
        result = subprocess.run(
            [
                get_ffmpeg(),
                "-i", video_path,
                "-vn",
                "-acodec", "pcm_s16le",
                "-ar", "44100",
                "-y",
                wav_path,
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if result.returncode == 0 and Path(wav_path).exists():
            logger.info(f"Audio extracted as WAV to {wav_path}")
            return True
        else:
            logger.info("No audio track found or WAV extraction failed")
            return False
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        logger.warning(f"WAV audio extraction failed: {e}")
        return False


def reencode_to_h264(input_path: str, output_path: str, sar: Optional[str] = None) -> str:
    """Re-encode video to H.264 for browser compatibility.

    OpenCV's mp4v codec is MPEG-4 Part 2 which browsers don't support.
    This re-encodes to H.264 with faststart for streaming.

    Args:
        input_path: Input video file.
        output_path: Output video file.
        sar: Optional SAR to preserve (e.g. "9:16"). If provided, applies setsar filter.

    Returns:
        Path to the output file.
    """
    try:
        cmd = [
            get_ffmpeg(),
            "-i", input_path,
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-crf", "23",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            "-map_metadata", "-1",
            "-an",
        ]
        if sar:
            cmd += ["-vf", f"setsar={sar.replace(':', '/')}"]
        cmd += ["-y", output_path]

        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if result.returncode != 0:
            raise RuntimeError(f"H.264 re-encode failed: {result.stderr[-2000:]}")
        output = Path(output_path)
        if not output.is_file() or output.stat().st_size == 0:
            raise RuntimeError("H.264 re-encode produced no output file")
        logger.info(f"Re-encoded to H.264: {output_path}" + (f" (SAR={sar})" if sar else ""))
        return output_path
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        raise RuntimeError(f"H.264 re-encode failed: {e}") from e


def mux_audio_video(
    video_path: str,
    audio_path: str,
    output_path: str,
    sar: Optional[str] = None,
) -> str:
    """Combine video with audio, re-encoding to H.264 for browser playback.

    Args:
        video_path: Input video file (video only).
        audio_path: Input audio file.
        output_path: Output video file.
        sar: Optional SAR to preserve (e.g. "9:16"). If provided, applies setsar filter.

    Returns:
        Path to the final output file.
    """
    try:
        cmd = [
            get_ffmpeg(),
            "-i", video_path,
            "-i", audio_path,
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-crf", "23",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-shortest",
            "-movflags", "+faststart",
            "-map_metadata", "-1",
        ]
        if sar:
            cmd += ["-vf", f"setsar={sar.replace(':', '/')}"]
        cmd += ["-y", output_path]

        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if result.returncode != 0:
            raise RuntimeError(f"H.264 audio mux failed: {result.stderr[-2000:]}")
        output = Path(output_path)
        if not output.is_file() or output.stat().st_size == 0:
            raise RuntimeError("H.264 audio mux produced no output file")
        logger.info(f"Audio muxed (H.264): {output_path}" + (f" (SAR={sar})" if sar else ""))
        return output_path
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        raise RuntimeError(f"H.264 audio mux failed: {e}") from e


def create_final_video(
    frames_dir: str,
    original_video_path: str,
    output_path: str,
    fps: float,
    width: int,
    height: int,
) -> str:
    """Full pipeline: reconstruct video from frames and add original audio.

    Returns:
        Path to the final output video with audio.
    """
    temp_dir = Path(tempfile.mkdtemp())
    video_only = str(temp_dir / "video_only.mp4")
    audio_file = str(temp_dir / "audio.aac")

    # Detect SAR from original video to preserve aspect ratio
    sar = get_video_sar(original_video_path)

    # Step 1: Reconstruct video from frames
    reconstruct_video(frames_dir, video_only, fps, width, height)

    # Step 2: Extract audio from original
    has_audio = extract_audio(original_video_path, audio_file)

    if has_audio:
        # Step 3: Mux video + audio (preserving SAR)
        return mux_audio_video(video_only, audio_file, output_path, sar=sar)
    else:
        # No audio — re-encode with SAR
        return reencode_to_h264(video_only, output_path, sar=sar)
