"""Where an impersonation reference comes from.

`face_mode="impersonate"` needs two things about the photo a user uploaded:
the embedding, and — for the ensemble path — the image itself. Resolving them
used to mean importing `backend.storage.file_store` from inside an attack,
which is the one place the DB-less engine reached into the control plane. A
Runpod worker holds no database credentials and has no local upload directory,
so on that path the lookup could only ever have returned nothing.

Both are resolved from paths the caller supplies instead. The control plane
puts the object keys in the job config, the worker downloads them next to the
video and passes the local paths down; nothing here has to know where an
upload lives.

The `file_store` lookup survives as a fallback for exactly one caller: the
desktop build, which runs the pipeline in-process against a local store and
has no control plane to have resolved anything. That import stays local to
the function so an engine-only environment never has to satisfy it.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


def _from_local_store(reference_id: str) -> Optional[Path]:
    """The desktop path: ask the local file store where the image is.

    Returns None on any failure, including the import itself — an engine
    running without `backend/` is the normal case now, not an error.
    """
    try:
        from backend.storage.file_store import file_store
    except Exception:  # pragma: no cover - depends on the deployment
        return None

    record = file_store.get_file(reference_id)
    if not record:
        return None
    return Path(record["path"])


def image_path(reference_id: Optional[str], paths: Optional[dict]) -> Optional[str]:
    """The reference photo, for the ensemble crop."""
    if paths and paths.get("image"):
        candidate = Path(paths["image"])
        return str(candidate) if candidate.is_file() else None
    if not reference_id:
        return None
    resolved = _from_local_store(reference_id)
    return str(resolved) if resolved and resolved.is_file() else None


def embedding_path(reference_id: Optional[str], paths: Optional[dict]) -> Optional[Path]:
    """The `.pt` the reference-face task produced."""
    if paths and paths.get("embedding"):
        candidate = Path(paths["embedding"])
        return candidate if candidate.is_file() else None
    if not reference_id:
        return None
    resolved = _from_local_store(reference_id)
    if resolved is None:
        return None
    # The desktop store writes the embedding beside the image, same stem.
    candidate = resolved.with_suffix(".pt")
    return candidate if candidate.is_file() else None


def load_embedding(reference_id: Optional[str], paths: Optional[dict], device, torch):
    """Load the reference embedding, or None when there is not one.

    `torch` is passed in rather than imported: this module is imported by
    attacks that already hold it, and importing it here would make a module
    about paths depend on the deep-learning stack.

    `weights_only=True` because this file came from a bucket, and a pickle
    that can execute on load is not something a worker should offer an
    uploader.
    """
    path = embedding_path(reference_id, paths)
    if path is None:
        return None
    try:
        embedding = torch.load(str(path), map_location=device, weights_only=True)
    except Exception as error:
        logger.warning("Could not load the reference embedding from %s: %s", path, error)
        return None
    logger.info(
        "Targeted face attack: pre-loaded reference embedding from %s (shape=%s)",
        path, tuple(embedding.shape),
    )
    return embedding
