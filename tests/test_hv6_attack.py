import unittest
from unittest.mock import Mock

import numpy as np

from backend.attacks.hv6_attack import (
    FaceProtectionUnavailable,
    HV6Attack,
    build_hv6_attack_config,
)


class HV6AttackTests(unittest.TestCase):
    def test_presets_are_server_owned_and_distinct(self):
        light = build_hv6_attack_config({"hv6_strength": "light"})
        balanced = build_hv6_attack_config({"hv6_strength": "balanced"})
        intense = build_hv6_attack_config({"hv6_strength": "intense"})
        self.assertLess(light["eps"], balanced["eps"])
        self.assertLess(balanced["eps"], intense["eps"])
        self.assertLess(light["steps"], intense["steps"])

    def test_face_policy_defaults_to_continuous_and_accepts_strict(self):
        self.assertEqual(build_hv6_attack_config({})["face_policy"], "continuous")
        self.assertEqual(
            build_hv6_attack_config({"hv6_face_policy": "strict"})["face_policy"],
            "strict",
        )
        with self.assertRaisesRegex(ValueError, "face policy"):
            build_hv6_attack_config({"hv6_face_policy": "unknown"})

    def test_full_frame_returns_the_full_perturbation(self):
        frame = np.zeros((6, 6, 3), dtype=np.uint8)
        combined = Mock()
        combined.perturb_frames.return_value = [np.full_like(frame, 20)]
        attack = HV6Attack(
            {"strategy": "full_frame", "global_blend": 1.0, "fallback_blend": 0.2},
            combined,
            face_detector=lambda _: [],
        )
        np.testing.assert_array_equal(attack.perturb_frame(frame), np.full_like(frame, 20))

    def test_face_track_falls_back_to_light_global_layer_without_faces(self):
        frame = np.zeros((6, 6, 3), dtype=np.uint8)
        combined = Mock()
        combined.perturb_frames.return_value = [np.full_like(frame, 100)]
        attack = HV6Attack(
            {"strategy": "face_track", "global_blend": 0.1, "fallback_blend": 0.2},
            combined,
            face_detector=lambda _: [],
        )
        output = attack.perturb_frame(frame)
        self.assertEqual(int(output[0, 0, 0]), 20)
        self.assertTrue(attack.fallback_used)

    def test_hybrid_keeps_global_layer_and_stronger_face_region(self):
        frame = np.zeros((8, 8, 3), dtype=np.uint8)
        combined = Mock()
        combined.perturb_frames.return_value = [np.full_like(frame, 100)]
        attack = HV6Attack(
            {"strategy": "hybrid", "global_blend": 0.1, "fallback_blend": 0.2},
            combined,
            face_detector=lambda _: [(2, 2, 6, 6)],
        )
        output = attack.perturb_frame(frame)
        self.assertEqual(int(output[0, 0, 0]), 10)
        self.assertEqual(int(output[3, 3, 0]), 100)
        self.assertFalse(attack.fallback_used)

    def test_face_tracking_reuses_regions_between_detection_refreshes(self):
        frame = np.zeros((8, 8, 3), dtype=np.uint8)
        combined = Mock()
        combined.perturb_frames.return_value = [np.full_like(frame, 100)]
        detector = Mock(return_value=[(2, 2, 6, 6)])
        attack = HV6Attack(
            {"strategy": "face_track", "global_blend": 0.1, "fallback_blend": 0.2, "tracking_interval": 8},
            combined,
            face_detector=detector,
        )
        attack.perturb_frame(frame)
        attack.perturb_frame(frame)
        detector.assert_called_once()

    def test_continuous_policy_uses_global_layer_when_detector_errors(self):
        frame = np.zeros((6, 6, 3), dtype=np.uint8)
        combined = Mock()
        combined.perturb_frames.return_value = [np.full_like(frame, 100)]
        attack = HV6Attack(
            {
                "strategy": "face_track",
                "face_policy": "continuous",
                "fallback_blend": 0.2,
            },
            combined,
            face_detector=Mock(side_effect=RuntimeError("detector offline")),
        )

        output = attack.perturb_frame(frame)

        self.assertEqual(int(output[0, 0, 0]), 20)
        self.assertEqual(attack.diagnostics()["detector_failures"], 1)
        self.assertEqual(attack.diagnostics()["last_detector_error"], "detector offline")

    def test_strict_policy_stops_when_no_face_region_can_be_confirmed(self):
        frame = np.zeros((6, 6, 3), dtype=np.uint8)
        combined = Mock()
        combined.perturb_frames.return_value = [np.full_like(frame, 100)]
        attack = HV6Attack(
            {
                "strategy": "face_track",
                "face_policy": "strict",
                "fallback_blend": 0.2,
            },
            combined,
            face_detector=lambda _: [],
        )

        with self.assertRaisesRegex(FaceProtectionUnavailable, "face_protection_unavailable"):
            attack.perturb_frame(frame)

    def test_strict_policy_reuses_a_recent_face_region_after_detector_error(self):
        frame = np.zeros((8, 8, 3), dtype=np.uint8)
        combined = Mock()
        combined.perturb_frames.return_value = [np.full_like(frame, 100)]
        detector = Mock(side_effect=[[(2, 2, 6, 6)], RuntimeError("temporary")])
        attack = HV6Attack(
            {
                "strategy": "face_track",
                "face_policy": "strict",
                "fallback_blend": 0.2,
                "tracking_interval": 1,
            },
            combined,
            face_detector=detector,
        )

        attack.perturb_frame(frame)
        output = attack.perturb_frame(frame)

        self.assertEqual(int(output[3, 3, 0]), 100)
        self.assertEqual(attack.diagnostics()["tracked_region_reuses"], 1)


if __name__ == "__main__":
    unittest.main()
