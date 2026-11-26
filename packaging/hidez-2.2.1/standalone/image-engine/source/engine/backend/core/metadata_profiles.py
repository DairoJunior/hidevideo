"""Closed, explicitly simulated metadata profiles for local media tests."""

from __future__ import annotations

import datetime as dt
import random
import secrets
from typing import Any, Dict, Optional


IPHONE_DEVICES = (
    {"make": "Apple", "model": "iPhone 15 Pro", "software": "18.2"},
    {"make": "Apple", "model": "iPhone 14", "software": "17.7"},
    {"make": "Apple", "model": "iPhone 13", "software": "17.6.1"},
)

MOBILE_DEVICES = IPHONE_DEVICES + (
    {"make": "Samsung", "model": "SM-S928B", "software": "One UI 6.1"},
    {"make": "Samsung", "model": "SM-S921B", "software": "One UI 6.0"},
    {"make": "Google", "model": "Pixel 8 Pro", "software": "Android 14"},
    {"make": "Google", "model": "Pixel 7", "software": "Android 14"},
    {"make": "Xiaomi", "model": "2312DRA50G", "software": "MIUI 14"},
)

SIMULATED_LOCATIONS = (
    {"lat": -23.5505, "lon": -46.6333, "city": "São Paulo"},
    {"lat": 40.7128, "lon": -74.0060, "city": "New York"},
    {"lat": 51.5074, "lon": -0.1278, "city": "London"},
    {"lat": 35.6762, "lon": 139.6503, "city": "Tokyo"},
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
        "encoder": rng.choice(ENCODERS),
        "origin": "simulated",
    }
    if include_location:
        location = rng.choice(SIMULATED_LOCATIONS)
        profile.update(
            city=location["city"],
            latitude=location["lat"] + rng.uniform(-0.005, 0.005),
            longitude=location["lon"] + rng.uniform(-0.005, 0.005),
        )
    return profile
