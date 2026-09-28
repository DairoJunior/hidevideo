import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class FrontendThemeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.css = (ROOT / "frontend/css/styles.css").read_text(encoding="utf-8")

    def test_laboratory_theme_exposes_the_approved_semantic_palette(self):
        expected_tokens = {
            "paper": "#f4f7fc",
            "navy": "#111b38",
            "cobalt": "#3157e8",
            "cyan": "#10afc3",
            "magenta": "#df3d79",
        }
        for name, literal in expected_tokens.items():
            with self.subTest(token=name):
                self.assertRegex(self.css.lower(), rf"--lab-{name}:\s*{re.escape(literal)}")

    def test_background_focus_and_motion_are_accessible(self):
        lowered = self.css.lower()
        self.assertIn("repeating-linear-gradient", lowered)
        self.assertIn(":focus-visible", lowered)
        self.assertIn("@media (prefers-reduced-motion: reduce)", lowered)
        self.assertIn("@media (max-width:", lowered)


if __name__ == "__main__":
    unittest.main()
