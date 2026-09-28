import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def run_verifier(root: Path):
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts/verify_frontend_release.py"), "--root", str(root)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


class FrontendReleaseVerifierTests(unittest.TestCase):
    def _fixture(self):
        temp = tempfile.TemporaryDirectory()
        root = Path(temp.name)
        shutil.copytree(ROOT / "frontend", root / "frontend")
        return temp, root

    def test_current_frontend_passes_release_wiring_and_asset_checks(self):
        completed = run_verifier(ROOT)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("10 módulos conectados", completed.stdout)

    def test_stale_content_hash_is_rejected(self):
        temp, root = self._fixture()
        self.addCleanup(temp.cleanup)
        html_path = root / "frontend/index.html"
        html = html_path.read_text(encoding="utf-8")
        html_path.write_text(html.replace("/css/styles.css?v=", "/css/styles.css?v=000000000000#"), encoding="utf-8")

        completed = run_verifier(root)

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("hash de asset inválido", completed.stdout + completed.stderr)

    def test_module_without_process_button_is_rejected(self):
        temp, root = self._fixture()
        self.addCleanup(temp.cleanup)
        html_path = root / "frontend/index.html"
        html = html_path.read_text(encoding="utf-8")
        html_path.write_text(html.replace('id="btn-process-hv6"', 'id="btn-missing-hv6"'), encoding="utf-8")

        completed = run_verifier(root)

        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("botão de processamento ausente", completed.stdout + completed.stderr)


if __name__ == "__main__":
    unittest.main()
