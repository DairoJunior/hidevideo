from pathlib import Path
from html.parser import HTMLParser


class CapabilityTable(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables = []
        self.current = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "table":
            self.current = {"headers": [], "body": "", "caption": ""}
            self.tables.append(self.current)
        if self.current is None:
            return
        if tag in ("th", "caption"):
            self.cell = tag
            if tag == "th":
                self.current["headers"].append(["", attrs.get("scope")])
        if tag == "tbody":
            self.current["body"] = attrs.get("id", "")

    def handle_data(self, data):
        if self.cell == "th":
            self.current["headers"][-1][0] += data
        elif self.cell == "caption":
            self.current["caption"] += data

    def handle_endtag(self, tag):
        if tag in ("th", "caption"):
            self.cell = None
        if tag == "table":
            self.current = None


def test_admin_page_loads_model_control_without_secrets():
    html = Path("frontend/admin.html").read_text(encoding="utf-8")
    assert "Modelos e workers" in html
    assert "admin-models.js" in html
    assert "R2_SECRET_ACCESS_KEY" not in html


def test_admin_capability_table_has_accessible_headers_under_worker_summary():
    html = Path("frontend/admin.html").read_text(encoding="utf-8")
    parser = CapabilityTable()
    parser.feed(html)
    diagnostics = [table for table in parser.tables if table["body"] == "model-capabilities"]
    assert len(diagnostics) == 1
    assert diagnostics[0]["headers"] == [
        ["Capacidade", "col"], ["Papel", "col"], ["Modelo", "col"], ["Estado", "col"],
    ]
    assert diagnostics[0]["caption"].strip()
    worker_index = next(i for i, table in enumerate(parser.tables) if table["body"] == "model-workers")
    assert parser.tables[worker_index + 1] == diagnostics[0]


def test_common_user_page_does_not_expose_admin_capability_diagnostics():
    from backend.auth.models import User
    from backend.auth.page_filter import render_index_html

    html = Path("frontend/index.html").read_text(encoding="utf-8")
    regular = render_index_html(html, User(id="u", username="user", password_hash="", role="user"))
    assert "model-capabilities" not in regular
    assert "admin-models.js" not in regular
    assert "/api/admin/models" not in regular
