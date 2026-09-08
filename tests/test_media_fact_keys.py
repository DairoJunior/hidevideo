"""The names a probe gives a video, and the names the SPA looks for.

`get_video_info` in `engine/core/video_io.py` decides what a video's facts are
called. Those names travel unchanged all the way to the browser: through
`validate_video_facts`, which returns its argument; through
`media_inspection.inspect_object`, which puts them in `media_facts`; through the
worker callback into `uploads.media_facts`; and out of both
`GET /api/multipart/{id}` and `GET /api/uploads/{id}` as `media_info`.

Nothing type-checks that trip. `MediaInfo` is `Record<string, unknown>` on the
client, deliberately, because the probe owns the shape — which means the one
payload the SPA reads by literal key is also the one payload the compiler cannot
help with.

It was wrong. The upload screen asked for `duration`; the probe has only ever
emitted `duration_sec`, so the "Duração" row rendered for no file that has ever
existed, and `looksLikeImage` — which decides `<img>` against `<video>` — called
every video an image. Neither failed: a missing row looks like a design
decision.

The browser suite could not have caught it, and this is the part worth keeping
in mind beyond this one bug. `webapp/e2e/support/api.ts` is a mock whose
fixtures were written from the client's expectations rather than from a
response, so it emitted `duration` too. The suite agreed with the defect and
went green. A fixture is only evidence about the server if something holds it to
the server.

So this test holds both — the screen and the fixture — against the producer.
"""

from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PROBE = REPO_ROOT / "engine" / "core" / "video_io.py"
UPLOAD_SCREEN = REPO_ROOT / "webapp" / "src" / "app" / "upload" / "page.tsx"
PROGRESS = REPO_ROOT / "webapp" / "src" / "lib" / "progress.ts"
FIXTURES = REPO_ROOT / "webapp" / "e2e" / "support" / "api.ts"


def probe_fact_names() -> set:
    """The keys `get_video_info` builds its dict from.

    Parsed rather than imported: this module needs OpenCV, which is not
    installed wherever this suite happens to run, and the point is the literal
    names anyway.
    """
    tree = ast.parse(PROBE.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef) or node.name != "get_video_info":
            continue
        for statement in ast.walk(node):
            if isinstance(statement, ast.Dict) and statement.keys:
                names = {
                    key.value
                    for key in statement.keys
                    if isinstance(key, ast.Constant) and isinstance(key.value, str)
                }
                if names:
                    return names
    raise AssertionError(
        "get_video_info in engine/core/video_io.py no longer builds a dict "
        "literal; re-point this comparison rather than deleting it"
    )


def screen_fact_names() -> set:
    """Every media-info key the upload screen reads by name."""
    source = UPLOAD_SCREEN.read_text(encoding="utf-8")
    # `readNumber(result.mediaInfo, "width")` is the only way this screen
    # reaches into the probe's facts, and keeping it that way is what makes the
    # keys findable at all.
    return set(re.findall(r'readNumber\([\w.]*[Mm]ediaInfo,\s*"([a-z_]+)"\)', source))


def fixture_fact_names() -> set:
    """Every key the browser suite's mock puts in a `media_info`."""
    source = FIXTURES.read_text(encoding="utf-8")
    names: set = set()
    for body in re.findall(r"media_info:\s*\{([^}]*)\}", source):
        names.update(re.findall(r"([a-z_]+)\s*:", body))
    return names


class MediaFactKeyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.probe = probe_fact_names()

    def test_the_probe_still_reports_the_facts_this_test_is_about(self):
        # A guard on the guard: if the probe stopped emitting these, every
        # assertion below would pass vacuously against an empty set.
        self.assertLessEqual({"width", "height", "duration_sec"}, self.probe)

    def test_every_key_the_upload_screen_reads_is_one_a_probe_emits(self):
        names = screen_fact_names()
        self.assertTrue(names, "the upload screen no longer reads media facts by name")
        for name in sorted(names):
            with self.subTest(key=name):
                self.assertIn(
                    name,
                    self.probe,
                    f"the upload screen reads media_info[{name!r}], which "
                    f"get_video_info never emits — the row it feeds cannot render",
                )

    def test_every_key_the_mock_serves_is_one_a_probe_emits(self):
        names = fixture_fact_names()
        self.assertTrue(names, "the browser suite's mock no longer serves media facts")
        for name in sorted(names):
            with self.subTest(key=name):
                self.assertIn(
                    name,
                    self.probe,
                    f"the mock serves media_info[{name!r}], which no probe does — "
                    f"a screen written against it would pass here and fail live",
                )

    def test_the_image_test_asks_for_a_fact_a_video_actually_has(self):
        # `looksLikeImage` distinguishes a still from a video by the absence of
        # the duration fact. Asking for a name the probe does not emit makes it
        # answer "image" for everything, which is worse than not having it.
        source = PROGRESS.read_text(encoding="utf-8")
        body = source[source.index("export function looksLikeImage") :]
        asked = re.findall(r'"([a-z_]+)"\s+in\s+info', body)
        self.assertEqual(len(asked), 1, "looksLikeImage no longer tests one fact name")
        self.assertIn(asked[0], self.probe)


if __name__ == "__main__":
    unittest.main()
