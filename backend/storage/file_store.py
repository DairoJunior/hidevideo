"""File storage management for uploads and processing artifacts."""

import logging
import shutil
import uuid
from pathlib import Path
from typing import Optional

from backend.config import UPLOAD_DIR

logger = logging.getLogger(__name__)


class FileStore:
    """Manages uploaded video files."""

    def __init__(self):
        self._files = {}

    def save_upload(
        self, filename: str, content: bytes, owner_id: Optional[str] = None
    ) -> dict:
        """Save an uploaded file and return metadata.

        Args:
            filename: Original filename.
            content: File bytes.
            owner_id: Id of the user who uploaded the file. Used to enforce
                per-user access so one user cannot stream another's upload.

        Returns:
            Dict with video_id, path, filename, size, owner_id.
        """
        video_id = str(uuid.uuid4())[:8]
        ext = Path(filename).suffix or ".mp4"
        safe_name = f"{video_id}{ext}"
        file_path = UPLOAD_DIR / safe_name

        file_path.write_bytes(content)

        metadata = {
            "video_id": video_id,
            "path": str(file_path),
            "filename": filename,
            "size": len(content),
            "size_mb": round(len(content) / (1024 * 1024), 2),
            "owner_id": owner_id,
        }

        self._files[video_id] = metadata
        logger.info(f"Saved upload: {filename} -> {safe_name} ({metadata['size_mb']} MB)")
        return metadata

    def allocate_upload(self, filename: str) -> tuple[str, Path]:
        """Allocate an id and destination path for a streaming upload."""
        video_id = str(uuid.uuid4())[:8]
        ext = Path(filename).suffix or ".mp4"
        return video_id, UPLOAD_DIR / f"{video_id}{ext}"

    def register_disk_upload(
        self,
        video_id: str,
        file_path: Path,
        filename: str,
        owner_id: Optional[str] = None,
    ) -> dict:
        """Register an upload already streamed to ``file_path``."""
        size = file_path.stat().st_size
        metadata = {
            "video_id": video_id,
            "path": str(file_path),
            "filename": filename,
            "size": size,
            "size_mb": round(size / (1024 * 1024), 2),
            "owner_id": owner_id,
        }
        self._files[video_id] = metadata
        logger.info(
            f"Saved streamed upload: {filename} -> {file_path.name} "
            f"({metadata['size_mb']} MB)"
        )
        return metadata

    def replace_content(self, video_id: str, new_path: str) -> Optional[dict]:
        """Replace an uploaded file's content with a new file and refresh size metadata.

        The original file at the stored path is overwritten by the file at
        ``new_path``. The extension/path in metadata is kept the same.

        Args:
            video_id: Existing upload id.
            new_path: Path to the new (e.g. compressed) file.

        Returns:
            Updated metadata dict, or None if the id is unknown.
        """
        meta = self._files.get(video_id)
        if not meta:
            return None

        dest = Path(meta["path"])
        shutil.move(str(new_path), str(dest))

        size = dest.stat().st_size
        meta["size"] = size
        meta["size_mb"] = round(size / (1024 * 1024), 2)
        logger.info(f"Replaced content for {video_id} -> {meta['size_mb']} MB")
        return meta

    def get_file(self, video_id: str) -> Optional[dict]:
        return self._files.get(video_id)

    def get_path(self, video_id: str) -> Optional[str]:
        meta = self._files.get(video_id)
        return meta["path"] if meta else None

    def delete_file(self, video_id: str):
        meta = self._files.pop(video_id, None)
        if meta:
            path = Path(meta["path"])
            if path.exists():
                path.unlink()
            # Also clean up associated .pt embedding file (face reference)
            pt_path = path.with_suffix(".pt")
            if pt_path.exists():
                pt_path.unlink()
            logger.info(f"Deleted file: {video_id}")

    def cleanup_all(self):
        """Remove all uploaded files."""
        for video_id in list(self._files.keys()):
            self.delete_file(video_id)
        # Also clean orphaned files
        if UPLOAD_DIR.exists():
            for f in UPLOAD_DIR.iterdir():
                f.unlink(missing_ok=True)

    def total_upload_bytes(self) -> int:
        """Return the total size (bytes) of tracked uploads on disk."""
        total = 0
        for meta in self._files.values():
            try:
                total += Path(meta["path"]).stat().st_size
            except OSError:
                pass
        return total


# Global singleton
file_store = FileStore()
