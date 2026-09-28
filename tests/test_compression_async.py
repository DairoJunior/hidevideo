from pathlib import Path


def test_compression_does_not_block_async_event_loop():
    source = (Path(__file__).resolve().parents[1] / "backend/api/routes_upload.py").read_text(
        encoding="utf-8"
    )
    assert "result = await asyncio.to_thread(" in source
    assert "subprocess.run, cmd" in source
