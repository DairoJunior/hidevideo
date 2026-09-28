from pathlib import Path
from unittest.mock import patch

import pytest

from backend.core.audio_media_io import build_ab_layout


@pytest.mark.parametrize(
    ("layout", "expected_streams", "expected_channels"),
    [
        ("dual_track", 2, None),
        ("stereo_split", 1, 2),
        ("discrete_4ch", 1, 4),
    ],
)
def test_ab_layout_reports_explicit_observable_streams(
    tmp_path, layout, expected_streams, expected_channels
):
    reference = tmp_path / "reference.wav"
    transformed = tmp_path / "transformed.wav"
    output = tmp_path / "layout.m4a"
    reference.write_bytes(b"reference")
    transformed.write_bytes(b"transformed")

    with patch("backend.core.audio_media_io._run_ffmpeg") as run:
        run.side_effect = lambda command: output.write_bytes(b"encoded")
        manifest = build_ab_layout(reference, transformed, output, layout)

    assert manifest["layout"] == layout
    assert len(manifest["streams"]) == expected_streams
    assert manifest["channels"] == expected_channels
    assert manifest["reference_sha256"] != manifest["transformed_sha256"]
    assert manifest["claim"] == "explicit_ab_comparison"
    assert "-y" in run.call_args.args[0]


def test_ab_layout_rejects_unknown_layout(tmp_path):
    source = tmp_path / "source.wav"
    source.write_bytes(b"wav")
    with pytest.raises(ValueError, match="unsupported_ab_layout"):
        build_ab_layout(source, source, tmp_path / "out.m4a", "unknown")
