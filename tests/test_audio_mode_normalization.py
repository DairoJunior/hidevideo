import unittest


class AudioModeNormalizationTests(unittest.TestCase):
    def test_combined_expands_and_removes_duplicate_noise_and_jitter(self):
        from backend.audio.audio_perturb import AudioPerturber

        perturber = AudioPerturber(mode="combined,noise,psycho,jitter")

        self.assertEqual(perturber.modes, ["noise", "jitter", "psycho"])

    def test_hv5_reports_the_normalized_audio_chain(self):
        from backend.audio.hv5_audio import build_hv5_audio_config

        result = build_hv5_audio_config({
            "hv5_audio_perturb": True,
            "hv5_audio_mode": "combined,noise,psycho,jitter",
            "hv5_audio_intensity": 0.5,
        })

        self.assertEqual(result["mode"], "noise,jitter,psycho")


if __name__ == "__main__":
    unittest.main()
