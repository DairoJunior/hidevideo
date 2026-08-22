from types import SimpleNamespace
from uuid import uuid4

from backend.models.artifact_repository import PostgresModelRepository


class _Result:
    def __init__(self, release_id):
        self.release_id = release_id

    def scalar_one(self):
        return self.release_id


class _Session:
    def __init__(self, release_id):
        self.release_id = release_id
        self.statements = []

    def execute(self, statement):
        self.statements.append(statement)
        return _Result(self.release_id)


class _Context:
    def __init__(self, session):
        self.session = session

    def __enter__(self):
        return self.session

    def __exit__(self, *_args):
        return False


class _Database:
    def __init__(self, release_id):
        self.session = _Session(release_id)

    def get_session(self):
        return _Context(self.session)


def test_seed_manifest_inserts_inactive_before_promoting(monkeypatch):
    release_id = uuid4()
    database = _Database(release_id)
    repository = PostgresModelRepository(database)
    promoted = []
    monkeypatch.setattr(repository, "promote_release", promoted.append)
    artifact = SimpleNamespace(
        id="model-a", version="1", r2_key="models/a", sha256="a" * 64,
        size_bytes=10, destination="model-a.bin", required=True,
        modules=("hide_video_5",), runtime_constraint=None,
    )
    manifest = SimpleNamespace(release="release-a", artifacts=(artifact,))

    result = repository.seed_manifest(manifest, "b" * 64, activate=True)

    insert_params = database.session.statements[0].compile().params
    assert insert_params["active"] is False
    assert insert_params["status"] == "candidate"
    assert promoted == [release_id]
    assert result == release_id
