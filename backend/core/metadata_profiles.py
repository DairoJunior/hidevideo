"""Closed, explicitly simulated metadata profiles for local media tests."""

from __future__ import annotations

import datetime as dt
import random
import secrets
from typing import Any, Dict, Optional


IPHONE_DEVICES = (
    {"make": "Apple", "model": "iPhone 17", "os_name": "iOS", "software": "26.0", "encoder": "Apple QuickTime"},
    {"make": "Apple", "model": "iPhone 17 Pro", "os_name": "iOS", "software": "26.0", "encoder": "Apple QuickTime"},
    {"make": "Apple", "model": "iPhone 17 Pro Max", "os_name": "iOS", "software": "26.0", "encoder": "Apple QuickTime"},
    {"make": "Apple", "model": "iPhone Air", "os_name": "iOS", "software": "26.0", "encoder": "Apple QuickTime"},
)

MOBILE_DEVICES = IPHONE_DEVICES + (
    {"make": "Samsung", "model": "SM-S938B", "os_name": "Android", "software": "One UI 8", "encoder": "Samsung Camera"},
    {"make": "Google", "model": "Pixel 10 Pro", "os_name": "Android", "software": "Android 16", "encoder": "Google Camera"},
    {"make": "Xiaomi", "model": "Xiaomi 15 Ultra", "os_name": "Android", "software": "HyperOS 2", "encoder": "Xiaomi Camera"},
)

SIMULATED_LOCATIONS = (
    {"lat": -23.5505, "lon": -46.6333, "city": "São Paulo"},
    {"lat": 40.7128, "lon": -74.0060, "city": "New York"},
    {"lat": 43.6532, "lon": -79.3832, "city": "Toronto"},
    {"lat": 51.5074, "lon": -0.1278, "city": "London"},
    {"lat": 48.8566, "lon": 2.3522, "city": "Paris"},
    {"lat": 35.6762, "lon": 139.6503, "city": "Tokyo"},
    {"lat": -33.8688, "lon": 151.2093, "city": "Sydney"},
    {"lat": 1.3521, "lon": 103.8198, "city": "Singapore"},
    {"lat": -33.4489, "lon": -70.6693, "city": "Santiago"},
    {"lat": -34.9011, "lon": -56.1645, "city": "Montevideo"},
    {"lat": -34.6037, "lon": -58.3816, "city": "Buenos Aires"},
    {"lat": 19.4326, "lon": -99.1332, "city": "Cidade do México"},
    {"lat": 9.9281, "lon": -84.0907, "city": "San José"},
)

ENCODERS = ("Lavf60.16.100", "Lavf59.27.100", "Lavf58.76.100")
METADATA_MODES = frozenset(
    {"preserve", "strip", "simulate_iphone", "simulate_mobile"}
)


def normalize_metadata_mode(mode: str) -> str:
    """Normalize the legacy alias while rejecting unknown public modes."""
    normalized = "simulate_mobile" if str(mode) == "spoof" else str(mode)
    if normalized not in METADATA_MODES:
        raise ValueError("unsupported_metadata_mode")
    return normalized


def _rng(seed: Optional[int]):
    return random.Random(seed) if seed is not None else secrets.SystemRandom()


def resolve_metadata_profile(
    mode: str,
    seed: Optional[int] = None,
    include_location: bool = False,
) -> Dict[str, Any]:
    """Resolve one coherent profile and label its origin unambiguously."""
    normalized = normalize_metadata_mode(mode)
    if normalized == "preserve":
        return {"origin": "original"}
    if normalized == "strip":
        return {"origin": "removed"}

    rng = _rng(seed)
    devices = IPHONE_DEVICES if normalized == "simulate_iphone" else MOBILE_DEVICES
    device = dict(rng.choice(devices))
    days_ago = rng.randint(0, 6)
    created_date = dt.date.today() - dt.timedelta(days=days_ago)
    created = dt.datetime.combine(
        created_date,
        dt.time(
            hour=rng.randint(8, 22),
            minute=rng.randint(0, 59),
            second=rng.randint(0, 59),
        ),
    )
    profile: Dict[str, Any] = {
        **device,
        "creation_time": created.strftime("%Y-%m-%dT%H:%M:%S"),
        "encoder": device.get("encoder", rng.choice(ENCODERS)),
        "origin": "simulated",
        "profile_version": "2026.08",
    }
    if include_location:
        location = rng.choice(SIMULATED_LOCATIONS)
        profile.update(
            city=location["city"],
            latitude=location["lat"] + rng.uniform(-0.005, 0.005),
            longitude=location["lon"] + rng.uniform(-0.005, 0.005),
        )
    return profile


def metadata_options_from_config(
    config: Dict[str, Any], prefix: str = "", default_mode: str = "strip"
) -> Dict[str, Any]:
    """Return the normalized metadata contract for any module adapter."""
    mode = normalize_metadata_mode(config.get(f"{prefix}metadata_mode", default_mode))
    location_key = f"{prefix}metadata_include_location"
    configured_location = config.get(location_key)
    include_location = (
        bool(configured_location)
        if configured_location is not None
        else mode in {"simulate_iphone", "simulate_mobile"}
    )
    return {
        "mode": mode,
        "seed": config.get(f"{prefix}metadata_seed"),
        "include_location": include_location,
    }
