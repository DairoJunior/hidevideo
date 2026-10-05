"""Stable public catalog for HV2 visual variations."""

from dataclasses import dataclass


@dataclass(frozen=True)
class VariationProfile:
    id: str
    label: str
    category: str


PROFILE_ROWS = (
    ("sutil_clean", "Sutil Clean", "geometria_cor"),
    ("warm_crop", "Warm Crop", "cor_quente"),
    ("cool_cinematic", "Cool Cinematic", "cor_fria"),
    ("vibrant_boost", "Vibrant Boost", "saturacao"),
    ("muted_fade", "Muted Fade", "composicao"),
    ("zoom_quente", "Zoom Quente", "cor_quente"),
    ("cinza_suave", "Cinza Suave", "monocromatico"),
    ("reframe_lateral", "Reframe Lateral", "recomposicao"),
    ("sepia_leve", "Sépia Leve", "tom_sepia"),
    ("neon_pop", "Neon Pop", "alta_vibracao"),
    ("foco_central", "Foco Central", "blur_artistico"),
    ("gelo", "Gelo", "cor_fria"),
    ("dark_moody", "Dark Moody", "dark"),
    ("retro_vhs", "Retrô VHS", "retro"),
    ("limpo_pro", "Limpo Pro", "limpeza"),
    ("capa_estatica", "Capa Estática", "especial"),
    ("blur_entrada", "Blur de Entrada", "especial"),
)

CATALOG = tuple(VariationProfile(*row) for row in PROFILE_ROWS)
CATALOG_BY_ID = {profile.id: profile for profile in CATALOG}
