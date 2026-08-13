import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.core.job_manager import JobManager, JobStatus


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


class PersistentJobManagerTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
