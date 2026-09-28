"""Magic-byte (file signature) validation for uploads.

A cheap first line of defense that runs *before* an uploaded file is written
to disk or handed to ffmpeg/OpenCV. It confirms that the actual byte content
matches the claimed extension, so a file disguised with a permitted extension
(e.g. a script renamed to ``clip.mp4``) is rejected up front. This complements
— it does not replace — the deeper validation done later by ffprobe/OpenCV.
"""

from __future__ import annotations

# Video container signatures.
#
# MP4/MOV (ISO Base Media File Format): the ``ftyp`` box marker sits at bytes
# 4..8; the preceding 4 bytes are the box size (variable), so we match on the
# marker at offset 4 rather than a fixed prefix.
# AVI: RIFF container tagged "AVI " at offset 8.
# MKV/WebM: EBML header magic ``1A 45 DF A3`` at offset 0.
_EBML_MAGIC = b"\x1a\x45\xdf\xa3"


def _looks_like_video(ext: str, data: bytes) -> bool:
    """Return True if ``data`` plausibly matches the video ``ext``."""
    if len(data) < 12:
        return False

    if ext in (".mp4", ".mov"):
        # ftyp marker at offset 4 (covers most MP4/MOV; some files also start
        # with other ISO-BMFF boxes like "moov"/"free"/"mdat"/"skip"/"wide").
        marker = data[4:8]
        return marker in (b"ftyp", b"moov", b"mdat", b"free", b"skip", b"wide")

    if ext == ".avi":
        return data[0:4] == b"RIFF" and data[8:12] == b"AVI "

    if ext == ".mkv":
        return data[0:4] == _EBML_MAGIC

    # Unknown extension: don't block here (extension allow-list handles it).
    return True


def _looks_like_image(ext: str, data: bytes) -> bool:
    """Return True if ``data`` plausibly matches the image ``ext``."""
    if ext in (".jpg", ".jpeg"):
        return data[0:3] == b"\xff\xd8\xff"
    if ext == ".png":
        return data[0:8] == b"\x89PNG\r\n\x1a\n"
    return True


def _looks_like_audio(ext: str, data: bytes) -> bool:
    if ext == ".wav":
        return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE"
    if ext == ".flac":
        return data[:4] == b"fLaC"
    if ext == ".ogg":
        return data[:4] == b"OggS"
    if ext == ".mp3":
        return data[:3] == b"ID3" or (len(data) >= 2 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0)
    if ext == ".m4a":
        return len(data) >= 8 and data[4:8] == b"ftyp"
    if ext == ".aac":
        return len(data) >= 2 and data[0] == 0xFF and data[1] & 0xF0 == 0xF0
    return True


def is_valid_signature(ext: str, data: bytes, kind: str) -> bool:
    """Validate an uploaded file's magic bytes against its extension.

    Args:
        ext: Lower-case file extension including the dot (e.g. ".mp4").
        data: The (start of the) uploaded file content.
        kind: Either "video" or "image".

    Returns:
        True if the signature matches (or the type is not one we check),
        False if there is a clear mismatch and the upload should be rejected.
    """
    if kind == "video":
        return _looks_like_video(ext, data)
    if kind == "image":
        return _looks_like_image(ext, data)
    if kind == "audio":
        return _looks_like_audio(ext, data)
    return True
