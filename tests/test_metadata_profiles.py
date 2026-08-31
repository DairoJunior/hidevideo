from backend.core.metadata_profiles import (
    normalize_metadata_mode,
    resolve_metadata_profile,
)


def test_simulated_iphone_is_coherent_reproducible_and_labeled():
    first = resolve_metadata_profile("simulate_iphone", seed=42)
    second = resolve_metadata_profile("simulate_iphone", seed=42)

    assert first == second
    assert first["make"] == "Apple"
    assert first["origin"] == "simulated"
    assert first["model"] in {"iPhone 17", "iPhone 17 Pro", "iPhone 17 Pro Max", "iPhone Air"}
    assert first["os_name"] == "iOS"
    assert first["profile_version"] == "2026.08"
    assert "latitude" not in first
    assert "longitude" not in first


def test_simulated_mobile_location_is_opt_in_and_labeled():
    without_location = resolve_metadata_profile("simulate_mobile", seed=8)
    with_location = resolve_metadata_profile(
        "simulate_mobile", seed=8, include_location=True
    )

    assert "latitude" not in without_location
    assert with_location["origin"] == "simulated"
    assert isinstance(with_location["latitude"], float)
    assert isinstance(with_location["longitude"], float)


def test_legacy_spoof_alias_maps_to_simulated_mobile():
    assert normalize_metadata_mode("spoof") == "simulate_mobile"


def test_unknown_metadata_profile_fails_closed():
    try:
        normalize_metadata_mode("authentic_iphone")
    except ValueError as exc:
        assert str(exc) == "unsupported_metadata_mode"
    else:
        raise AssertionError("unknown metadata profile was accepted")
