import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class DependencyContractTests(unittest.TestCase):
    def test_docker_uses_supported_python(self):
        dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        match = re.search(r"^FROM python:(\d+)\.(\d+)", dockerfile, re.MULTILINE)
        self.assertIsNotNone(match, "Dockerfile must declare an explicit Python version")
        self.assertGreaterEqual(tuple(map(int, match.groups())), (3, 12))

    def test_requirements_do_not_follow_mutable_git_references(self):
        manifests = [ROOT / "requirements.txt", ROOT / "backend" / "requirements.txt"]
        for manifest in manifests:
            content = manifest.read_text(encoding="utf-8")
            for line_number, line in enumerate(content.splitlines(), start=1):
                if "git+" not in line or line.lstrip().startswith("#"):
                    continue
                self.assertRegex(
                    line,
                    r"@[0-9a-fA-F]{40}(?:#|$)",
                    f"{manifest.relative_to(ROOT)}:{line_number} must pin a full commit SHA",
                )

    def test_legacy_backend_manifest_delegates_to_canonical_lock(self):
        content = (ROOT / "backend" / "requirements.txt").read_text(encoding="utf-8")
        active = [
            line.strip()
            for line in content.splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
        self.assertEqual(active, ["-r ../requirements.txt"])


if __name__ == "__main__":
    unittest.main()
