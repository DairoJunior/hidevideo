import inspect
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.core.job_manager import Job, JobArtifact, JobManager, JobStatus


class _Repository:
    def __init__(self, job, artifacts):
        self.job = job
        self.artifacts = artifacts
        self.deleted = []

    def get(self, job_id):
        return self.job if self.job and self.job.job_id == job_id else None

    def list(self):
        return [self.job] if self.job else []

    def list_artifacts(self, job_id):
        return list(self.artifacts)

    def delete(self, job_id):
        self.deleted.append(job_id)
        self.job = None
        return True


class _ObjectStore:
    def __init__(self):
        self.deleted = []

    def delete(self, key):
        self.deleted.append(key)


class _FileStore:
    def __init__(self):
        self.object_store = _ObjectStore()
        self.deleted_uploads = []

    def delete_file(self, upload_id):
        self.deleted_uploads.append(upload_id)


class ExportRetentionTests(unittest.TestCase):
    def test_download_does_not_schedule_immediate_cleanup(self):
        from backend.api import routes_export

        source = inspect.getsource(routes_export.export_video)
        self.assertNotIn("BackgroundTask", source)
        self.assertNotIn("_cleanup_after_download", source)

    def test_delete_job_removes_every_remote_artifact_and_local_variation(self):
        with tempfile.TemporaryDirectory() as root:
            job = Job(
                job_id="job-1", video_id="upload-1", owner_id="owner",
                status=JobStatus.COMPLETED, workspace_root=Path(root),
                result_object_key="results/base.mp4",
            )
            variation = job.job_dir / "variations" / "var01.mp4"
            job_directory = job.job_dir
            variation.parent.mkdir(parents=True, exist_ok=True)
            variation.write_bytes(b"variation")
            artifacts = [
                JobArtifact(job.job_id, "var01", "variation", "var01.mp4", object_key="results/var01.mp4"),
                JobArtifact(job.job_id, "bundle", "zip", "variations.zip", object_key="results/bundle.zip"),
            ]
            repository = _Repository(job, artifacts)
            manager = JobManager(repository)
            files = _FileStore()

            with patch("backend.storage.file_store.file_store", files):
                self.assertTrue(manager.delete_job(job.job_id))

            self.assertEqual(
                files.object_store.deleted,
                ["results/base.mp4", "results/var01.mp4", "results/bundle.zip"],
            )
            self.assertFalse(job_directory.exists())
            self.assertEqual(repository.deleted, [job.job_id])

    def test_retention_removes_secondary_objects_before_expiring_job(self):
        with tempfile.TemporaryDirectory() as root:
            job = Job(
                job_id="job-2", video_id="upload-2", owner_id="owner",
                status=JobStatus.COMPLETED, workspace_root=Path(root),
                result_object_key="results/base.mp4",
                completed_at=time.time() - 100,
            )
            repository = _Repository(job, [
                JobArtifact(job.job_id, "var01", "variation", "var01.mp4", object_key="results/var01.mp4"),
            ])
            manager = JobManager(repository)
            files = _FileStore()

            with patch("backend.storage.file_store.file_store", files):
                self.assertEqual(manager.cleanup_old_jobs(max_age_sec=10), 1)

            self.assertEqual(files.object_store.deleted, ["results/base.mp4", "results/var01.mp4"])
            self.assertEqual(repository.deleted, [job.job_id])


if __name__ == "__main__":
    unittest.main()
