import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import HTTPException

from backend.api.routes_upload import abort_resumable_upload
from backend.auth.models import User
from backend.core.job_manager import JobStatus


class UploadDeleteApiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.user = User(id="owner-1", username="owner", password_hash="hash")

    async def test_completed_upload_is_deleted_from_storage(self):
        service = Mock()
        service.status.return_value = {"upload_id": "upload-1", "state": "available"}

        with (
            patch("backend.api.routes_upload._resumable_service", return_value=service),
            patch("backend.api.routes_upload.job_manager.list_jobs", return_value=[]),
            patch("backend.api.routes_upload.file_store.delete_file") as delete_file,
        ):
            response = await abort_resumable_upload("upload-1", self.user)

        self.assertEqual(response, {"ok": True})
        delete_file.assert_called_once_with("upload-1")
        service.abort.assert_not_called()

    async def test_upload_with_active_job_cannot_be_deleted(self):
        service = Mock()
        service.status.return_value = {"upload_id": "upload-1", "state": "available"}
        active = SimpleNamespace(video_id="upload-1", status=JobStatus.PROCESSING)

        with (
            patch("backend.api.routes_upload._resumable_service", return_value=service),
            patch("backend.api.routes_upload.job_manager.list_jobs", return_value=[active]),
            patch("backend.api.routes_upload.file_store.delete_file") as delete_file,
        ):
            with self.assertRaises(HTTPException) as raised:
                await abort_resumable_upload("upload-1", self.user)

        self.assertEqual(raised.exception.status_code, 409)
        delete_file.assert_not_called()

    async def test_secondary_hv7_audio_with_active_job_cannot_be_deleted(self):
        service = Mock()
        service.status.return_value = {"upload_id": "audio-1", "state": "available"}
        active = SimpleNamespace(
            video_id="video-1",
            config={"hide_mode": "hide_video_7", "hv7_audio_upload_id": "audio-1"},
            status=JobStatus.PENDING,
        )

        with (
            patch("backend.api.routes_upload._resumable_service", return_value=service),
            patch("backend.api.routes_upload.job_manager.list_jobs", return_value=[active]),
            patch("backend.api.routes_upload.file_store.delete_file") as delete_file,
        ):
            with self.assertRaises(HTTPException) as raised:
                await abort_resumable_upload("audio-1", self.user)

        self.assertEqual(raised.exception.status_code, 409)
        delete_file.assert_not_called()


if __name__ == "__main__":
    unittest.main()
