import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class DependencyContractTests(unittest.TestCase):
    def _canonical_requirements(self):
        content = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        return {
            line.split("==", 1)[0].lower(): line.split("==", 1)[1]
            for line in content.splitlines()
            if "==" in line and not line.lstrip().startswith("#")
        }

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

    def test_torch_stack_uses_audited_compatible_pair(self):
        requirements = self._canonical_requirements()
        self.assertEqual(requirements["torch"], "2.13.0")
        self.assertEqual(requirements["torchvision"], "0.28.0")

    def test_installers_do_not_upgrade_packaging_tools_implicitly(self):
        installers = [ROOT / "Dockerfile", ROOT / "scripts" / "setup.sh"]
        for installer in installers:
            content = installer.read_text(encoding="utf-8")
            self.assertNotIn(
                "pip install --upgrade pip",
                content,
                f"{installer.relative_to(ROOT)} must not resolve an unpinned pip release",
            )


if __name__ == "__main__":
    unittest.main()
