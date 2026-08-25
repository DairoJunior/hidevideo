import json
import unittest
from pathlib import Path


class NextFrontendSecurityTests(unittest.TestCase):
    def test_common_labels_do_not_expose_model_names(self):
        source = Path("frontend-next/features/media-workflow/vocabulary.ts").read_text(encoding="utf-8")
        user_values = [part.split('"', 1)[0] for part in source.split('user: "')[1:]]
        visible = " ".join(user_values).lower()
        for forbidden in ("yolo", "clip", "lsb", "ensemble", "eot", "jpeg", "lambda", "model_weights"):
            self.assertNotIn(forbidden, visible)

    def test_presets_are_versioned_and_do_not_contain_paths(self):
        contract = json.loads(Path("frontend-next/features/media-workflow/preset-contract.json").read_text(encoding="utf-8"))
        source = Path("frontend-next/features/media-workflow/presets.ts").read_text(encoding="utf-8")
        self.assertIn("PRESET_VERSION = 1", source)
        serialized = json.dumps(contract).lower()
        self.assertNotIn("model_weights", serialized)
        self.assertNotIn("/users/", serialized)

    def test_built_browser_bundle_has_no_secret_environment_names(self):
        static = Path("frontend-next/.next/static")
        if not static.exists():
            self.skipTest("run npm build before this assertion")
        for path in static.rglob("*.js"):
            text = path.read_text(encoding="utf-8", errors="ignore")
            self.assertNotIn("AUTH_SECRET_KEY", text)
            self.assertNotIn("R2_SECRET_ACCESS_KEY", text)
            self.assertNotIn("DATABASE_URL", text)


if __name__ == "__main__":
    unittest.main()
