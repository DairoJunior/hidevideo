import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class ExportResultRecoveryFrontendTests(unittest.TestCase):
    def test_completed_result_can_restore_after_page_reload(self):
        source = (ROOT / "frontend/js/app.js").read_text(encoding="utf-8")

        self.assertIn("LAST_COMPLETED_JOB_KEY", source)
        self.assertIn("sessionStorage.setItem(LAST_COMPLETED_JOB_KEY, jobId)", source)
        self.assertIn("restoreLastCompletedResult()", source)
        self.assertIn("fetchAndDisplayResults(jobId)", source)
        self.assertIn("anchor.download = ''", source)

    def test_result_panel_keeps_a_direct_video_download_control(self):
        html = (ROOT / "frontend/index.html").read_text(encoding="utf-8")

        self.assertIn('id="results-section"', html)
        self.assertIn('id="btn-export"', html)
        self.assertIn("Baixar Video Processado", html)


if __name__ == "__main__":
    unittest.main()
