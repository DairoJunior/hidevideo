from contextlib import contextmanager
from uuid import UUID

from backend.storage.job_repository import PostgresJobRepository
from backend.core.job_manager import JobStatus


JOB_ID = "00000000-0000-0000-0000-000000000041"
ATTEMPT_ID = "00000000-0000-0000-0000-000000000042"


class _Mappings:
    def __init__(self, row):
        self.row = row

    def first(self):
        return self.row


class _Result:
    def __init__(self, row=None):
        self.row = row

    def mappings(self):
        return _Mappings(self.row)


class _Session:
    def __init__(self, row):
        self.row = row
        self.statements = []

    def execute(self, statement):
        self.statements.append(statement)
        return _Result(self.row if len(self.statements) == 1 else None)


class _Database:
    def __init__(self, row):
        self.session = _Session(row)

    @contextmanager
    def get_session(self):
        yield self.session


def _row(**changes):
    values = {
        "id": UUID(JOB_ID),
        "state": "processing",
        "runpod_attempt_id": UUID(ATTEMPT_ID),
        "progress_percent": 40,
    }
    values.update(changes)
    return values


def test_bridge_progress_updates_matching_processing_attempt():
    database = _Database(_row())
    repository = PostgresJobRepository(database)

    outcome = repository.update_bridge_progress(
        JOB_ID,
        ATTEMPT_ID,
        percent=55,
        stage="protecting",
        frame_current=12,
        frame_total=20,
        message="batch",
    )

    assert outcome == "updated"
    assert len(database.session.statements) == 2
    parameters = database.session.statements[1].compile().params
    assert parameters["progress_percent"] == 55
    assert parameters["stage"] == "protecting"
    assert parameters["processed_frames"] == 12
    assert parameters["total_frames"] == 20
    assert parameters["message"] == "batch"


def test_prepare_attempt_persists_only_on_fresh_pending_job():
    database = _Database(_row(state="pending", runpod_attempt_id=None, progress_percent=0))
    repository = PostgresJobRepository(database)

    assert repository.prepare_runpod_attempt(JOB_ID, ATTEMPT_ID) is True
    parameters = database.session.statements[1].compile().params
    assert parameters["runpod_attempt_id"] == UUID(ATTEMPT_ID)
    assert parameters["runpod_request_id"] is None


def test_provider_request_id_is_bound_to_matching_attempt_even_after_claim():
    database = _Database(_row())
    repository = PostgresJobRepository(database)

    assert repository.record_runpod_request(
        JOB_ID, ATTEMPT_ID, "provider-request-1",
    ) is True
    parameters = database.session.statements[1].compile().params
    assert parameters["runpod_request_id"] == "provider-request-1"


def test_bridge_progress_rejects_regression_without_writing():
    database = _Database(_row(progress_percent=56))
    repository = PostgresJobRepository(database)

    outcome = repository.update_bridge_progress(
        JOB_ID, ATTEMPT_ID, percent=55, stage="", frame_current=0,
        frame_total=0, message="",
    )

    assert outcome == "progress_regression"
    assert len(database.session.statements) == 1


def test_bridge_progress_rejects_stale_attempt_without_writing():
    database = _Database(_row(runpod_attempt_id=UUID(int=99)))
    repository = PostgresJobRepository(database)

    outcome = repository.update_bridge_progress(
        JOB_ID, ATTEMPT_ID, percent=55, stage="", frame_current=0,
        frame_total=0, message="",
    )

    assert outcome == "stale_attempt"
    assert len(database.session.statements) == 1


def test_bridge_progress_rejects_late_terminal_callback():
    database = _Database(_row(state="completed"))
    repository = PostgresJobRepository(database)

    outcome = repository.update_bridge_progress(
        JOB_ID, ATTEMPT_ID, percent=55, stage="", frame_current=0,
        frame_total=0, message="",
    )

    assert outcome == "completed"
    assert len(database.session.statements) == 1


def test_stale_attempt_cannot_publish_or_finalize_result():
    database = _Database(_row(runpod_attempt_id=UUID(int=99)))
    repository = PostgresJobRepository(database)
    published = []

    outcome = repository.finalize_bridge_job(
        JOB_ID,
        JobStatus.COMPLETED,
        attempt_id=ATTEMPT_ID,
        payload={"result": "new"},
        publish=lambda _job: published.append(True) or [],
    )

    assert outcome == "stale_attempt"
    assert published == []
    assert len(database.session.statements) == 1
