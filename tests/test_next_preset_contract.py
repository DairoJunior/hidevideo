import json
import unittest
from pathlib import Path

from backend.api.routes_process import ProcessRequest


class NextPresetContractTests(unittest.TestCase):
    def test_every_public_preset_is_accepted_by_backend(self):
        fixture = Path("frontend-next/features/media-workflow/preset-contract.json")
        presets = json.loads(fixture.read_text(encoding="utf-8"))
        self.assertEqual(len(presets), 8)
        for name, payload in presets.items():
            with self.subTest(name=name):
                request = ProcessRequest.model_validate({"video_id": "upload-1", **payload})
                self.assertNotIn("model_path", request.model_dump())
                self.assertNotIn("model_name", request.model_dump())


if __name__ == "__main__":
    unittest.main()
