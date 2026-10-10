from pathlib import Path

import pytest

from backend.audio.transform_registry import resolve_audio_profile


def test_balanced_profile_resolves_to_stable_cpu_chain():
    profile = resolve_audio_profile("balanced")

    assert profile.cpu_only is True
    assert profile.modes == ("noise", "jitter", "psycho")
    assert profile.intensity == 0.35


def test_complete_profile_contains_every_registered_transform_once():
    profile = resolve_audio_profile("complete")

    assert profile.modes == (
        "noise", "jitter", "psycho", "pitch", "formant", "notch", "room",
        "phase", "quantize", "dither",
    )
    assert len(profile.modes) == len(set(profile.modes))


def test_custom_profile_expands_legacy_aliases_and_deduplicates():
    profile = resolve_audio_profile(
        "custom", custom_modes="combined,noise,psycho,jitter", intensity=0.5
    )

    assert profile.modes == ("noise", "jitter", "psycho")
    assert profile.intensity == 0.5


@pytest.mark.parametrize("profile", ["unknown", "", "platform_magic"])
def test_unknown_audio_profile_fails_closed(profile):
    with pytest.raises(ValueError, match="unsupported_audio_profile"):
        resolve_audio_profile(profile)


def test_custom_profile_rejects_unknown_transform():
    with pytest.raises(ValueError, match="unsupported_audio_transform"):
        resolve_audio_profile("custom", custom_modes="noise,hidden_channel")
