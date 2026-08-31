"""Sequential, offline-only ASR adapters used by HV4."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import torch

from backend.audio.asr_registry import checkpoint_for, resolve_asr_readiness
from backend.core.device import empty_cache


class WhisperAdapter:
    def __init__(self, artifact_root: Path, language: str, *, loader=None):
        readiness = resolve_asr_readiness("whisper", language, artifact_root)
        if readiness.status != "installed":
            raise FileNotFoundError(f"model_artifact_missing:whisper:{language}")
        if loader is None:
            import whisper
            loader = whisper.load_model
        self.language = language
        self.model = loader("base", device="cpu", download_root=str(Path(artifact_root) / "whisper"))

    def transcribe(self, audio: np.ndarray, sample_rate: int = 16000) -> str:
        if sample_rate != 16000:
            raise ValueError("asr_sample_rate_must_be_16000")
        return str(self.model.transcribe(np.asarray(audio, dtype=np.float32), language=self.language, fp16=False).get("text", "")).strip()

    def close(self):
        self.model = None
        empty_cache()


class XLSRAdapter:
    def __init__(self, artifact_root: Path, language: str, *, processor_factory=None, model_factory=None):
        readiness = resolve_asr_readiness("xlsr", language, artifact_root)
        if readiness.status != "installed":
            raise FileNotFoundError(f"model_artifact_missing:xlsr:{language}")
        record = checkpoint_for("xlsr", language)
        artifact_dir = Path(artifact_root) / record["destination"]
        if processor_factory is None or model_factory is None:
            from transformers import AutoModelForCTC, AutoProcessor
            processor_factory = AutoProcessor.from_pretrained
            model_factory = AutoModelForCTC.from_pretrained
        self.processor = processor_factory(str(artifact_dir), local_files_only=True)
        self.model = model_factory(str(artifact_dir), local_files_only=True).to("cpu").eval()

    def transcribe(self, audio: np.ndarray, sample_rate: int = 16000) -> str:
        inputs = self.processor(np.asarray(audio, dtype=np.float32), sampling_rate=sample_rate, return_tensors="pt")
        with torch.inference_mode():
            token_ids = self.model(**inputs).logits.argmax(dim=-1)
        return str(self.processor.batch_decode(token_ids)[0]).strip()

    def encode_target(self, text: str) -> torch.Tensor:
        ids = self.processor.tokenizer(text, add_special_tokens=False).input_ids
        if not ids:
            raise ValueError("xlsr_target_unencodable")
        return torch.tensor(ids, dtype=torch.long)

    def close(self):
        self.model = None
        self.processor = None
        empty_cache()


def load_asr_adapter(model_id: str, language: str, model_root: Path):
    if model_id == "whisper":
        return WhisperAdapter(model_root, language)
    if model_id == "xlsr":
        return XLSRAdapter(model_root, language)
    raise ValueError(f"unsupported_asr_model:{model_id}")
