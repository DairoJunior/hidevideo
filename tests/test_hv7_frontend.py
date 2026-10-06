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
    assert 'Mídia original' in html
    assert 'Proteção visual' in html
    assert 'Áudio 5.1' in html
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


def test_gain_selector_is_server_filtered_for_regular_users():
    html = _html()
    regular = render_index_html(
        html, User(id="u", username="user", password_hash="", role="user")
    )
    admin = render_index_html(
        html, User(id="a", username="admin", password_hash="", role="admin")
    )
    assert 'id="hv7-lfe-gain-mode"' not in regular
    assert 'id="hv7-lfe-gain-mode"' in admin
    assert 'value="original"' in admin


def test_hv7_has_one_shared_process_action_not_a_second_button():
    html = _html()
    assert html.count('id="btn-process-hv2"') == 1
    assert 'id="btn-process-hv7"' not in html
