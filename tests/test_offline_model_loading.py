from pathlib import Path
from unittest.mock import patch

import pytest

from backend.core.model_paths import assert_offline_artifact, resolve_yolo_weight


def test_configured_web_model_dir_rejects_missing_weight(tmp_path):
    with patch.dict("os.environ", {"ADVERSARIAL_VIDEO_MODEL_DIR": str(tmp_path), "MODEL_OFFLINE_REQUIRED": "1"}):
        with pytest.raises(FileNotFoundError, match="model_artifact_missing"):
            resolve_yolo_weight("yolov8n.pt")


def test_offline_artifact_accepts_regular_file(tmp_path):
    artifact = tmp_path / "model.pt"
    artifact.write_bytes(b"model")
    assert assert_offline_artifact(artifact, "test") == artifact
