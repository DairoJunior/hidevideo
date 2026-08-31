from backend.core.metadata_profiles import (
    metadata_options_from_config,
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
    assert first["encoder"] == "Apple QuickTime"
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
    assert with_location["city"] in {
        "São Paulo", "New York", "Toronto", "London", "Paris", "Tokyo",
        "Sydney", "Singapore", "Santiago", "Montevideo", "Buenos Aires",
        "Cidade do México", "San José",
    }


def test_legacy_spoof_alias_maps_to_simulated_mobile():
    assert normalize_metadata_mode("spoof") == "simulate_mobile"


def test_unknown_metadata_profile_fails_closed():
    try:
        normalize_metadata_mode("authentic_iphone")
    except ValueError as exc:
        assert str(exc) == "unsupported_metadata_mode"
    else:
        raise AssertionError("unknown metadata profile was accepted")


def test_metadata_options_normalize_global_and_prefixed_contracts():
    assert metadata_options_from_config({
        "metadata_mode": "simulate_iphone",
        "metadata_seed": 8,
        "metadata_include_location": True,
    }) == {
        "mode": "simulate_iphone",
        "seed": 8,
        "include_location": True,
    }
    assert metadata_options_from_config({
        "hv6_metadata_mode": "spoof",
        "hv6_metadata_seed": 9,
        "hv6_metadata_include_location": False,
    }, prefix="hv6_") == {
        "mode": "simulate_mobile",
        "seed": 9,
        "include_location": False,
    }
    assert metadata_options_from_config({}, prefix="hv7_", default_mode="preserve") == {
        "mode": "preserve",
        "seed": None,
        "include_location": False,
    }


def test_simulated_profile_includes_coherent_location_when_option_is_omitted():
    assert metadata_options_from_config({
        "metadata_mode": "simulate_mobile",
    }) == {
        "mode": "simulate_mobile",
        "seed": None,
        "include_location": True,
    }
    assert metadata_options_from_config({
        "metadata_mode": "simulate_iphone",
        "metadata_include_location": False,
    })["include_location"] is False
