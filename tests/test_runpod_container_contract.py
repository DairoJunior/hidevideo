from pathlib import Path


ROOT = Path(__file__).parents[1]


def test_runpod_image_has_cuda_entrypoint_and_handler():
    dockerfile = (ROOT / "Dockerfile.runpod").read_text()
    entrypoint = (ROOT / "deploy/runpod-entrypoint.sh").read_text()
    assert "nvidia/cuda:" in dockerfile
    assert "backend.runpod.handler" in entrypoint
    assert "--gpus" not in dockerfile


def test_compose_passes_runpod_names_without_secret_values():
    compose = (ROOT / "docker-compose.yml").read_text()
    for name in (
        "RUNPOD_ENDPOINT_ID",
        "RUNPOD_API_KEY",
        "RUNPOD_BRIDGE_URL",
        "RUNPOD_BRIDGE_SIGNING_SECRET",
    ):
        assert f"{name}: ${{{name}:-}}" in compose
