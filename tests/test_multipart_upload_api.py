import asyncio
import unittest
import uuid

from fastapi import HTTPException

from backend.auth.models import User


class _Service:
    def __init__(self):
        self.calls = []

    def start(self, owner_id, filename, size, media_type, kind, idempotency_key):
        self.calls.append(("start", owner_id, filename, size, kind, idempotency_key))
        return {
            "upload_id": "upload-1",
            "part_size": 16 * 1024 * 1024,
            "expected_parts": 2,
            "completed_parts": [],
            "object_key": "must-not-leak",
            "multipart_upload_id": "must-not-leak",
        }

    def sign_parts(self, upload_id, owner_id, part_numbers):
        self.calls.append(("sign", upload_id, owner_id, part_numbers))
        return [{"part_number": 1, "url": "https://r2.example/signed", "expires_in": 1800}]

    def status(self, upload_id, owner_id):
        self.calls.append(("status", upload_id, owner_id))
        return {"upload_id": upload_id, "multipart_state": "multipart_uploading",
                "part_size": 16, "expected_parts": 2, "completed_parts": []}

    def complete(self, upload_id, owner_id, parts):
        self.calls.append(("complete", upload_id, owner_id, parts))
        return {"upload_id": upload_id, "multipart_state": "uploaded_unverified", "size": 20}

    def validate_completed(self, upload_id, owner_id):
        self.calls.append(("validate", upload_id, owner_id))
        return {"upload_id": upload_id, "multipart_state": "available", "size": 20,
                "video_info": {"duration_sec": 10}}

    def abort(self, upload_id, owner_id):
        self.calls.append(("abort", upload_id, owner_id))
        return True


class MultipartUploadApiTests(unittest.TestCase):
    def setUp(self):
        from backend.api import routes_multipart_upload as routes

        self.routes = routes
        self.user = User(id=str(uuid.uuid4()), username="u", password_hash="x")
        self.service = _Service()

    def test_router_exposes_only_authenticated_control_plane_methods(self):
        paths = {(route.path, next(iter(route.methods))) for route in self.routes.router.routes}
        self.assertIn(("/api/multipart/start", "POST"), paths)
        self.assertTrue(any(path == "/api/multipart/{upload_id}/parts/sign" and method == "POST"
                            for path, method in paths))
        self.assertTrue(any(path == "/api/multipart/{upload_id}" and method == "GET"
                            for path, method in paths))
        self.assertTrue(any(path == "/api/multipart/{upload_id}/complete" and method == "POST"
                            for path, method in paths))
        self.assertTrue(any(path == "/api/multipart/{upload_id}" and method == "DELETE"
                            for path, method in paths))

    def test_start_response_does_not_expose_storage_identifiers_or_credentials(self):
        payload = self.routes.StartMultipartRequest(
            filename="movie.mp4",
            size=20,
            media_type="video/mp4",
            kind="video",
            idempotency_key="request-key-1",
        )
        response = asyncio.run(self.routes.start_multipart(payload, self.user, self.service))

        self.assertEqual(response["upload_id"], "upload-1")
        self.assertNotIn("object_key", response)
        self.assertNotIn("multipart_upload_id", response)
        self.assertNotIn("access_key", str(response).lower())

    def test_sign_and_complete_forward_only_owner_scoped_values(self):
        signed = asyncio.run(self.routes.sign_multipart_parts(
            "upload-1", self.routes.SignPartsRequest(part_numbers=[1]), self.user, self.service
        ))
        completed = asyncio.run(self.routes.complete_multipart(
            "upload-1",
            self.routes.CompleteMultipartRequest(parts=[
                self.routes.CompletedPart(part_number=1, etag="etag-1")
            ]),
            self.user,
            self.service,
        ))

        self.assertEqual(signed["parts"][0]["part_number"], 1)
        self.assertEqual(completed["state"], "available")
        self.assertEqual(completed["media_info"], {"duration_sec": 10})
        self.assertEqual(self.service.calls[0][2], self.user.id)
        self.assertEqual(self.service.calls[1][2], self.user.id)
        self.assertEqual(self.service.calls[2][2], self.user.id)

    def test_service_ownership_failures_become_not_found(self):
        class Missing(_Service):
            def status(self, upload_id, owner_id):
                raise FileNotFoundError(upload_id)

        with self.assertRaises(HTTPException) as raised:
            asyncio.run(self.routes.multipart_status("missing", self.user, Missing()))
        self.assertEqual(raised.exception.status_code, 404)

    def test_disabled_direct_upload_fails_closed_without_loading_credentials(self):
        with self.assertRaises(HTTPException) as raised:
            self.routes.multipart_service_disabled()
        self.assertEqual(raised.exception.status_code, 503)


if __name__ == "__main__":
    unittest.main()
