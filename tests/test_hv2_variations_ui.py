from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_IDS = (
    "sutil_clean",
    "warm_crop",
    "cool_cinematic",
    "vibrant_boost",
    "muted_fade",
    "zoom_quente",
    "cinza_suave",
    "reframe_lateral",
    "sepia_leve",
    "neon_pop",
    "foco_central",
    "gelo",
    "dark_moody",
    "retro_vhs",
    "limpo_pro",
    "capa_estatica",
    "blur_entrada",
)


def _hv2_markup() -> str:
    html = (ROOT / "frontend/index.html").read_text(encoding="utf-8")
    start = html.index('<section id="config-hv2"')
    end = html.index('<section id="config-hv3"', start)
    return html[start:end]


def test_variation_controls_live_inside_hv2_with_one_process_action():
    html = (ROOT / "frontend/index.html").read_text(encoding="utf-8")
    hv2 = _hv2_markup()

    for control_id in (
        "hv2-variation-mode-none",
        "hv2-variation-mode-manual",
        "hv2-variation-mode-automatic",
        "hv2-variation-catalog",
        "hv2-variation-count",
    ):
        assert f'id="{control_id}"' in hv2
    assert html.count('id="btn-process-hv2"') == 1
    assert '<div class="process-buttons-row">' in hv2


def test_manual_catalog_exposes_all_profiles_as_regular_checkbox_cards():
    hv2 = _hv2_markup()

    for template_id in TEMPLATE_IDS:
        assert f'value="{template_id}"' in hv2
        assert f'data-hv2-variation-template="{template_id}"' in hv2
    assert 'type="checkbox"' in hv2
    assert "hv2-static-duration" not in hv2
    assert "capa-estatica-duration" not in hv2


def test_mode_controls_and_selection_feedback_are_accessible():
    hv2 = _hv2_markup()

    assert hv2.count('data-hv2-variation-mode=') == 3
    assert hv2.count('aria-pressed=') >= 3
    assert "<fieldset" in hv2
    assert "<legend" in hv2
    assert 'aria-live="polite"' in hv2
    assert 'role="alert"' in hv2
    for count in range(1, 6):
        assert f'<option value="{count}"' in hv2


def test_each_profile_has_admin_and_regular_user_copy():
    hv2 = _hv2_markup()
    start = hv2.index('id="hv2-variation-catalog"')
    end = hv2.index('</div>\n                </div>', start)
    catalog = hv2[start:end]

    assert catalog.count("<!--A-->") == len(TEMPLATE_IDS)
    assert catalog.count("<!--U-->") == len(TEMPLATE_IDS)
