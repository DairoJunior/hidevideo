from pathlib import Path


def test_admin_page_loads_model_control_without_secrets():
    html = Path("frontend/admin.html").read_text(encoding="utf-8")
    assert "Modelos e workers" in html
    assert "admin-models.js" in html
    assert "R2_SECRET_ACCESS_KEY" not in html
