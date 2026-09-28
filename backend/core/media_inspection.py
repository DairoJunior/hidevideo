"""Bounded validation for media uploaded directly to private object storage."""

import hashlib
import tempfile
from dataclasses import dataclass
from pathlib import Path

from backend.core.image_safety import validate_image_file
from backend.core.magic_bytes import is_valid_signature
from backend.core.video_io import get_video_info, validate_video_facts
from backend.core.audio_media_io import validate_audio_facts


@dataclass(frozen=True)
class MediaInspection:
    byte_size: int
    sha256: str
    kind: str
    media_facts: dict


def inspect_object(upload: dict, object_store, workspace_root: Path) -> MediaInspection:
    object_key = str(upload["object_key"])
    kind = str(upload["kind"])
    expected_size = int(upload["expected_size"])
    extension = Path(object_key).suffix.lower()
    root = Path(workspace_root)
    root.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="inspect-", dir=root) as directory:
        local_path = Path(directory) / f"original{extension}"
        metadata = object_store.download_file(object_key, local_path)
        actual_size = local_path.stat().st_size
        if int(metadata.size) != expected_size or actual_size != expected_size:
            raise ValueError("Downloaded object size does not match the upload declaration")

        digest = hashlib.sha256()
        signature = bytearray()
        counted = 0
        with local_path.open("rb") as stream:
            while True:
                chunk = stream.read(1024 * 1024)
                if not chunk:
                    break
                counted += len(chunk)
                digest.update(chunk)
                if len(signature) < 32:
                    signature.extend(chunk[:32 - len(signature)])
        if counted != expected_size:
            raise ValueError("Streamed object size does not match the upload declaration")
        if not is_valid_signature(extension, bytes(signature), kind):
            raise ValueError("Media signature does not match its declared format")

        if kind == "image":
            facts = validate_image_file(local_path)
        elif kind == "video":
            facts = validate_video_facts(get_video_info(str(local_path)))
        elif kind == "audio":
            facts = validate_audio_facts(local_path)
        else:
            raise ValueError("Unsupported media kind")

        return MediaInspection(
            byte_size=counted,
            sha256=digest.hexdigest(),
            kind=kind,
            media_facts=facts,
        )
