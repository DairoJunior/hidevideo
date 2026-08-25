import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class HV5FrontendMarkupTests(unittest.TestCase):
    def test_hv5_panel_exposes_all_safe_controls(self):
        html = (ROOT / "frontend/index.html").read_text(encoding="utf-8")
        for element_id in (
            "mode-hv5",
            "config-hv5",
            "hv5-lsb-mode",
            "hv5-lsb-intensity",
            "hv5-lsb-bits",
            "hv5-diversity-intensity",
            "hv5-compression-toggle",
            "hv5-ensemble-toggle",
            "hv5-ensemble-profile",
            "btn-process-hv5",
        ):
            self.assertIn(f'id="{element_id}"', html)

        self.assertIn(
            "Conteúdo sensível é detectado e bloqueado antes do processamento.",
            html,
        )
        self.assertNotIn('id="hv5-nsfw-attack"', html)


if __name__ == "__main__":
    unittest.main()
