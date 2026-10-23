from html.parser import HTMLParser
from pathlib import Path

from backend.auth.models import User
from backend.auth.page_filter import render_index_html


class Elements(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.by_id = {}
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if values.get("id"):
            assert values["id"] not in self.by_id, "duplicate interactive id"
            self.by_id[values["id"]] = (tag, values)


def test_secondary_mp3_picker_and_result_actions_are_available_to_both_roles():
    html = (Path(__file__).parents[1] / "frontend/index.html").read_text()
    for role in ("user", "admin"):
        elements = Elements(render_index_html(html, User("test", "test", "", role=role)))
        _, picker = elements.by_id["hv7-audio-input"]
        assert picker["type"] == "file"
        assert set(picker["accept"].split(",")) == {".mp3", "audio/mpeg"}
        assert "multiple" not in picker
        for element_id in ("hv7-audio-dropzone", "hv7-audio-replace", "hv7-audio-remove", "hv7-review-summary"):
            assert element_id in elements.by_id
        assert ("hv7-compact-result" in elements.by_id) == (role == "admin")
        assert ("user-compact-result" in elements.by_id) == (role == "user")
        assert "hv7-lfe-gain-db" in elements.by_id
        assert "hv7-lfe-gain-mode" not in elements.by_id
