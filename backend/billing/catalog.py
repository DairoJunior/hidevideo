"""Public plan capabilities; external checkout identifiers live in configuration."""

from dataclasses import dataclass
from types import MappingProxyType
from typing import Optional


SUPPORTED_FEATURES = frozenset(
    {
        "hide_video_1", "hide_video_2", "hide_video_3", "hide_video_4",
        "hide_video_5", "hide_video_6", "hide_video_7",
        "hide_image_1", "hide_image_2",
        "media_tools",
    }
)


@dataclass(frozen=True)
class PlanDefinition:
    slug: str
    display_name: str
    price_cents: int
    video_limit: Optional[int]
    image_limit: Optional[int]
    features: frozenset[str]


PLANS = MappingProxyType(
    {
        "essential": PlanDefinition(
            "essential", "Essencial", 4900, 10, 40, SUPPORTED_FEATURES
        ),
        "professional": PlanDefinition(
            "professional", "Profissional", 8900, 20, 100, SUPPORTED_FEATURES
        ),
        "scale": PlanDefinition(
            "scale", "Escala", 19900, None, None, SUPPORTED_FEATURES
        ),
    }
)
