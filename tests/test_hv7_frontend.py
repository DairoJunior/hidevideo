from pathlib import Path

from backend.auth.models import User
from backend.auth.page_filter import render_index_html


ROOT = Path(__file__).resolve().parents[1]


def _html() -> str:
    return (ROOT / "frontend/index.html").read_text(encoding="utf-8")


def test_hv7_uses_one_mp3_dropzone_and_shared_hv2_controls():
    html = _html()
    assert html.count('id="hv7-audio-input"') == 1
    assert 'accept="audio/mpeg,.mp3"' in html
    assert 'id="hv7-audio-status"' in html
    assert 'id="hv7-audio-filename"' in html
    assert 'id="hv7-audio-replace"' in html
    assert 'id="hv7-audio-remove"' in html
    assert 'Proteção HV2' in html
    assert 'Edições e variações' in html
    assert 'Hide Audio 5.1' in html
    assert html.count('id="hv2-variation-catalog"') == 1
    assert 'value="capa_estatica"' in html
    assert 'value="blur_entrada"' in html
    primary_picker = html[html.index('id="file-input"') - 120:html.index('id="file-input"') + 220]
    assert "audio/*" not in primary_picker


def test_old_hv7_audio_lab_controls_are_removed():
    html = _html()
    for old_id in (
        "hv7-audio-profile",
        "hv7-audio-intensity",
        "hv7-ab-enabled",
        "hv7-ab-layout",
        "hv7-audio-modes",
        "hv7-seed",
    ):
        assert f'id="{old_id}"' not in html


def test_gain_slider_is_available_to_both_roles_without_technical_modes():
    html = _html()
    regular = render_index_html(
        html, User(id="u", username="user", password_hash="", role="user")
    )
    admin = render_index_html(
        html, User(id="a", username="admin", password_hash="", role="admin")
    )
    for rendered in (regular, admin):
        assert 'id="hv7-lfe-gain-db"' in rendered
        assert 'min="-48"' in rendered
        assert 'max="0"' in rendered
        assert 'id="hv7-lfe-gain-value"' in rendered
        assert 'id="hv7-lfe-gain-mode"' not in rendered


def test_hv7_has_one_shared_process_action_not_a_second_button():
    html = _html()
    assert html.count('id="btn-process-hv2"') == 1
    assert 'id="btn-process-hv7"' not in html


def test_hv7_card_tooltip_and_guide_describe_the_complete_route_for_both_roles():
    html = _html()
    for role in ("user", "admin"):
        rendered = render_index_html(
            html, User(id=role, username=role, password_hash="", role=role)
        )
        card = rendered.split('id="mode-hv7"', 1)[1].split('id="mode-himg1"', 1)[0]
        guide = rendered.split('class="guide-modes-summary"', 1)[1].split('guide-test-results', 1)[0]
        route = rendered.split('class="hv7-route"', 1)[1].split('id="hv7-audio-dropzone"', 1)[0]
        if role == "admin":
            for part in (card, guide, route):
                assert "Proteção HV2" in part
                assert "Edições e variações" in part
                assert "Hide Audio 5.1" in part
                assert part.index("Proteção HV2") < part.index("Edições e variações") < part.index("Hide Audio 5.1")
            assert "Proteção HV2 -> Edições e variações -> Hide Audio 5.1" in card
        else:
            assert "Proteção HV2" not in card + guide + route
            assert "Hide Audio 5.1" not in card + guide + route
            assert "Proteção do vídeo" in route
            assert "Ajustes escolhidos" in route
            assert "Camada de áudio" in route
        lower = rendered.lower()
        assert "processa somente o áudio" not in lower
        assert "imagem é copiada sem ser decodificada" not in lower
        assert "audio-only" not in card.lower()
        assert "somente áudio em cpu" not in card.lower()
        assert "comparação a/b" not in card.lower()
