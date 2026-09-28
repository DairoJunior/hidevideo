import unittest


class ExecutionPolicyTests(unittest.TestCase):
    def test_report_contains_only_coarse_non_identifying_capabilities(self):
        from backend.core.capabilities import build_capability_report

        report = build_capability_report(
            client_type="desktop", cpu_count=10, memory_gib=18.7, disk_gib=92.4,
            accelerator="mps", vram_gib=None, ffmpeg=True,
            encoders=["h264_videotoolbox"], models=["whisper:tiny", "clip:vit-b-32"],
        )

        self.assertEqual(report["schema_version"], 1)
        self.assertEqual(report["memory_class_gib"], 16)
        self.assertEqual(report["disk_class_gib"], 64)
        serialized = str(report).lower()
        for forbidden in ("hostname", "serial", "mac_address", "machine_id", "username"):
            self.assertNotIn(forbidden, serialized)

    def test_missing_data_directory_environment_uses_a_portable_default(self):
        from unittest.mock import patch

        from backend.core.capabilities import collect_capability_report

        with patch.dict("os.environ", {}, clear=True):
            report = collect_capability_report("desktop")

        self.assertGreaterEqual(report["disk_class_gib"], 2)

    def test_capability_discovery_reports_verified_open_nsfw_artifacts(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        from backend.core.capabilities import collect_capability_report

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            safety = root / "open_nsfw"
            safety.mkdir()
            (safety / "deploy.prototxt").write_text("definition")
            (safety / "resnet_50_1by2_nsfw.caffemodel").write_bytes(b"weights")
            with patch.dict("os.environ", {"ADVERSARIAL_VIDEO_MODEL_DIR": tmp}):
                report = collect_capability_report("desktop")

        self.assertIn("nsfw:open-nsfw", report["models"])

    def test_lightweight_image_and_hv2_work_locally_on_supported_desktop(self):
        from backend.core.execution_policy import recommend_route

        report = self._report(memory=8, disk=16, accelerator="cpu", ffmpeg=True)
        for module in ("hide_image_1", "hide_image_2", "hide_video_2", "media_tools"):
            decision = recommend_route(module, report, requested="auto")
            self.assertEqual(decision["selected_route"], "local", module)
            self.assertTrue(decision["local_supported"])
            self.assertTrue(decision["reasons"])

    def test_heavy_modules_fall_back_to_cloud_on_weak_or_unknown_hardware(self):
        from backend.core.execution_policy import recommend_route

        weak = self._report(memory=4, disk=4, accelerator="cpu", ffmpeg=True)
        for module in ("hide_video_1", "hide_video_3", "hide_video_4"):
            decision = recommend_route(module, weak, requested="auto")
            self.assertEqual(decision["selected_route"], "cloud", module)
            self.assertFalse(decision["local_supported"])

    def test_heavy_local_route_requires_accelerator_memory_and_models(self):
        from backend.core.execution_policy import recommend_route

        strong = self._report(
            memory=32, disk=64, accelerator="cuda", vram=12, ffmpeg=True,
            models=["yolo:v8n", "clip:vit-b-32", "whisper:tiny"],
        )
        self.assertEqual(
            recommend_route("hide_video_1", strong, requested="local")["selected_route"],
            "local",
        )
        missing_model = dict(strong, models=[])
        decision = recommend_route("hide_video_1", missing_model, requested="local")
        self.assertFalse(decision["local_supported"])
        self.assertEqual(decision["selected_route"], "unavailable")

    def test_web_cannot_claim_native_local_route_and_cloud_override_is_available(self):
        from backend.core.execution_policy import recommend_route

        web = self._report(memory=32, disk=64, accelerator="cuda", vram=24, client="web")
        self.assertEqual(
            recommend_route("hide_image_1", web, requested="local")["selected_route"],
            "unavailable",
        )
        self.assertEqual(
            recommend_route("hide_image_1", web, requested="cloud")["selected_route"],
            "cloud",
        )

    def test_hv5_requires_defensive_and_ensemble_models(self):
        from backend.core.execution_policy import recommend_route

        strong = self._report(
            memory=32,
            disk=64,
            accelerator="cuda",
            vram=12,
            ffmpeg=True,
            models=["yolo:v8n", "clip:vit-b-32", "nsfw:open-nsfw"],
        )
        self.assertEqual(
            recommend_route("hide_video_5", strong, "local")["selected_route"],
            "local",
        )

        strong["models"].remove("nsfw:open-nsfw")
        decision = recommend_route("hide_video_5", strong, "local")
        self.assertEqual(decision["selected_route"], "unavailable")
        self.assertFalse(decision["local_supported"])

    @staticmethod
    def _report(
        memory, disk, accelerator, vram=0, ffmpeg=False, models=None, client="desktop"
    ):
        return {
            "schema_version": 1,
            "client_type": client,
            "cpu_class": 8,
            "memory_class_gib": memory,
            "disk_class_gib": disk,
            "accelerator": accelerator,
            "vram_class_gib": vram,
            "ffmpeg": ffmpeg,
            "encoders": [],
            "models": list(models or []),
        }


if __name__ == "__main__":
    unittest.main()
