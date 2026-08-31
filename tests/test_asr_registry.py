import json

from backend.audio.asr_registry import resolve_asr_readiness


def test_portuguese_xlsr_is_language_specific_and_offline(tmp_path):
    pending = resolve_asr_readiness("xlsr", "pt", tmp_path)
    assert pending.status == "available_to_install"
    assert pending.artifact_id == "xlsr-pt-br"
    assert resolve_asr_readiness("xlsr", "ja", tmp_path).status == "unsupported"


def test_wrong_language_directory_never_counts_as_ready(tmp_path):
    (tmp_path / "xlsr" / "pt").mkdir(parents=True)
    assert resolve_asr_readiness("xlsr", "es", tmp_path).status != "installed"


def test_checkpoint_requires_verified_evidence(tmp_path):
    target = tmp_path / "xlsr" / "pt"
    target.mkdir(parents=True)
    for name in ("config.json", "preprocessor_config.json", "tokenizer_config.json", "vocab.json"):
        (target / name).write_text("{}")
    (target / "model.safetensors").write_bytes(b"weights")
    (target / ".hidevideo-artifact.json").write_text(json.dumps({"revision": "wrong"}))
    assert resolve_asr_readiness("xlsr", "pt", tmp_path).status == "invalid"


def test_whisper_base_is_the_only_public_whisper_artifact(tmp_path):
    result = resolve_asr_readiness("whisper", "fr", tmp_path)
    assert result.artifact_id == "whisper-base"
    assert result.status == "available_to_install"
