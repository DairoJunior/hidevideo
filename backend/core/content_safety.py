"""Defensive content screening used before HV5 transformations.

Only aggregate scores are returned. Sampled frames are kept in memory only for
the duration of the classifier call and are never persisted by this module.
"""

from dataclasses import dataclass
from typing import Callable, Dict, List

import cv2
import numpy as np

from backend.models.nsfw_wrapper import (
    ContentScreeningUnavailable,
    nsfw_classify_strict,
)


@dataclass(frozen=True)
class ContentSafetyResult:
    blocked: bool
    max_score: float
    sampled_frames: int


def sample_video_frames(video_path: str, sample_count: int = 12) -> List[np.ndarray]:
    """Read at most ``sample_count`` evenly spaced frames from a video."""
    if sample_count < 1:
        raise ValueError("sample_count must be positive")

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        cap.release()
        raise ValueError("Cannot open video for content screening")

    frames: List[np.ndarray] = []
    try:
        frame_count = max(int(cap.get(cv2.CAP_PROP_FRAME_COUNT)), 0)
        if frame_count == 0:
            return frames

        count = min(sample_count, frame_count)
        indices = np.linspace(0, frame_count - 1, num=count, dtype=int)
        for index in indices:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(index))
            ok, frame = cap.read()
            if ok and frame is not None:
                frames.append(frame)
        return frames
    finally:
        cap.release()


def screen_video_content(
    video_path: str,
    *,
    threshold: float = 0.85,
    sample_count: int = 12,
    classifier: Callable[[List[np.ndarray]], List[Dict]] = nsfw_classify_strict,
) -> ContentSafetyResult:
    """Classify sparse samples and return a defensive allow/block decision."""
    if not 0.0 <= threshold <= 1.0:
        raise ValueError("threshold must be between zero and one")

    frames = sample_video_frames(video_path, sample_count=sample_count)
    if not frames:
        raise ValueError("Video has no decodable frames for content screening")

    scores = [float(item["nsfw_score"]) for item in classifier(frames)]
    maximum = max(scores, default=0.0)
    return ContentSafetyResult(
        blocked=maximum >= threshold,
        max_score=maximum,
        sampled_frames=len(frames),
    )
