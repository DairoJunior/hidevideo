import unittest
from pathlib import Path


class BatchCardDownloadFrontendTests(unittest.TestCase):
    def test_completed_card_exposes_its_authenticated_download(self):
        source = Path("frontend/js/app.js").read_text(encoding="utf-8")

        self.assertIn('id="batch-card-download-${i}"', source)
        self.assertIn("downloadEl.href = `/api/export/${encodeURIComponent(jobId)}`", source)
        self.assertIn("downloadEl.classList.remove('hidden')", source)
        self.assertIn("downloadEl.classList.add('hidden')", source)

    def test_completed_card_keeps_base_download_and_adds_variation_actions(self):
        source = Path("frontend/js/app.js").read_text(encoding="utf-8")

        self.assertIn('id="batch-card-artifacts-${i}"', source)
        self.assertIn("renderBatchVariationActions(jobId, result)", source)
        self.assertIn("`/api/export/${encodedJob}/variations.zip`", source)
        self.assertIn("`/api/export/${encodedJob}/variations/${encodeURIComponent(item.artifact_id)}`", source)
        self.assertIn("fetch(`/api/results/${encodeURIComponent(jobId)}`)", source)

    def test_hv7_uses_the_same_compact_download_actions_in_batch_cards(self):
        source = Path("frontend/js/app.js").read_text(encoding="utf-8")

        self.assertIn("Baixar todos", source)
        self.assertIn("Baixar vídeo", source)
        self.assertIn("renderBatchVariationActions(jobId, result)", source)


if __name__ == "__main__":
    unittest.main()
