from pathlib import Path
from unittest.mock import patch

from backend.audio.asr_adapters import XLSRAdapter


def test_xlsr_factories_are_offline_only(tmp_path):
    target = tmp_path / "xlsr" / "pt"
    target.mkdir(parents=True)
    calls = []
    class Processor:
        tokenizer = None
    class Model:
        def to(self, device): return self
        def eval(self): return self
    def processor(path, **kwargs): calls.append((path, kwargs)); return Processor()
    def model(path, **kwargs): calls.append((path, kwargs)); return Model()
    with patch("backend.audio.asr_adapters.resolve_asr_readiness") as ready:
        ready.return_value.status = "installed"
        adapter = XLSRAdapter(tmp_path, "pt", processor_factory=processor, model_factory=model)
    assert len(calls) == 2
    assert all(kwargs == {"local_files_only": True} for _, kwargs in calls)
    adapter.close()
    assert adapter.model is None and adapter.processor is None
