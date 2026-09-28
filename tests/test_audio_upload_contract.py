from backend.config import SUPPORTED_AUDIO_FORMATS
from backend.core.magic_bytes import is_valid_signature


def test_audio_extensions_are_closed_and_include_common_ffmpeg_inputs():
    assert {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg"} <= SUPPORTED_AUDIO_FORMATS


def test_audio_magic_bytes_are_checked_by_declared_format():
    assert is_valid_signature(".wav", b"RIFF\x00\x00\x00\x00WAVEfmt ", "audio")
    assert not is_valid_signature(".wav", b"not a wave file", "audio")
    assert is_valid_signature(".flac", b"fLaC\x00\x00\x00\x00", "audio")
    assert is_valid_signature(".ogg", b"OggS\x00\x00\x00\x00", "audio")
