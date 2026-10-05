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


def test_batch_cards_have_no_implicit_minimum_width():
    css = (ROOT / "frontend/css/styles.css").read_text(encoding="utf-8")
    assert "minmax(min(100%, 260px), 1fr)" in css
    assert ".batch-card {" in css
    assert "min-width: 0;" in css
    assert ".batch-card-stage" in css
    assert "overflow-wrap: anywhere;" in css
