"""Offline InsightFace validation for completed HV2/HV7 outputs."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable

import cv2
import numpy as np


_ANALYZER_LOCK = threading.Lock()
_ANALYZERS: dict[str, object] = {}


def _import_runtime():
    from insightface import app
    import onnxruntime

    return app, onnxruntime


def _providers(onnxruntime) -> list[str]:
    available = set(onnxruntime.get_available_providers())
    return [
        provider
        for provider in (
            "CUDAExecutionProvider",
            "CoreMLExecutionProvider",
            "CPUExecutionProvider",
        )
        if provider in available
    ]


def _create_analyzer(model_dir: Path):
    """Load the exact local directory so InsightFace cannot auto-download."""
    model_dir = Path(model_dir).resolve()
    required = (model_dir / "scrfd_10g_bnkps.onnx", model_dir / "glintr100.onnx")
    if not all(path.is_file() for path in required):
        raise FileNotFoundError("face_validator_artifact_missing")
    insightface_app, onnxruntime = _import_runtime()
    providers = _providers(onnxruntime)
    if not providers:
        raise RuntimeError("face_validator_provider_unavailable")
    analyzer = insightface_app.FaceAnalysis(
        name=model_dir,
        allowed_modules=("detection", "recognition"),
        providers=providers,
    )
    analyzer.prepare(
        ctx_id=0 if providers[0] == "CUDAExecutionProvider" else -1,
        det_size=(640, 640),
    )
    return analyzer


def get_face_analyzer(model_dir: Path):
    key = str(Path(model_dir).resolve())
    with _ANALYZER_LOCK:
        analyzer = _ANALYZERS.get(key)
        if analyzer is None:
            analyzer = _create_analyzer(Path(key))
            _ANALYZERS[key] = analyzer
        return analyzer


def unload_face_validator() -> None:
    with _ANALYZER_LOCK:
        _ANALYZERS.clear()


def _sample_indices(frame_count: int, sample_count: int) -> list[int]:
    if frame_count <= 0 or sample_count <= 0:
        return []
    count = min(frame_count, sample_count)
    return sorted({int(round(value)) for value in np.linspace(0, frame_count - 1, count)})


def _sample_video_frames(path: Path, sample_count: int) -> list[np.ndarray]:
    capture = cv2.VideoCapture(str(path))
    try:
        if not capture.isOpened():
            raise ValueError("face_validator_video_unreadable")
        frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        frames = []
        for index in _sample_indices(frame_count, sample_count):
            capture.set(cv2.CAP_PROP_POS_FRAMES, index)
            ok, frame = capture.read()
            if ok and frame is not None:
                frames.append(frame)
        return frames
    finally:
        capture.release()


def _embedding(face) -> np.ndarray | None:
    value = getattr(face, "normed_embedding", None)
    if value is None and isinstance(face, dict):
        value = face.get("normed_embedding")
    if value is None:
        value = getattr(face, "embedding", None)
    if value is None and isinstance(face, dict):
        value = face.get("embedding")
    if value is None:
        return None
    array = np.asarray(value, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(array))
    return array / norm if array.size and norm > 0 else None


def _face_score(face) -> float:
    value = getattr(face, "det_score", None)
    if value is None and isinstance(face, dict):
        value = face.get("det_score", 0)
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _embeddings(analyzer, frame: np.ndarray) -> list[np.ndarray]:
    faces = sorted(analyzer.get(frame), key=_face_score, reverse=True)
    return [embedding for face in faces if (embedding := _embedding(face)) is not None]


def validate_face_video(
    source_path: str | Path,
    output_path: str | Path,
    *,
    model_root: str | Path,
    sample_count: int = 8,
    analyzer_factory: Callable[[Path], object] | None = None,
) -> dict:
    """Compare face embeddings on a bounded, identical sample of both videos."""
    bounded_count = max(1, min(int(sample_count), 16))
    model_dir = Path(model_root) / "insightface" / "antelopev2"
    analyzer = (analyzer_factory or get_face_analyzer)(model_dir)
    source_frames = _sample_video_frames(Path(source_path), bounded_count)
    output_frames = _sample_video_frames(Path(output_path), bounded_count)
    paired_frames = min(len(source_frames), len(output_frames))
    if paired_frames == 0:
        raise ValueError("face_validator_no_sampled_frames")
    similarities = []
    source_faces = 0
    output_faces = 0
    for source_frame, output_frame in zip(
        source_frames[:paired_frames], output_frames[:paired_frames]
    ):
        source_embeddings = _embeddings(analyzer, source_frame)
        output_embeddings = _embeddings(analyzer, output_frame)
        source_faces += len(source_embeddings)
        output_faces += len(output_embeddings)
        if source_embeddings and output_embeddings:
            similarities.append(max(
                float(np.dot(source_embeddings[0], candidate))
                for candidate in output_embeddings
            ))
    return {
        "comparison_outcome": "measured" if similarities else "no_comparable_faces",
        "sampled_frames": paired_frames,
        "source_faces": source_faces,
        "output_faces": output_faces,
        "comparable_faces": len(similarities),
        "mean_cosine_similarity": (
            round(float(np.mean(similarities)), 6) if similarities else None
        ),
    }
