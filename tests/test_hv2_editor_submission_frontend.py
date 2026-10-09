import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class HV2EditorSubmissionFrontendTests(unittest.TestCase):
    def test_process_sync_reads_editor_selection_from_dom_at_submit_time(self):
        source = (ROOT / "frontend/js/app.js").read_text(encoding="utf-8")

        self.assertIn("function readHV2VariationStateFromDOM()", source)
        self.assertIn("hv2VariationState = readHV2VariationStateFromDOM()", source)
        self.assertIn("const hv2VariationError = HV2Variations.validate(hv2VariationState)", source)


if __name__ == "__main__":
    unittest.main()
