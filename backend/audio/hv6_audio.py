"""Audio configuration owned exclusively by Hide Video 6."""

from backend.audio.transform_registry import resolve_audio_profile


def build_hv6_audio_config(config: dict) -> dict:
    intensity = float(config.get("hv6_audio_intensity", 0.35))
    requested_profile = str(config.get("hv6_audio_profile", "custom"))
    requested_modes = str(config.get("hv6_audio_mode", "combined"))
    try:
        profile = resolve_audio_profile(
            requested_profile,
            custom_modes=requested_modes,
            intensity=intensity,
        )
    except ValueError as exc:
        raise ValueError("Unsupported HV6 audio mode") from exc
    return {
        "enabled": bool(config.get("hv6_audio_enabled", False)),
        "mode": ",".join(profile.modes),
        "intensity": profile.intensity,
        "profile": profile.id,
        "cpu_only": profile.cpu_only,
        "seed": config.get("hv6_audio_seed"),
    }
