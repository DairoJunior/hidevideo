import json

from scripts.import_asr_checkpoint import import_checkpoint


def test_import_records_pinned_revision_and_aggregate_hash(tmp_path):
    def fake_snapshot(**kwargs):
        target = tmp_path / "models" / "xlsr" / kwargs["local_dir"].split("/")[-1]
        local = __import__('pathlib').Path(kwargs["local_dir"])
        (local / "config.json").write_text("{}")
        (local / "preprocessor_config.json").write_text("{}")
        (local / "vocab.json").write_text("{}")
        (local / "model.safetensors").write_bytes(b"weights")
    result = import_checkpoint("xlsr-pt-br", tmp_path / "models", snapshot_downloader=fake_snapshot)
    evidence = json.loads((result / ".hidevideo-artifact.json").read_text())
    assert evidence["revision"] == "c01a4786e7a9d5436f1a8505e0fb8fad89571b06"
    assert len(evidence["sha256"]) == 64
    assert evidence["size_bytes"] > 0
