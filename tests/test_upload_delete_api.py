import unittest
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi import HTTPException

from backend.api.routes_upload import abort_resumable_upload
from backend.api.routes_process import ProcessRequest, build_job_config
from backend.auth.models import User
from backend.core.job_manager import JobStatus
from backend.storage.upload_repository import UploadRepository


class UploadRetentionTests(unittest.TestCase):
    def test_retention_keeps_secondary_uploads_referenced_by_active_hv7_jobs(self):
        # Execute the actual repository query. The fixture schema keeps UUID
        # text canonical (as PostgreSQL does) and JSON facts, without requiring
        # a live Postgres server or weakening the production schema.
        from sqlalchemy import Column, JSON, MetaData, String, Table, create_engine
        from sqlalchemy.dialects.postgresql import JSONB, UUID
        from backend.persistence.models import jobs, uploads

        engine = create_engine("sqlite:///:memory:")
        fixture_metadata = MetaData()
        fixture_tables = {}
        for source in (uploads, jobs):
            fixture_tables[source.name] = Table(source.name, fixture_metadata, *[
                Column(column.name, String() if isinstance(column.type, UUID)
                       else JSON() if isinstance(column.type, JSONB) else column.type)
                for column in source.columns
            ], schema="hidevideo")
        now = datetime.now(timezone.utc)
        owner_id = str(uuid4())
        audio_ids = {state: str(uuid4()) for state in ("pending", "processing", "completed", "unused")}
        primary_id = str(uuid4())
        with engine.connect() as connection:
            connection.exec_driver_sql("ATTACH DATABASE ':memory:' AS hidevideo")
            fixture_metadata.create_all(connection)
            for upload_id in [primary_id, *audio_ids.values()]:
                connection.execute(fixture_tables["uploads"].insert().values(
                    id=upload_id, owner_id=owner_id, original_filename="overlay.mp3",
                    media_type="audio/mpeg", storage_path="overlay.mp3", byte_size=100,
                    kind="audio", state="available", expires_at=now - timedelta(hours=1),
                    media_facts={},
                ))
            for state in ("pending", "processing", "completed"):
                # Equivalent client spellings must persist as canonical
                # references so the production retention predicate sees them.
                alias = (audio_ids[state].upper() if state == "pending"
                         else "{" + audio_ids[state].replace("-", "") + "}")
                config = build_job_config(ProcessRequest(
                    video_id=primary_id, hide_mode="hide_video_7", hv7_audio_upload_id=alias,
                ))
                connection.execute(fixture_tables["jobs"].insert().values(
                    id=str(uuid4()), owner_id=owner_id, upload_id=primary_id,
                    module_id="hide_video_7", state=state,
                    config=config,
                ))

            @contextmanager
            def get_session():
                yield connection

            repository = UploadRepository(SimpleNamespace(get_session=get_session))
            expired_ids = {row["upload_id"] for row in repository.expired_unreferenced(now)}
        engine.dispose()
        self.assertNotIn(audio_ids["pending"], expired_ids)
        self.assertNotIn(audio_ids["processing"], expired_ids)
        self.assertNotIn(primary_id, expired_ids)
        self.assertIn(audio_ids["completed"], expired_ids)
        self.assertIn(audio_ids["unused"], expired_ids)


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

    async def test_mp3_referenced_by_pending_or_processing_hv7_cannot_be_deleted(self):
        for status in (JobStatus.PENDING, JobStatus.PROCESSING):
            with self.subTest(status=status):
                service = Mock()
                service.status.return_value = {"upload_id": "audio-1", "state": "available"}
                active = SimpleNamespace(
                    video_id="video-1", status=status,
                    config={"hide_mode": "hide_video_7", "hv7_audio_upload_id": "audio-1"},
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

    async def test_secondary_upload_alias_delete_urls_cannot_bypass_active_reference(self):
        upload_id = "e17f4df2-dbd9-413a-8642-bbc132cbbf4a"
        for alias in (upload_id.upper(), upload_id.replace("-", ""), "{" + upload_id + "}"):
            with self.subTest(alias=alias):
                service = Mock()
                service.status.return_value = {"upload_id": upload_id, "state": "available"}
                active = SimpleNamespace(
                    video_id="video-1", status=JobStatus.PROCESSING,
                    config={"hide_mode": "hide_video_7", "hv7_audio_upload_id": upload_id},
                )
                with (
                    patch("backend.api.routes_upload._resumable_service", return_value=service),
                    patch("backend.api.routes_upload.job_manager.list_jobs", return_value=[active]),
                    patch("backend.api.routes_upload.file_store.delete_file") as delete_file,
                ):
                    with self.assertRaises(HTTPException) as raised:
                        await abort_resumable_upload(alias, self.user)
                self.assertEqual(raised.exception.status_code, 409)
                delete_file.assert_not_called()

    async def test_malformed_delete_upload_id_returns_clean_bad_request(self):
        service = Mock()
        service.status.side_effect = ValueError("badly formed hexadecimal UUID string")
        with patch("backend.api.routes_upload._resumable_service", return_value=service):
            with self.assertRaises(HTTPException) as raised:
                await abort_resumable_upload("not-a-uuid", self.user)
        self.assertEqual(raised.exception.status_code, 400)

    async def test_finished_hv7_secondary_deletion_keeps_completed_video_results(self):
        service = Mock()
        service.status.return_value = {"upload_id": "audio-1", "state": "available"}
        completed = SimpleNamespace(
            job_id="job-1", video_id="video-1", status=JobStatus.COMPLETED,
            config={"hide_mode": "hide_video_7", "hv7_audio_upload_id": "audio-1"},
        )
        with (
            patch("backend.api.routes_upload._resumable_service", return_value=service),
            patch("backend.api.routes_upload.job_manager.list_jobs", return_value=[completed]),
            patch("backend.api.routes_upload.file_store.delete_file") as delete_file,
            patch("backend.api.routes_upload.job_manager.delete_job") as delete_job,
        ):
            response = await abort_resumable_upload("audio-1", self.user)
        self.assertEqual(response, {"ok": True})
        delete_file.assert_called_once_with("audio-1")
        delete_job.assert_not_called()


if __name__ == "__main__":
    unittest.main()
