from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_admin_link_is_server_filtered_from_regular_page():
    html = (ROOT / "frontend/index.html").read_text(encoding="utf-8")
    assert "<!--ADMIN-ONLY:START-->" in html
    assert "<!--ADMIN-ONLY:END-->" in html
    from backend.auth.models import User
    from backend.auth.page_filter import render_index_html

    regular = render_index_html(
        html, User(id="u", username="user", password_hash="", role="user")
    )
    admin = render_index_html(
        html, User(id="a", username="admin", password_hash="", role="admin")
    )
    assert 'id="admin-link"' not in regular
    assert 'href="/admin"' not in regular
    assert 'id="admin-link"' in admin


def test_execution_routing_is_server_filtered_from_regular_page():
    """A regular user must not receive the infrastructure selector at all."""
    html = (ROOT / "frontend/index.html").read_text(encoding="utf-8")
    from backend.auth.models import User
    from backend.auth.page_filter import render_index_html

    regular = render_index_html(
        html, User(id="u", username="user", password_hash="", role="user")
    )
    admin = render_index_html(
        html, User(id="a", username="admin", password_hash="", role="admin")
    )

    assert 'id="execution-routing"' not in regular
    assert 'data-execution-route="cloud"' not in regular
    assert 'id="execution-routing"' in admin
    assert 'data-execution-route="cloud"' in admin


def test_advanced_audio_modes_are_admin_only_in_shared_audio_panel():
    """Regular users keep presets while admins can select each technical mode."""
    html = (ROOT / "frontend/index.html").read_text(encoding="utf-8")
    from backend.auth.models import User
    from backend.auth.page_filter import render_index_html

    regular = render_index_html(
        html, User(id="u", username="user", password_hash="", role="user")
    )
    admin = render_index_html(
        html, User(id="a", username="admin", password_hash="", role="admin")
    )

    for mode in ("phase", "quantize", "dither"):
        shared_marker = f'data-field="audio_mode" data-value="{mode}"'
        assert shared_marker not in regular
        assert shared_marker in admin
        for field in ("hv5_audio_mode", "hv6_audio_mode"):
            technical_marker = f'data-field="{field}" data-value="{mode}"'
            assert technical_marker not in regular
    assert 'id="config-hv2"' in admin


def test_independent_face_validation_control_is_admin_only():
    html = (ROOT / "frontend/index.html").read_text(encoding="utf-8")
    from backend.auth.models import User
    from backend.auth.page_filter import render_index_html

    regular = render_index_html(
        html, User(id="u", username="user", password_hash="", role="user")
    )
    admin = render_index_html(
        html, User(id="a", username="admin", password_hash="", role="admin")
    )

    assert 'id="hv2-face-validation-toggle"' not in regular
    assert 'id="hv2-face-validation-toggle"' in admin


def test_batch_cards_have_no_implicit_minimum_width():
    css = (ROOT / "frontend/css/styles.css").read_text(encoding="utf-8")
    assert "minmax(min(100%, 260px), 1fr)" in css
    assert ".batch-card {" in css
    assert "min-width: 0;" in css
    assert ".batch-card-stage" in css
    assert "overflow-wrap: anywhere;" in css


def test_regular_image_controls_are_simple_and_admin_keeps_technical_controls():
    html = (ROOT / "frontend/index.html").read_text(encoding="utf-8")
    from backend.auth.models import User
    from backend.auth.page_filter import render_index_html

    regular = render_index_html(
        html, User(id="u", username="user", password_hash="", role="user")
    )
    admin = render_index_html(
        html, User(id="a", username="admin", password_hash="", role="admin")
    )

    for technical_id in (
        "himg1-clip-target", "himg2-face-toggle", "himg2-ocr-toggle",
        "himg2-nsfw-toggle", "himg2-hash-toggle",
    ):
        assert f'id="{technical_id}"' not in regular
        assert f'id="{technical_id}"' in admin
    assert regular.count('data-image-profile="fast"') == 2
    assert regular.count('data-image-profile="strong"') == 2
    assert "Rápido" in regular
    assert "Forte" in regular
    for forbidden in ("PGD", "FGSM", "CLIP", "YOLO", "NSFW", "OCR"):
        image_controls = regular.split('id="config-himg1"', 1)[1].split(
            'id="config-media-tools"', 1
        )[0]
        assert forbidden not in image_controls


def test_regular_result_is_compact_and_admin_keeps_diagnostics():
    html = (ROOT / "frontend/index.html").read_text(encoding="utf-8")
    from backend.auth.models import User
    from backend.auth.page_filter import render_index_html

    regular = render_index_html(
        html, User(id="u", username="user", password_hash="", role="user")
    )
    admin = render_index_html(
        html, User(id="a", username="admin", password_hash="", role="admin")
    )

    assert 'id="user-compact-result"' in regular
    assert 'class="comparison-container"' not in regular
    assert 'id="results-mode-badge"' not in regular
    assert 'id="user-compact-result"' not in admin
    assert 'class="comparison-container"' in admin
    assert 'id="results-mode-badge"' in admin
