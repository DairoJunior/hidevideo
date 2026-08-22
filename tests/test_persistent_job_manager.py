import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.core.job_manager import JobManager, JobStatus
from backend.storage.job_repository import TERMINAL_JOB_STATUSES


class MemoryJobRepository:
    def __init__(self):
        self.jobs = {}
        self.interrupted = False

    def create(self, job):
        self.jobs[job.job_id] = job
        return job

    def get(self, job_id):
        return self.jobs.get(job_id)

    def list(self):
        return list(self.jobs.values())

    def save(self, job):
        self.jobs[job.job_id] = job

    def delete(self, job_id):
        return self.jobs.pop(job_id, None) is not None

    def interrupt_stale(self):
        self.interrupted = True
        return 2


class MemoryObjectStore:
    def __init__(self):
        self.deleted = []

    def delete(self, key):
        self.deleted.append(key)
        return True


class MemoryFileStore:
    def __init__(self):
        self.object_store = MemoryObjectStore()
        self.deleted_uploads = []

    def delete_file(self, upload_id):
        self.deleted_uploads.append(upload_id)


class PersistentJobManagerTests(unittest.TestCase):
    def test_blocked_is_a_terminal_persistent_status(self):
        self.assertIn(JobStatus.BLOCKED, TERMINAL_JOB_STATUSES)

    def test_job_survives_manager_reconstruction(self):
        repository = MemoryJobRepository()
        first = JobManager(repository=repository)
        job = first.create_job(
            "00000000-0000-0000-0000-000000000010",
            {"hide_mode": "hide_video_1"},
            owner_id="00000000-0000-0000-0000-000000000001",
        )
        first.mark_processing(job.job_id)
        first.update_progress(job.job_id, 25, stage="frames")

        second = JobManager(repository=repository)
        restored = second.get_job(job.job_id)

        self.assertEqual(restored.status, JobStatus.PROCESSING)
        self.assertEqual(restored.progress.percent, 25)
        self.assertEqual(restored.config["schema_version"], 1)

    def test_completed_result_survives_manager_reconstruction(self):
        repository = MemoryJobRepository()
        manager = JobManager(repository=repository)
        job = manager.create_job(
            "00000000-0000-0000-0000-000000000010", {},
            owner_id="00000000-0000-0000-0000-000000000001",
        )
        manager.mark_completed(job.job_id, {"score": 0.9})

        restored = JobManager(repository=repository).get_job(job.job_id)
        self.assertEqual(restored.status, JobStatus.COMPLETED)
        self.assertEqual(restored.results["score"], 0.9)

    def test_startup_interrupts_jobs_left_by_previous_process(self):
        repository = MemoryJobRepository()
        manager = JobManager(repository=repository)

        self.assertEqual(manager.interrupt_stale_jobs(), 2)
        self.assertTrue(repository.interrupted)

    def test_retention_deletes_result_and_source_objects(self):
        repository = MemoryJobRepository()
        manager = JobManager(repository=repository)
        job = manager.create_job(
            "00000000-0000-0000-0000-000000000010", {},
            owner_id="00000000-0000-0000-0000-000000000001",
        )
        job.status = JobStatus.COMPLETED
        job.completed_at = time.time() - 100
        job.result_object_key = "results/owner/job/attempt-0/output.mp4"
        fake_files = MemoryFileStore()

        with patch("backend.storage.file_store.file_store", fake_files):
            self.assertEqual(manager.cleanup_old_jobs(max_age_sec=10), 1)

        self.assertEqual(fake_files.object_store.deleted, [job.result_object_key])
        self.assertEqual(fake_files.deleted_uploads, [job.video_id])
        self.assertNotIn(job.job_id, repository.jobs)


if __name__ == "__main__":
    unittest.main()
