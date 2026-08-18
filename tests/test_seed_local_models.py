import hashlib
import json
import tempfile
import unittest
import subprocess
import sys
from pathlib import Path


def artifact_fixture(root: Path, payload: bytes, *, declared_size=None, sha256=None):
    source = root / "source"
    model = source / "nested" / "model.bin"
    model.parent.mkdir(parents=True)
    model.write_bytes(payload)
    manifest = root / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "release": "test-release",
                "models": [
                    {
                        "id": "test-model",
                        "version": "test-release",
                        "source": "unused",
                        "destination": "nested/model.bin",
                        "r2_key": "models/releases/test-release/nested/model.bin",
                        "sha256": sha256 or hashlib.sha256(payload).hexdigest(),
                        "size_bytes": len(payload) if declared_size is None else declared_size,
                        "required": True,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    return manifest, source


class SeedLocalModelsTests(unittest.TestCase):
    def test_cli_can_be_executed_directly_from_repository_root(self):
        result = subprocess.run(
            [sys.executable, "scripts/seed_local_models.py", "--help"],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_seed_copies_only_verified_manifest_artifacts(self):
        from scripts.seed_local_models import seed_models

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            manifest, source = artifact_fixture(root, b"verified")
            destination = root / "destination"
            self.assertEqual(seed_models(manifest, source, destination), 1)
            self.assertEqual((destination / "nested/model.bin").read_bytes(), b"verified")

    def test_wrong_size_does_not_replace_active_file(self):
        from scripts.seed_local_models import seed_models

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            manifest, source = artifact_fixture(root, b"short", declared_size=99)
            active = root / "destination/nested/model.bin"
            active.parent.mkdir(parents=True)
            active.write_bytes(b"active")
            with self.assertRaisesRegex(ValueError, "size"):
                seed_models(manifest, source, root / "destination")
            self.assertEqual(active.read_bytes(), b"active")

    def test_wrong_sha_leaves_no_partial_destination(self):
        from scripts.seed_local_models import seed_models

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            manifest, source = artifact_fixture(root, b"tampered", sha256="0" * 64)
            destination = root / "destination"
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                seed_models(manifest, source, destination)
            self.assertFalse(list(destination.rglob("*.partial")))

    def test_missing_source_is_reported_without_network_fallback(self):
        from scripts.seed_local_models import seed_models

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            manifest, source = artifact_fixture(root, b"verified")
            (source / "nested/model.bin").unlink()
            with self.assertRaisesRegex(FileNotFoundError, "test-model"):
                seed_models(manifest, source, root / "destination")


if __name__ == "__main__":
    unittest.main()
