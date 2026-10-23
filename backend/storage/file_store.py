"""Disk streaming backed by a durable PostgreSQL upload catalog."""

import hashlib
import mimetypes
import os
import shutil
import uuid
from pathlib import Path
from typing import Optional

from backend.config import SUPPORTED_AUDIO_FORMATS, UPLOAD_DIR, get_object_storage_backend
from backend.persistence.database import get_database
from backend.storage.upload_repository import UploadRepository


class FileStore:
    def __init__(self, repository=None, upload_root=None, object_store=None):
        self._repository = repository
        self._object_store = object_store
        self._root = Path(upload_root or UPLOAD_DIR).resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    @property
    def object_store(self):
        if get_object_storage_backend() == "disk":
            return None
        if self._object_store is None and os.environ.get("R2_ENDPOINT_URL"):
            from backend.storage.object_store import ObjectStore
            self._object_store = ObjectStore.from_environment()
        return self._object_store

    @property
    def repository(self):
        if self._repository is None:
            self._repository = UploadRepository(get_database())
        return self._repository

    def _resolve_relative(self, relative: str) -> Path:
        candidate = (self._root / relative).resolve()
        if candidate != self._root and self._root not in candidate.parents:
            raise ValueError("Upload path escapes configured storage root")
        return candidate

    def allocate_upload(self, filename, owner_id=None, kind="video"):
        upload_id = str(uuid.uuid4())
        ext = Path(filename).suffix.lower() or ".mp4"
        relative = f"{upload_id}{ext}"
        if owner_id:
            self.repository.create_pending(
                upload_id=upload_id, owner_id=owner_id, filename=filename,
                media_type=mimetypes.guess_type(filename)[0] or "application/octet-stream",
                path=relative, kind=kind,
            )
        return upload_id, self._resolve_relative(relative)

    @staticmethod
    def _checksum(path):
        digest = hashlib.sha256()
        with Path(path).open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def register_disk_upload(self, video_id, file_path, filename, owner_id=None, kind=None):
        path = Path(file_path).resolve()
        if self._root not in path.parents:
            raise ValueError("Upload path escapes configured storage root")
        relative = str(path.relative_to(self._root))
        # Tests may call allocation without an owner; create the record here.
        if not self.repository.exists(video_id):
            self.repository.create_pending(
                upload_id=video_id, owner_id=owner_id, filename=filename,
                media_type=mimetypes.guess_type(filename)[0] or "application/octet-stream",
                path=relative,
                kind=kind or (
                    "image" if Path(filename).suffix.lower() in {".jpg", ".jpeg", ".png"}
                    else "audio" if Path(filename).suffix.lower() in SUPPORTED_AUDIO_FORMATS
                    else "video"
                ),
            )
        object_key = None
        storage_backend = get_object_storage_backend()
        if self.object_store is not None:
            suffix = Path(filename).suffix.lower() or ".bin"
            object_key = f"uploads/{owner_id}/{video_id}/source{suffix}"
            self.object_store.put_file(object_key, path)
        record = self.repository.mark_available(
            video_id, size=path.stat().st_size, checksum=self._checksum(path), media_facts={},
            object_key=object_key, storage_backend=storage_backend,
        )
        record = dict(record)
        # Keep the public API's historical field name while the persistence
        # layer uses the clearer ``upload_id`` name internally.
        record.setdefault("upload_id", video_id)
        record["video_id"] = video_id
        record["path"] = str(path)
        return record

    def save_upload(self, filename, content, owner_id=None):
        video_id, path = self.allocate_upload(filename, owner_id, kind="image")
        path.write_bytes(content)
        return self.register_disk_upload(video_id, path, filename, owner_id)

    def get_file(self, video_id):
        record = self.repository.get(video_id)
        if not record:
            return None
        record = dict(record)
        local_path = self._resolve_relative(record["path"])
        if not local_path.exists() and record.get("object_key") and self.object_store is not None:
            self.object_store.download_file(record["object_key"], local_path)
        record["path"] = str(local_path)
        return record

    def publish_shared(self, video_id):
        record = self.repository.get(video_id)
        if not record:
            return None
        if self.object_store is None:
            return record
        path = self._resolve_relative(record["path"])
        if not path.is_file():
            raise FileNotFoundError(path)
        object_key = record.get("object_key") or (
            f"uploads/{record['owner_id']}/{video_id}/source{path.suffix.lower() or '.bin'}"
        )
        self.object_store.put_file(object_key, path)
        return self.repository.mark_available(
            video_id, size=path.stat().st_size, checksum=self._checksum(path),
            media_facts=record.get("video_info", {}), object_key=object_key,
            storage_backend=get_object_storage_backend(),
        )

    def get_path(self, video_id):
        record = self.get_file(video_id)
        return record["path"] if record else None

    def replace_content(self, video_id, new_path):
        record = self.get_file(video_id)
        if not record:
            return None
        destination = Path(record["path"])
        shutil.move(str(new_path), str(destination))
        updated = self.repository.replace_content(
            video_id, size=destination.stat().st_size, checksum=self._checksum(destination),
            media_facts=record.get("video_info", {}),
            object_key=record.get("object_key"), storage_backend=record.get("storage_backend"),
        )
        if record.get("object_key") and self.object_store is not None:
            self.object_store.put_file(record["object_key"], destination)
        if updated:
            updated = dict(updated)
            updated["path"] = str(destination)
        return updated

    def update_media_facts(self, video_id, facts):
        record = self.get_file(video_id)
        if not record:
            return None
        path = Path(record["path"])
        updated = self.repository.mark_available(
            video_id, size=path.stat().st_size, checksum=self._checksum(path), media_facts=facts
        )
        updated = dict(updated)
        updated["path"] = str(path)
        return updated

    def delete_file(self, video_id):
        record = self.repository.get(video_id)
        if record:
            path = self._resolve_relative(record["path"])
            path.unlink(missing_ok=True)
            path.with_suffix(".pt").unlink(missing_ok=True)
            if record.get("object_key") and self.object_store is not None:
                self.object_store.delete(record["object_key"])
        self.repository.mark_deleted(video_id)

    def cleanup_all(self):
        for path in self._root.iterdir():
            if path.is_file():
                path.unlink(missing_ok=True)

    def total_upload_bytes(self):
        return self.repository.total_available_bytes()


file_store = FileStore()
