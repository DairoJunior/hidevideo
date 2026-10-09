import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class MediaToolsFrontendMarkupTests(unittest.TestCase):
    def test_editor_is_complementary_and_reachable_after_mode_selection(self):
        html = (ROOT / "frontend/index.html").read_text()
        for element_id in ("config-media-tools", "hide-editor-enabled", "hide-editor-options"):
            self.assertIn(f'id="{element_id}"', html)
        self.assertNotIn('id="mode-media-tools"', html)
        self.assertNotIn('id="btn-process-media-tools"', html)
        self.assertLess(html.index('id="config-media-tools"'), html.index('id="options-stage-content"'))
        self.assertIn('/js/media-tools.js?v=', html)

    def test_offline_shell_precaches_the_new_frontend_module(self):
        worker = (ROOT / "frontend/service-worker.js").read_text()
        self.assertIn('/js/media-tools.js?v=', worker)

    def test_variations_live_inside_the_enabled_editor_panel(self):
        html = (ROOT / "frontend/index.html").read_text()
        source = (ROOT / "frontend/js/app.js").read_text()
        self.assertIn('id="hide-editor-options"', html)
        self.assertIn('function mountHV2VariationSection()', source)
        self.assertIn("options.appendChild(section)", source)
        self.assertNotIn('Operações independentes', html)

    def test_editor_layers_have_distinct_card_contract(self):
        css = (ROOT / "frontend/css/styles.css").read_text()
        self.assertIn('#hide-editor-options .hv2-variation-section', css)
        self.assertIn('#hide-editor-options > .visual-noise-panel', css)
        self.assertIn('#hide-editor-options > #metadata-section', css)
        self.assertIn('#hide-editor-options > #audio-section', css)


if __name__ == "__main__":
    unittest.main()
