"""Offline ASR artifact registry and fail-closed readiness checks."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path

from backend.audio.asr_languages import language_by_code


CATALOG_PATH = Path(__file__).resolve().parents[2] / "packaging" / "asr_checkpoints.json"


@dataclass(frozen=True)
class ASRReadiness:
    model_id: str
    language: str
    status: str
    artifact_id: str | None
    size_bytes: int
    message: str

    def public_dict(self) -> dict:
        return asdict(self)


def _records() -> tuple[dict, ...]:
    return tuple(json.loads(CATALOG_PATH.read_text(encoding="utf-8"))["models"])


def checkpoint_for(model_id: str, language: str) -> dict | None:
    for record in _records():
        if record["public_model_id"] == model_id and record["language"] == language:
            return record
    return None


def aggregate_sha256(directory: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in directory.rglob("*") if p.is_file() and p.name != ".hidevideo-artifact.json"):
        digest.update(path.relative_to(directory).as_posix().encode("utf-8"))
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    return digest.hexdigest()


def _verify_checkpoint(record: dict, target: Path) -> ASRReadiness:
    missing = [name for name in ("config.json", "preprocessor_config.json") if not (target / name).is_file()]
    has_tokenizer = any((target / name).is_file() for name in ("vocab.json", "tokenizer.json", "tokenizer_config.json"))
    has_weights = any(target.glob("*.safetensors")) or any(target.glob("*.bin"))
    evidence_path = target / ".hidevideo-artifact.json"
    if missing or not has_tokenizer or not has_weights or not evidence_path.is_file():
        status = "available_to_install" if not target.exists() else "invalid"
        return ASRReadiness("xlsr", record["language"], status, record["artifact_id"], 0, "Checkpoint local ausente ou incompleto.")
    try:
        evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        evidence = {}
    expected = {
        "repository": record["repository"],
        "revision": record["revision"],
        "sha256": aggregate_sha256(target),
    }
    if any(evidence.get(key) != value for key, value in expected.items()):
        return ASRReadiness("xlsr", record["language"], "invalid", record["artifact_id"], 0, "Integridade do checkpoint não confirmada.")
    return ASRReadiness("xlsr", record["language"], "installed", record["artifact_id"], int(evidence.get("size_bytes", 0)), "Validador CTC instalado.")


def resolve_asr_readiness(model_id: str, language: str, model_root: Path) -> ASRReadiness:
    language_by_code(language)
    root = Path(model_root)
    if model_id == "whisper":
        artifact = root / "whisper" / "base.pt"
        return ASRReadiness("whisper", language, "installed" if artifact.is_file() else "available_to_install", "whisper-base", artifact.stat().st_size if artifact.is_file() else 145262807, "Whisper Base local." if artifact.is_file() else "Whisper Base ainda não foi instalado.")
    if model_id != "xlsr":
        raise ValueError(f"unsupported_asr_model:{model_id}")
    record = checkpoint_for("xlsr", language)
    if record is None:
        return ASRReadiness("xlsr", language, "unsupported", None, 0, "Nenhum checkpoint XLS-R/CTC validado para este idioma.")
    return _verify_checkpoint(record, root / record["destination"])
