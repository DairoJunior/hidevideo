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
            "hv4-audio-toggle",
            "hv4-audio-config",
            "hv4-audio-modes",
            "hv4-audio-intensity",
            "hv4-audio-seed",
            "time-estimate-hv4",
            "time-estimate-value-hv4",
            "time-estimate-breakdown-hv4",
            "btn-process-hv4",
        ):
            self.assertIn(f'id="{element_id}"', html)

    def test_hv4_has_its_own_complete_audio_mode_controls(self):
        html = (ROOT / "frontend/index.html").read_text()
        for mode in (
            "noise", "jitter", "combined", "psycho", "pitch",
            "formant", "notch", "room", "all",
        ):
            self.assertIn(
                f'data-field="hv4_audio_mode" data-value="{mode}"',
                html,
            )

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
        self.assertRegex(html, r'href="/css/styles\.css\?v=[a-f0-9]{12}"')

    def test_shared_visual_noise_panel_exposes_all_requested_controls(self):
        html = (ROOT / "frontend/index.html").read_text()
        for element_id in (
            "visual-noise-section",
            "visual-noise-toggle",
            "visual-noise-intensity",
            "visual-noise-gaussian",
            "visual-noise-uniform",
            "visual-noise-salt-pepper",
        ):
            self.assertIn(f'id="{element_id}"', html)
        self.assertIn("Ruído Gaussiano", html)
        self.assertIn("Ruído Uniforme", html)
        self.assertIn("Sal e Pimenta", html)

    def test_every_visual_module_has_a_visual_noise_mount_point(self):
        html = (ROOT / "frontend/index.html").read_text()
        for mode in ("hv1", "hv2", "hv3", "hv4", "himg1", "himg2"):
            self.assertIn(
                f'class="visual-noise-slot" data-visual-noise-mode="{mode}"',
                html,
            )


if __name__ == "__main__":
    unittest.main()
