import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class HV6FrontendTests(unittest.TestCase):
    def test_legacy_front_exposes_hv6_and_three_explained_strategies(self):
        html = (ROOT / "frontend/index.html").read_text(encoding="utf-8")
        for element_id in (
            "mode-hv6", "config-hv6", "hv6-strategy-face-track",
            "hv6-strategy-full-frame", "hv6-strategy-hybrid",
            "hv6-strength", "hv6-visual-toggle", "hv6-audio-toggle",
            "hv6-metadata-toggle", "time-estimate-hv6",
            "time-estimate-value-hv6", "time-estimate-breakdown-hv6",
            "btn-process-hv6",
        ):
            self.assertIn(f'id="{element_id}"', html)
        self.assertIn("Proteção direcionada", html)
        self.assertIn("Proteção integral", html)
        self.assertIn("Proteção híbrida", html)
        self.assertIn('<!--A--><details class="info-details">', html)
        self.assertIn('id="hv6-face-toggle"', html)


if __name__ == "__main__":
    unittest.main()
