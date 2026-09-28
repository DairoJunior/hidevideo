import unittest
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]


class FrontendCITests(unittest.TestCase):
    def test_ci_executes_the_complete_javascript_suite(self):
        workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
        steps = workflow["jobs"]["tests"]["steps"]
        commands = "\n".join(str(step.get("run", "")) for step in steps)

        self.assertIn("node --test tests/*.js", commands)
        self.assertTrue(
            any("actions/setup-node@" in str(step.get("uses", "")) for step in steps),
            "CI must pin and install an explicit Node runtime before frontend tests",
        )


if __name__ == "__main__":
    unittest.main()
