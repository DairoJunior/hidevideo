import unittest
from pathlib import Path


class BatchCardDownloadFrontendTests(unittest.TestCase):
    def test_completed_card_exposes_its_authenticated_download(self):
        source = Path("frontend/js/app.js").read_text(encoding="utf-8")

        self.assertIn('id="batch-card-download-${i}"', source)
        self.assertIn("downloadEl.href = `/api/export/${encodeURIComponent(jobId)}`", source)
        self.assertIn("downloadEl.classList.remove('hidden')", source)
        self.assertIn("downloadEl.classList.add('hidden')", source)


if __name__ == "__main__":
    unittest.main()
