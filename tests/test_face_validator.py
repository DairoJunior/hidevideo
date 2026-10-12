from types import SimpleNamespace

import numpy as np
import pytest

from backend.models import face_validator


class FakeAnalyzer:
    def __init__(self, embeddings):
        self.embeddings = iter(embeddings)

    def get(self, _frame):
        value = next(self.embeddings)
        if value is None:
            return []
        return [SimpleNamespace(normed_embedding=np.asarray(value), det_score=0.99)]


def test_validator_measures_bounded_source_output_pairs(monkeypatch, tmp_path):
    frames = [np.zeros((4, 4, 3), dtype=np.uint8) for _ in range(4)]
    monkeypatch.setattr(face_validator, "_sample_video_frames", lambda *_args, **_kwargs: frames)
    analyzer = FakeAnalyzer([
        [1.0, 0.0], [1.0, 0.0],
        [0.0, 1.0], [0.0, 1.0],
        [0.8, 0.6], [0.8, 0.6],
        [0.6, 0.8], [0.6, 0.8],
    ])

    result = face_validator.validate_face_video(
        tmp_path / "source.mp4",
        tmp_path / "output.mp4",
        model_root=tmp_path,
        sample_count=4,
        analyzer_factory=lambda *_args, **_kwargs: analyzer,
    )

    assert result["comparison_outcome"] == "measured"
    assert result["sampled_frames"] == 4
    assert result["comparable_faces"] == 4
    assert result["mean_cosine_similarity"] == 1.0


def test_validator_reports_no_comparable_faces(monkeypatch, tmp_path):
    frames = [np.zeros((4, 4, 3), dtype=np.uint8)]
    monkeypatch.setattr(face_validator, "_sample_video_frames", lambda *_args, **_kwargs: frames)
    analyzer = FakeAnalyzer([None, None])

    result = face_validator.validate_face_video(
        tmp_path / "source.mp4",
        tmp_path / "output.mp4",
        model_root=tmp_path,
        sample_count=1,
        analyzer_factory=lambda *_args, **_kwargs: analyzer,
    )

    assert result == {
        "comparison_outcome": "no_comparable_faces",
        "sampled_frames": 1,
        "source_faces": 0,
        "output_faces": 0,
        "comparable_faces": 0,
        "mean_cosine_similarity": None,
    }


def test_validator_rejects_when_no_frame_pair_can_be_sampled(monkeypatch, tmp_path):
    monkeypatch.setattr(face_validator, "_sample_video_frames", lambda *_args, **_kwargs: [])

    with pytest.raises(ValueError, match="face_validator_no_sampled_frames"):
        face_validator.validate_face_video(
            tmp_path / "source.mp4",
            tmp_path / "output.mp4",
            model_root=tmp_path,
            analyzer_factory=lambda *_args, **_kwargs: FakeAnalyzer([]),
        )


def test_analyzer_uses_exact_local_directory_without_download(monkeypatch, tmp_path):
    model_dir = tmp_path / "insightface" / "antelopev2"
    model_dir.mkdir(parents=True)
    for name in ("glintr100.onnx", "scrfd_10g_bnkps.onnx"):
        (model_dir / name).write_bytes(b"onnx")
    calls = {}

    class Analyzer:
        def __init__(self, **kwargs):
            calls["init"] = kwargs

        def prepare(self, **kwargs):
            calls["prepare"] = kwargs

    monkeypatch.setattr(face_validator, "_import_runtime", lambda: (
        SimpleNamespace(FaceAnalysis=Analyzer),
        SimpleNamespace(get_available_providers=lambda: ["CPUExecutionProvider"]),
    ))

    analyzer = face_validator._create_analyzer(model_dir)

    assert isinstance(analyzer, Analyzer)
    assert calls["init"]["name"] == model_dir.resolve()
    assert calls["init"]["allowed_modules"] == ("detection", "recognition")
    assert calls["init"]["providers"] == ["CPUExecutionProvider"]
    assert calls["prepare"] == {"ctx_id": -1, "det_size": (640, 640)}
