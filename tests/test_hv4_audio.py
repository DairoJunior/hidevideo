import pytest

from backend.audio.hv4_audio import build_hv4_audio_config


def test_hv4_audio_config_is_owned_and_normalized_independently():
    result = build_hv4_audio_config({
        "hv4_audio_enabled": True,
        "hv4_audio_mode": "combined,psycho",
        "hv4_audio_intensity": 0.45,
        "hv4_audio_seed": 21,
    })

    assert result == {
        "enabled": True,
        "mode": "noise,jitter,psycho",
        "intensity": 0.45,
        "profile": "custom",
        "cpu_only": True,
        "seed": 21,
    }


def test_hv4_audio_config_rejects_unknown_transform():
    with pytest.raises(ValueError, match="Unsupported HV4 audio mode"):
        build_hv4_audio_config({"hv4_audio_mode": "mystery"})
