"""Canonical, localized catalogue of languages accepted by Whisper."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import unicodedata

from babel import Locale
from whisper.tokenizer import LANGUAGES


PRIORITY_CODES = ("pt", "en", "es", "fr", "de", "it", "zh", "ja", "ko", "ar", "hi", "ru")
CLDR_ALIASES = {
    "jw": "jv",
    "yue": "yue_Hant_HK",
    "zh": "zh_Hans",
    "nn": "nn_NO",
    "ht": "fr_HT",
    "la": "la_VA",
}
PT_OVERRIDES = {"zh": "Chinês mandarim", "yue": "Cantonês", "ht": "Crioulo haitiano"}
NATIVE_OVERRIDES = {"ht": "Kreyòl ayisyen"}


@dataclass(frozen=True)
class LanguageEntry:
    code: str
    label_pt: str
    label_native: str
    label_en: str
    priority: int | None

    def public_dict(self) -> dict:
        return asdict(self)


def normalize_search(value: str) -> str:
    return "".join(
        char
        for char in unicodedata.normalize("NFKD", str(value).casefold())
        if not unicodedata.combining(char)
    )


def _locale(code: str) -> Locale:
    return Locale.parse(CLDR_ALIASES.get(code, code), sep="_")


def _entry(code: str, english: str) -> LanguageEntry:
    locale = _locale(code)
    pt_locale = Locale.parse("pt_BR")
    label_pt = PT_OVERRIDES.get(code) or locale.get_display_name(pt_locale).title()
    native = NATIVE_OVERRIDES.get(code) or locale.get_display_name(locale).title()
    priority = PRIORITY_CODES.index(code) if code in PRIORITY_CODES else None
    return LanguageEntry(code, label_pt, native, english, priority)


def whisper_languages() -> tuple[LanguageEntry, ...]:
    entries = tuple(_entry(code, english) for code, english in LANGUAGES.items())
    return tuple(sorted(entries, key=lambda item: (
        item.priority is None,
        item.priority if item.priority is not None else 999,
        normalize_search(item.label_pt),
        item.code,
    )))


_LANGUAGES = whisper_languages()
_BY_CODE = {item.code: item for item in _LANGUAGES}


def language_by_code(code: str) -> LanguageEntry:
    try:
        return _BY_CODE[str(code).strip().lower()]
    except KeyError as exc:
        raise ValueError(f"unsupported_asr_language:{code}") from exc


def catalogue_version() -> str:
    payload = json.dumps([item.public_dict() for item in _LANGUAGES], ensure_ascii=False, sort_keys=True)
    return f"whisper-{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:12]}"
