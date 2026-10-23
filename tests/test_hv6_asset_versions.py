import hashlib
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class HV6AssetVersionTests(unittest.TestCase):
    def test_hv6_runtime_assets_use_their_current_content_hash(self):
        html = (ROOT / "frontend/index.html").read_text(encoding="utf-8")
        worker = (ROOT / "frontend/service-worker.js").read_text(encoding="utf-8")
        for relative in (
            "css/styles.css",
            "js/app.js",
            "js/batch-manifest.js",
            "js/audio-profiles.js",
            "js/execution-routing.js",
            "js/hv6.js",
            "js/hv7.js",
            "js/image-modes.js",
            "js/hv2-variations.js",
            "js/media-result-report.js",
            "js/media-tools.js",
            "js/metadata-controls.js",
            "js/process-request.js",
            "js/processing-estimates.js",
            "js/upload-validation.js",
            "js/upload.js",
        ):
            content = (ROOT / "frontend" / relative).read_bytes()
            version = hashlib.sha256(content).hexdigest()[:12]
            reference = f'/{relative}?v={version}'
            self.assertIn(reference, html, f"HTML cache key is stale for {relative}")
            self.assertIn(reference, worker, f"service worker cache key is stale for {relative}")

if __name__ == "__main__":
    unittest.main()
