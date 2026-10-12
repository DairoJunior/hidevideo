from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_runpod_image_uses_cuda_and_serverless_handler() -> None:
    dockerfile = (ROOT / "Dockerfile.runpod").read_text()
    assert "nvidia/cuda:" in dockerfile
    assert "python3.12" in dockerfile
    assert "COPY backend/" in dockerfile
    assert "COPY packaging/" in dockerfile
    assert "requirements-runpod.txt" in dockerfile
    assert "deploy/runpod-entrypoint.sh" in dockerfile
    assert "EXPOSE" not in dockerfile


def test_runpod_image_installs_verified_insightface_models() -> None:
    dockerfile = (ROOT / "Dockerfile.runpod").read_text()
    assert "COPY scripts/install_insightface_models.py" in dockerfile
    assert "HIDEVIDEO_FACE_VALIDATOR_ROOT=/opt/hidevideo-bundled-models" in dockerfile
    assert "install_insightface_models.py --destination /opt/hidevideo-bundled-models/insightface/antelopev2" in dockerfile


def test_runpod_entrypoint_execs_handler_without_web_port() -> None:
    entrypoint = (ROOT / "deploy/runpod-entrypoint.sh").read_text()
    assert "exec /opt/venv/bin/python -m backend.runpod.handler" in entrypoint


def test_runpod_requirements_include_runtime_and_handler() -> None:
    requirements = (ROOT / "requirements-runpod.txt").read_text()
    assert "-r requirements.txt" in requirements
    assert "runpod" in requirements.lower()
