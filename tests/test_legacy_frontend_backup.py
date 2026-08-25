import hashlib
import tempfile
import unittest
from pathlib import Path

from scripts.backup_legacy_frontend import create_backup


class LegacyFrontendBackupTests(unittest.TestCase):
    def test_backup_contains_only_frontend_and_verifiable_hashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "frontend"
            source.mkdir()
            (source / "index.html").write_text("hidevideo", encoding="utf-8")
            (source / ".env").write_text("SECRET=value", encoding="utf-8")

            manifest = create_backup(source, root / "backup", "abc123")

            copied = root / "backup" / "frontend" / "index.html"
            self.assertEqual(copied.read_text(encoding="utf-8"), "hidevideo")
            self.assertFalse((root / "backup" / "frontend" / ".env").exists())
            digest = hashlib.sha256(b"hidevideo").hexdigest()
            text = manifest.read_text(encoding="utf-8")
            self.assertIn("commit=abc123", text)
            self.assertIn(f"{digest}  frontend/index.html", text)


if __name__ == "__main__":
    unittest.main()
