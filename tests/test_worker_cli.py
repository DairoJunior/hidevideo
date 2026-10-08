"""Operator-facing worker CLI and GPU deployment documentation contract."""

import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]


def worker_cli(*args):
    env = os.environ.copy()
    env.pop("HIDEVIDEO_ENV_FILE", None)
    return subprocess.run(
        [sys.executable, "-m", "backend.workers.cli", *args],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=20,
    )


def test_worker_help_advertises_gpu_and_existing_cpu_choices():
    result = worker_cli("--help")
    assert result.returncode == 0, result.stderr
    for choice in ("gpu-video", "cpu-video", "cpu-audio", "model-lab"):
        assert choice in result.stdout
    assert "--device-index" in result.stdout


def test_worker_rejects_unknown_class_before_starting_worker():
    result = worker_cli("--worker-id", "test-worker", "--worker-class", "gpu-all")
    assert result.returncode == 2
    assert "invalid choice" in result.stderr
    assert "gpu-video" in result.stderr


def test_environment_example_documents_opt_in_and_cpu_fallback():
    example = (ROOT / ".env.example").read_text()
    assert "# WORKER_CLASS=gpu-video" in example
    assert "# HIDEVIDEO_GPU_ACCELERATION=1" in example
    assert "cpu-video" in example
    assert "libx264" in example


@pytest.mark.parametrize("script", ["gerar_guia_completo.py", "gerar_doc_modelos.py"])
def test_guides_document_optional_gpu_video_and_actual_encoder(script):
    source = (ROOT / "scripts" / script).read_text()
    for term in ("gpu-video", "h264_nvenc", "libx264", "video_encoder", "worker_class"):
        assert term in source
    assert "HV6, HV7 e Ferramentas de Mídia, são deliberadamente CPU-only" not in source
    assert '"CPU-only; vídeo sem decodificação visual"' not in source


@pytest.mark.parametrize("script", ["gerar_guia_completo.py", "gerar_doc_modelos.py"])
def test_guides_do_not_assign_hv7_to_empty_cpu_audio_capability(script):
    source = (ROOT / "scripts" / script).read_text()
    assert "cpu-audio" not in source
    assert "cpu-video" in source
