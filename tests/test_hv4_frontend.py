import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class HV4FrontendMarkupTests(unittest.TestCase):
    def test_hv4_panel_exposes_accessible_controls(self):
        html = (ROOT / "frontend/index.html").read_text()
        for element_id in (
            "mode-hv4",
            "config-hv4",
            "hv4-target-text",
            "hv4-language",
            "hv4-model",
            "hv4-epsilon-slider",
            "hv4-steps-slider",
            "btn-process-hv4",
        ):
            self.assertIn(f'id="{element_id}"', html)

    def test_hv4_is_listed_in_the_how_it_works_guide(self):
        html = (ROOT / "frontend/index.html").read_text()
        self.assertIn("Hide Video 4 — Laboratório ASR Local", html)
        self.assertIn("Mede localmente como o Whisper reage", html)

    def test_information_architecture_keeps_details_available(self):
        html = (ROOT / "frontend/index.html").read_text()
        for element_id in (
            "workflow-rail",
            "hv4-advanced-details",
            "audio-details",
            "metadata-details",
            "guide-details",
        ):
            self.assertIn(f'id="{element_id}"', html)
        self.assertIn("Configurações técnicas", html)
        self.assertIn("Informações completas", html)

    def test_stylesheet_uses_cache_busting_for_local_design_updates(self):
        html = (ROOT / "frontend/index.html").read_text()
        self.assertIn('href="/css/styles.css?v=2"', html)


if __name__ == "__main__":
    unittest.main()
