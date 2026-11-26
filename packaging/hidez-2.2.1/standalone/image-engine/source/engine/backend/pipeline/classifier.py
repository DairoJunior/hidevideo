"""Classification pipeline: run YOLO + CLIP on frames."""

import logging
from typing import Any, Callable, Dict, List, Optional

import numpy as np

from backend.models.yolo_wrapper import yolo_classify
from backend.models.clip_wrapper import clip_classify

logger = logging.getLogger(__name__)


def classify_frames(
    frames: List[np.ndarray],
    text_prompts: List[str] = None,
    batch_size: int = 16,
    progress_callback: Optional[Callable] = None,
    progress_base: float = 0.0,
    progress_range: float = 20.0,
) -> Dict[str, List[Dict]]:
    """Run YOLO + CLIP classification on a list of frames.

    Args:
        frames: List of BGR numpy frames.
        text_prompts: Text prompts for CLIP.
        batch_size: Number of frames per batch.
        progress_callback: fn(percent, message) for progress updates.
        progress_base: Starting progress percent.
        progress_range: Progress range for this stage.

    Returns:
        Dict with 'yolo' and 'clip' lists of classification results.
    """
    total = len(frames)
    yolo_results = []
    clip_results = []

    for i in range(0, total, batch_size):
        batch = frames[i:i + batch_size]

        # YOLO classification
        yolo_batch = yolo_classify(batch)
        yolo_results.extend(yolo_batch)

        # CLIP classification
        clip_batch = clip_classify(batch, text_prompts)
        clip_results.extend(clip_batch)

        if progress_callback:
            progress = progress_base + progress_range * min((i + len(batch)) / total, 1.0)
            progress_callback(
                progress,
                f"Classifying frame {i + len(batch)}/{total}",
            )

    return {
        "yolo": yolo_results,
        "clip": clip_results,
    }


def format_classification_summary(results: Dict[str, List[Dict]]) -> Dict[str, Any]:
    """Create a summary of classification results.

    Args:
        results: Output from classify_frames.

    Returns:
        Summary dict with aggregate statistics.
    """
    yolo_results = results["yolo"]
    clip_results = results["clip"]

    # YOLO summary
    total_detections = sum(len(r["classes"]) for r in yolo_results)
    class_counts = {}
    for r in yolo_results:
        for name in r["names"]:
            class_counts[name] = class_counts.get(name, 0) + 1

    # CLIP summary
    label_counts = {}
    for r in clip_results:
        top = r["top_label"]
        label_counts[top] = label_counts.get(top, 0) + 1

    return {
        "total_frames": len(yolo_results),
        "yolo": {
            "total_detections": total_detections,
            "avg_detections_per_frame": total_detections / max(len(yolo_results), 1),
            "class_counts": class_counts,
        },
        "clip": {
            "top_label_counts": label_counts,
            "most_common_label": max(label_counts, key=label_counts.get) if label_counts else None,
        },
    }
