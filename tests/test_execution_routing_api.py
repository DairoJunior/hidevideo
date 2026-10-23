import asyncio
import unittest
from types import SimpleNamespace

from fastapi import HTTPException


class ExecutionRoutingApiTests(unittest.TestCase):
    def test_media_tools_is_a_valid_runtime_module(self):
        from backend.api.routes_runtime import RecommendationRequest

        request = RecommendationRequest(module_id="media_tools")
        self.assertEqual(request.module_id, "media_tools")

    def test_recommendation_contract_accepts_hv5(self):
        from backend.api.routes_runtime import RecommendationRequest

        request = RecommendationRequest(module_id="hide_video_5")
        self.assertEqual(request.module_id, "hide_video_5")

    def test_recommendation_contract_accepts_hv6(self):
        from backend.api.routes_runtime import RecommendationRequest

        request = RecommendationRequest(module_id="hide_video_6")
        self.assertEqual(request.module_id, "hide_video_6")

    def test_recommendation_contract_accepts_hv7(self):
        from backend.api.routes_runtime import RecommendationRequest

        request = RecommendationRequest(module_id="hide_video_7")
        self.assertEqual(request.module_id, "hide_video_7")

    def test_runtime_router_exposes_authenticated_capabilities_and_recommendation(self):
        from backend.api import routes_runtime

        paths = {(route.path, method) for route in routes_runtime.router.routes for method in route.methods}
        self.assertIn(("/api/runtime/capabilities", "GET"), paths)
        self.assertIn(("/api/runtime/recommend", "POST"), paths)
        self.assertIn(("/api/runtime/module-availability", "GET"), paths)

    def test_public_module_availability_only_marks_entitled_ready_images_runnable(self):
        from backend.api.routes_runtime import build_public_module_availability

        class Repository:
            def ready_worker_for_capabilities(self, capabilities, *, worker_classes):
                return capabilities == ("yolo_classifier", "clip_classifier")

        user = SimpleNamespace(
            effective_modules=lambda: ["hide_image_1"],
        )
        response = build_public_module_availability(
            user, distributed=True, repository=Repository(), model_root=None,
            dispatch_ready=True,
        )

        self.assertEqual(response["schema_version"], 1)
        self.assertEqual(
            response["modules"],
            {
                "hide_image_1": {"runnable": True, "reason": "ready"},
                "hide_image_2": {"runnable": False, "reason": "not_enabled"},
            },
        )

    def test_public_module_availability_fails_closed_without_ready_worker(self):
        from backend.api.routes_runtime import build_public_module_availability

        class Repository:
            def ready_worker_for_capabilities(self, capabilities, *, worker_classes):
                return False

        user = SimpleNamespace(
            effective_modules=lambda: ["hide_image_1", "hide_image_2"],
        )
        response = build_public_module_availability(
            user, distributed=True, repository=Repository(), model_root=None,
            dispatch_ready=True,
        )

        self.assertEqual(
            response["modules"],
            {
                "hide_image_1": {"runnable": False, "reason": "temporarily_unavailable"},
                "hide_image_2": {"runnable": False, "reason": "temporarily_unavailable"},
            },
        )
        self.assertNotIn("capabilities", repr(response))
        self.assertNotIn("worker", repr(response))

    def test_public_module_availability_requires_configured_cloud_dispatch(self):
        from backend.api.routes_runtime import build_public_module_availability

        class Repository:
            def ready_worker_for_capabilities(self, _capabilities, *, worker_classes):
                return True

        user = SimpleNamespace(effective_modules=lambda: ["hide_image_1"])
        response = build_public_module_availability(
            user, distributed=True, repository=Repository(), model_root=None,
            dispatch_ready=False,
        )

        self.assertFalse(response["modules"]["hide_image_1"]["runnable"])
        self.assertEqual(
            response["modules"]["hide_image_1"]["reason"],
            "temporarily_unavailable",
        )

    def test_web_report_never_exposes_server_hardware_as_client_capability(self):
        from backend.api.routes_runtime import runtime_capabilities

        response = asyncio.run(runtime_capabilities(desktop_runtime=False))
        self.assertEqual(response["client_type"], "web")
        self.assertEqual(response["cpu_class"], 0)
        self.assertEqual(response["memory_class_gib"], 0)
        self.assertEqual(response["models"], [])

    def test_automatic_route_resolves_local_on_supported_runtime_and_cloud_on_web(self):
        from backend.api.routes_runtime import resolve_execution_route

        local = resolve_execution_route(
            "hide_image_1", "auto", desktop_runtime=True,
            report={
                "schema_version": 1, "client_type": "desktop", "cpu_class": 8,
                "memory_class_gib": 8, "disk_class_gib": 16,
                "accelerator": "cpu", "vram_class_gib": 0,
                "ffmpeg": True, "encoders": [], "models": [],
            },
        )
        web = resolve_execution_route("hide_image_1", "auto", desktop_runtime=False)
        self.assertEqual(local["selected_route"], "local")
        self.assertEqual(web["selected_route"], "cloud")

    def test_explicit_unsupported_local_route_is_rejected(self):
        from backend.api.routes_runtime import resolve_execution_route

        with self.assertRaises(HTTPException) as raised:
            resolve_execution_route("hide_video_4", "local", desktop_runtime=False)
        self.assertEqual(raised.exception.status_code, 409)

    def test_standalone_runtime_keeps_auto_processing_local_when_cloud_is_unavailable(self):
        from backend.api.routes_runtime import resolve_execution_route

        decision = resolve_execution_route(
            "hide_video_1", "auto", desktop_runtime=True,
            cloud_available=False,
            report={
                "schema_version": 1, "client_type": "desktop", "cpu_class": 4,
                "memory_class_gib": 4, "disk_class_gib": 32,
                "accelerator": "cpu", "vram_class_gib": 0,
                "ffmpeg": True, "encoders": [],
                "models": ["yolo:v8n", "clip:vit-b-32"],
            },
        )

        self.assertEqual(decision["selected_route"], "local")
        self.assertFalse(decision["local_supported"])
        self.assertTrue(decision["degraded_local"])

    def test_self_hosted_runtime_never_forces_an_unsupported_local_route(self):
        from backend.api.routes_runtime import resolve_execution_route

        with self.assertRaises(HTTPException) as raised:
            resolve_execution_route(
                "hide_video_1", "auto", desktop_runtime=True,
                cloud_available=False,
                self_hosted=True,
                report={
                    "schema_version": 1, "client_type": "desktop", "cpu_class": 4,
                    "memory_class_gib": 4, "disk_class_gib": 32,
                    "accelerator": "cpu", "vram_class_gib": 0,
                    "ffmpeg": True, "encoders": [], "models": [],
                },
            )

        self.assertEqual(raised.exception.status_code, 409)
        self.assertEqual(raised.exception.detail["code"], "self_hosted_runtime_unavailable")

    def test_self_hosted_runtime_rejects_cloud_instead_of_silently_falling_back(self):
        from backend.api.routes_runtime import resolve_execution_route

        with self.assertRaises(HTTPException) as raised:
            resolve_execution_route(
                "hide_video_2", "cloud", desktop_runtime=True,
                cloud_available=False,
                self_hosted=True,
                report={
                    "schema_version": 1, "client_type": "desktop", "cpu_class": 8,
                    "memory_class_gib": 8, "disk_class_gib": 32,
                    "accelerator": "cpu", "vram_class_gib": 0,
                    "ffmpeg": True, "encoders": [], "models": [],
                },
            )

        self.assertEqual(raised.exception.status_code, 409)
        self.assertEqual(raised.exception.detail["code"], "self_hosted_cloud_disabled")

    def test_process_contract_persists_requested_selected_route_and_reasons(self):
        from backend.api.routes_process import ProcessRequest, apply_execution_decision

        payload = ProcessRequest(video_id="video-1", hide_mode="hide_image_1", execution_route="auto")
        config = payload.model_dump()
        decision = {
            "policy_version": 1,
            "requested_route": "auto",
            "selected_route": "local",
            "local_supported": True,
            "reasons": ["Execução local evita upload."],
        }
        apply_execution_decision(config, decision)

        self.assertEqual(config["execution_route_requested"], "auto")
        self.assertEqual(config["execution_route"], "local")
        self.assertEqual(config["execution_policy_version"], 1)
        self.assertEqual(config["execution_reasons"], decision["reasons"])


if __name__ == "__main__":
    unittest.main()
