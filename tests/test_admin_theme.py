import hashlib
import re
from html.parser import HTMLParser
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class AdminHeadParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stylesheets = []
        self.inline_style_blocks = 0

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "link" and values.get("rel") == "stylesheet":
            self.stylesheets.append(values.get("href", ""))
        if tag == "style":
            self.inline_style_blocks += 1


def test_admin_uses_the_versioned_laboratory_theme_without_legacy_inline_css():
    html = (ROOT / "frontend/admin.html").read_text(encoding="utf-8")
    css_path = ROOT / "frontend/css/admin.css"
    assert css_path.is_file(), "o tema administrativo deve existir como asset próprio"

    parser = AdminHeadParser()
    parser.feed(html)
    expected_hash = hashlib.sha256(css_path.read_bytes()).hexdigest()[:12]

    assert f"/css/admin.css?v={expected_hash}" in parser.stylesheets
    assert parser.inline_style_blocks == 0


def test_admin_theme_matches_the_main_laboratory_visual_language():
    css = (ROOT / "frontend/css/admin.css").read_text(encoding="utf-8").lower()
    for token in ("#f4f7fc", "#111b38", "#3157e8", "#10afc3", "#df3d79"):
        assert token in css

    assert "repeating-linear-gradient" in css
    assert ":focus-visible" in css
    assert "@media (max-width:" in css
    assert "@media (prefers-reduced-motion: reduce)" in css
    assert not re.search(r"--bg:\s*#0f1117", css)
