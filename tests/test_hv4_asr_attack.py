import unittest

import numpy as np

from backend.audio.asr_attack import (
    normalize_transcript,
    perturbation_metrics,
    target_match,
)


class HV4MetricsTests(unittest.TestCase):
    def test_target_match_ignores_case_accents_and_punctuation(self):
        self.assertTrue(target_match("Receitas saudáveis!", "receitas saudaveis"))

    def test_target_match_rejects_partial_transcript(self):
        self.assertFalse(target_match("receitas", "receitas saudaveis"))

    def test_normalize_transcript_collapses_whitespace(self):
        self.assertEqual(normalize_transcript("  Vídeo,   Educativo! "), "video educativo")

    def test_metrics_report_linf_and_finite_snr(self):
        original = np.array([0.2, -0.2, 0.1], dtype=np.float32)
        adversarial = original + np.array([0.01, -0.005, 0.0], dtype=np.float32)

        metrics = perturbation_metrics(original, adversarial)

        self.assertAlmostEqual(metrics["linf"], 0.01, places=5)
        self.assertTrue(np.isfinite(metrics["snr_db"]))

    def test_metrics_reject_different_waveform_shapes(self):
        with self.assertRaisesRegex(ValueError, "same shape"):
            perturbation_metrics(
                np.zeros(2, dtype=np.float32),
                np.zeros(3, dtype=np.float32),
            )


if __name__ == "__main__":
    unittest.main()
