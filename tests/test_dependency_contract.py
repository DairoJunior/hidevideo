import re
import unittest
from pathlib import Path

import yaml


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

    def test_container_carries_its_migration_configuration(self):
        dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("COPY alembic.ini", dockerfile)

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

    def test_r2_runtime_sdk_is_pinned(self):
        requirements = self._canonical_requirements()
        self.assertEqual(requirements["boto3"], "1.43.55")

    def test_installers_do_not_upgrade_packaging_tools_implicitly(self):
        installers = [ROOT / "Dockerfile", ROOT / "scripts" / "setup.sh"]
        for installer in installers:
            content = installer.read_text(encoding="utf-8")
            self.assertNotIn(
                "pip install --upgrade pip",
                content,
                f"{installer.relative_to(ROOT)} must not resolve an unpinned pip release",
            )

    def test_ci_enforces_tests_dependency_audit_and_container_build(self):
        workflow_path = ROOT / ".github" / "workflows" / "ci.yml"
        self.assertTrue(workflow_path.exists())
        workflow = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
        jobs = workflow["jobs"]
        self.assertIn("tests", jobs)
        self.assertIn("dependency-audit", jobs)
        self.assertIn("container-build", jobs)

    def test_ci_installs_a_pinned_pytest_dependency(self):
        dev_manifest = ROOT / "requirements-dev.txt"
        self.assertTrue(dev_manifest.exists(), "CI needs a dedicated test dependency manifest")
        active = [
            line.strip()
            for line in dev_manifest.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
        self.assertIn("-r requirements.txt", active)
        self.assertTrue(
            any(re.fullmatch(r"pytest==\d+\.\d+\.\d+", line) for line in active),
            "pytest must be pinned for reproducible CI",
        )

        workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("python -m pip install -r requirements-dev.txt", workflow)

    def test_dependabot_tracks_python_docker_and_actions(self):
        config_path = ROOT / ".github" / "dependabot.yml"
        self.assertTrue(config_path.exists())
        config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        ecosystems = {entry["package-ecosystem"] for entry in config["updates"]}
        self.assertEqual(ecosystems, {"pip", "docker", "github-actions"})


if __name__ == "__main__":
    unittest.main()
