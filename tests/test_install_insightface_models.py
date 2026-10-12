import hashlib
import io
import zipfile

from scripts import install_insightface_models


def _archive() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("antelopev2/glintr100.onnx", b"recognition")
        archive.writestr("antelopev2/scrfd_10g_bnkps.onnx", b"detection")
        archive.writestr("antelopev2/not-used.onnx", b"ignored")
    return buffer.getvalue()


def test_install_extracts_only_verified_runtime_artifacts(tmp_path, monkeypatch):
    payload = _archive()
    monkeypatch.setattr(install_insightface_models, "ARCHIVE_SHA256", hashlib.sha256(payload).hexdigest())
    monkeypatch.setattr(install_insightface_models, "ARTIFACTS", {
        "glintr100.onnx": (len(b"recognition"), hashlib.sha256(b"recognition").hexdigest()),
        "scrfd_10g_bnkps.onnx": (len(b"detection"), hashlib.sha256(b"detection").hexdigest()),
    })
    monkeypatch.setattr(
        install_insightface_models,
        "_download",
        lambda _url, target: target.write_bytes(payload),
    )

    installed = install_insightface_models.install(tmp_path)

    assert {path.name for path in installed} == {
        "glintr100.onnx", "scrfd_10g_bnkps.onnx",
    }
    assert (tmp_path / "glintr100.onnx").read_bytes() == b"recognition"
    assert (tmp_path / "scrfd_10g_bnkps.onnx").read_bytes() == b"detection"
    assert not (tmp_path / "not-used.onnx").exists()
