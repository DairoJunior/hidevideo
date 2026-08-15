"""Generate one internally consistent fictitious metadata profile per file."""

import datetime
import secrets
from typing import Dict, Optional


COMMON_DEVICES = [
    {"make": "Apple", "model": "iPhone 15 Pro", "software": "18.2"},
    {"make": "Apple", "model": "iPhone 14", "software": "17.7"},
    {"make": "Apple", "model": "iPhone 13", "software": "17.6.1"},
    {"make": "Samsung", "model": "SM-S928B", "software": "One UI 6.1"},
    {"make": "Samsung", "model": "SM-S921B", "software": "One UI 6.0"},
    {"make": "Samsung", "model": "SM-G991B", "software": "One UI 5.1"},
    {"make": "Google", "model": "Pixel 8 Pro", "software": "Android 14"},
    {"make": "Google", "model": "Pixel 7", "software": "Android 14"},
    {"make": "Xiaomi", "model": "2312DRA50G", "software": "MIUI 14"},
]

COMMON_LOCATIONS = [
    {"lat": 40.7128, "lon": -74.0060, "city": "New York"},
    {"lat": 34.0522, "lon": -118.2437, "city": "Los Angeles"},
    {"lat": 51.5074, "lon": -0.1278, "city": "London"},
    {"lat": 48.8566, "lon": 2.3522, "city": "Paris"},
    {"lat": 35.6762, "lon": 139.6503, "city": "Tokyo"},
    {"lat": -23.5505, "lon": -46.6333, "city": "São Paulo"},
    {"lat": 19.4326, "lon": -99.1332, "city": "Mexico City"},
    {"lat": 55.7558, "lon": 37.6173, "city": "Moscow"},
    {"lat": 1.3521, "lon": 103.8198, "city": "Singapore"},
    {"lat": 28.6139, "lon": 77.2090, "city": "New Delhi"},
    {"lat": 37.5665, "lon": 126.9780, "city": "Seoul"},
    {"lat": 41.0082, "lon": 28.9784, "city": "Istanbul"},
    {"lat": 25.2048, "lon": 55.2708, "city": "Dubai"},
    {"lat": -33.8688, "lon": 151.2093, "city": "Sydney"},
    {"lat": 52.5200, "lon": 13.4050, "city": "Berlin"},
]

COMMON_ENCODERS = ["Lavf60.16.100", "Lavf58.76.100", "Lavf59.27.100"]

_RANDOM = secrets.SystemRandom()


def generate_spoof_profile(
    device: Optional[Dict] = None,
    location: Optional[Dict] = None,
) -> Dict:
    """Return a fresh profile; related device fields remain coherent."""
    device = device or _RANDOM.choice(COMMON_DEVICES)
    location = location or _RANDOM.choice(COMMON_LOCATIONS)
    created = (datetime.datetime.now() - datetime.timedelta(
        days=_RANDOM.randint(0, 6),
    )).replace(
        hour=_RANDOM.randint(8, 22),
        minute=_RANDOM.randint(0, 59),
        second=_RANDOM.randint(0, 59),
        microsecond=0,
    )
    return {
        "make": device["make"],
        "model": device["model"],
        "software": device["software"],
        "city": location["city"],
        "latitude": location["lat"] + _RANDOM.uniform(-0.005, 0.005),
        "longitude": location["lon"] + _RANDOM.uniform(-0.005, 0.005),
        "creation_time": created.strftime("%Y-%m-%dT%H:%M:%S"),
        "encoder": _RANDOM.choice(COMMON_ENCODERS),
    }
