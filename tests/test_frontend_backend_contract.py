import json
import subprocess
import unittest
from pathlib import Path

from backend.api.routes_process import ProcessRequest


ROOT = Path(__file__).resolve().parents[1]
EXPECTED_MODES = {
    "hide_video_1",
    "hide_video_2",
    "hide_video_3",
    "hide_video_4",
    "hide_video_5",
    "hide_video_6",
    "hide_video_7",
    "hide_image_1",
    "hide_image_2",
    "media_tools",
}


class FrontendBackendContractTests(unittest.TestCase):
    def test_api_accepts_the_three_advanced_audio_modes_for_hv2_and_hv7(self):
        for hide_mode in ("hide_video_2", "hide_video_7"):
            payload = {
                "video_id": f"advanced-{hide_mode}",
                "hide_mode": hide_mode,
                "audio_perturb": True,
                "audio_mode": "phase,quantize,dither",
            }
            if hide_mode == "hide_video_7":
                payload["hv7_audio_upload_id"] = "b2b462da-276e-4b07-b5dd-1e3168a48128"
            request = ProcessRequest.model_validate(payload)
            self.assertEqual(request.audio_mode, "phase,quantize,dither")

    def test_every_visible_module_builds_a_payload_accepted_by_the_backend(self):
        completed = subprocess.run(
            ["node", "scripts/frontend_contract_matrix.js"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        matrix = json.loads(completed.stdout)

        self.assertEqual(set(matrix), EXPECTED_MODES)
        for expected_mode, payload in matrix.items():
            with self.subTest(mode=expected_mode):
                request = ProcessRequest.model_validate(payload)
                self.assertEqual(request.hide_mode, expected_mode)
                self.assertEqual(request.execution_route, "local")
                self.assertEqual(request.video_id, f"contract-{expected_mode}")
                if expected_mode in {"hide_video_2", "hide_video_7"}:
                    self.assertEqual(request.hv2_variation_mode, "automatic")
                    self.assertEqual(request.hv2_variation_count, 5)
                else:
                    self.assertEqual(request.hv2_variation_mode, "none")
                if expected_mode == "hide_video_7":
                    self.assertEqual(request.hv7_audio_upload_id, "b2b462da-276e-4b07-b5dd-1e3168a48128")
                    self.assertEqual(request.hv7_lfe_gain_mode, "attenuated")
                    self.assertEqual(request.hv2_robustness, "dct_qim_ecc")
                    self.assertTrue(request.audio_perturb)


if __name__ == "__main__":
    unittest.main()
