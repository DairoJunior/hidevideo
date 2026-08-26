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

    def test_the_tests_job_can_actually_run_the_suite(self):
        """Asserting the job exists is not the same as asserting it works.

        The check above has passed since the day it was written while the job it
        names could not run a single test: the suite is driven by pytest, six
        modules use pytest's own API, and pytest is deliberately not an
        application dependency — so `python -m pytest` answered "No module named
        pytest" on every run. This pins the second manifest and the step that
        installs it together with the step that needs them.
        """
        manifest = ROOT / "requirements-tests.txt"
        self.assertTrue(manifest.exists(), "requirements-tests.txt is missing")
        pins = {
            line.split("==", 1)[0].strip().lower()
            for line in manifest.read_text(encoding="utf-8").splitlines()
            if "==" in line and not line.lstrip().startswith("#")
        }
        self.assertIn("pytest", pins, "the test manifest does not pin pytest")

        workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
        commands = " ".join(
            step.get("run", "") for step in workflow["jobs"]["tests"]["steps"]
        )
        self.assertIn("requirements-tests.txt", commands,
                      "the tests job never installs the manifest the runner needs")
        self.assertIn("pytest", commands, "the tests job no longer runs the suite")

    def test_the_review_tooling_pins_a_release_that_exists(self):
        """A version that was never published is the one dependency mistake
        nothing local catches, because nothing local installs it. This does not
        reach the network either — it pins the major version the script is
        written against, so an 0.x pin (a different, incompatible API) or an
        obviously invented minor cannot pass unnoticed."""
        manifest = ROOT / "scripts" / "ci" / "requirements.txt"
        pins = {
            line.split("==", 1)[0].strip().lower(): line.split("==", 1)[1].strip()
            for line in manifest.read_text(encoding="utf-8").splitlines()
            if "==" in line and not line.lstrip().startswith("#")
        }
        self.assertIn("anthropic", pins)
        major = pins["anthropic"].split(".", 1)[0]
        self.assertEqual(
            major, "1",
            "scripts/ci/tiered_review.py is written for the 1.x SDK — it uses "
            "output_config and adaptive thinking, and 0.x has neither",
        )

    def test_dependabot_tracks_python_docker_and_actions(self):
        config_path = ROOT / ".github" / "dependabot.yml"
        self.assertTrue(config_path.exists())
        config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        ecosystems = {entry["package-ecosystem"] for entry in config["updates"]}
        self.assertEqual(ecosystems, {"pip", "docker", "github-actions"})


if __name__ == "__main__":
    unittest.main()
