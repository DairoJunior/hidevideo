import asyncio

from backend.api.routes_runtime import build_runtime_asr_catalog


def test_asr_catalogue_is_bounded_and_has_priority_first(tmp_path):
    payload = asyncio.run(build_runtime_asr_catalog(model_root=tmp_path))
    assert payload["schema_version"] == 1
    assert [item["code"] for item in payload["languages"][:3]] == ["pt", "en", "es"]
    assert set(payload["languages"][0]["models"]) == {"whisper", "xlsr"}
    assert "repository" not in str(payload)
    assert "destination" not in str(payload)
