import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class MediaToolsFrontendMarkupTests(unittest.TestCase):
    def test_standalone_card_and_configuration_are_reachable(self):
        html = (ROOT / "frontend/index.html").read_text()
        for element_id in (
            "mode-media-tools",
            "config-media-tools",
            "time-estimate-media-tools",
            "btn-process-media-tools",
        ):
            self.assertIn(f'id="{element_id}"', html)
        self.assertIn(
            'class="visual-noise-slot" data-visual-noise-mode="media-tools"',
            html,
        )
        self.assertIn(
            'class="metadata-slot" data-metadata-mode="media-tools"',
            html,
        )
        self.assertIn('/js/media-tools.js?v=', html)

    def test_offline_shell_precaches_the_new_frontend_module(self):
        worker = (ROOT / "frontend/service-worker.js").read_text()
        self.assertIn('/js/media-tools.js?v=', worker)


if __name__ == "__main__":
    unittest.main()
