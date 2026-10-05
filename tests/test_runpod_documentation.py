from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_runpod_guide_covers_safe_scaling_and_rollback() -> None:
    guide = (ROOT / "docs/deployment/RUNPOD_SERVERLESS.md").read_text().lower()
    for required in (
        "runpod_endpoint_id",
        "runpod_api_key",
        "max workers: 1",
        "min workers: 0",
        "scale-to-zero",
        "rollback",
        "canary",
        "contabo",
    ):
        assert required in guide


def test_deployment_plan_records_the_worker_rollout() -> None:
    plan = (ROOT / "docs/superpowers/plans/2026-10-04-contabo-runpod-deployment.md").read_text().lower()
    assert "runpod" in plan
    assert "contabo" in plan
    assert "rollback" in plan
