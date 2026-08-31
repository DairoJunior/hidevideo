from backend.audio.asr_languages import (
    PRIORITY_CODES,
    catalogue_version,
    language_by_code,
    whisper_languages,
)


def test_priority_languages_are_first_and_catalogue_is_complete():
    entries = whisper_languages()
    assert tuple(item.code for item in entries[:12]) == PRIORITY_CODES
    assert len(entries) >= 90
    assert len({item.code for item in entries}) == len(entries)


def test_catalogue_has_localized_search_fields():
    chinese = language_by_code("zh")
    assert chinese.label_pt == "Chinês mandarim"
    assert chinese.label_native
    assert chinese.label_en == "chinese"
    assert catalogue_version().startswith("whisper-")


def test_unknown_language_is_rejected():
    try:
        language_by_code("xx-invalid")
    except ValueError as exc:
        assert "unsupported_asr_language" in str(exc)
    else:
        raise AssertionError("unknown code was accepted")
