import subprocess
from pathlib import Path

import pytest

from backend.core.ffmpeg_path import get_ffmpeg
from backend.core.job_manager import Job
from backend.pipeline.hv7_pipeline import run_hv7_pipeline


@pytest.mark.parametrize("audio_only", [False, True])
def test_hv7_processes_real_media_without_decoding_video_frames(tmp_path, audio_only):
    source = tmp_path / ("source.wav" if audio_only else "source.mp4")
    if audio_only:
        command = [
            get_ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
            "sine=frequency=440:duration=0.5", "-c:a", "pcm_s16le", "-y", str(source),
        ]
    else:
        command = [
            get_ffmpeg(), "-v", "error",
            "-f", "lavfi", "-i", "color=c=blue:s=64x64:d=0.5:r=10",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=0.5",
            "-c:v", "mpeg4", "-c:a", "aac", "-shortest", "-y", str(source),
        ]
    subprocess.run(command, check=True, capture_output=True)

    job = Job(
        job_id=f"hv7-{'audio' if audio_only else 'video'}",
        video_id="fixture",
        workspace_root=tmp_path,
        config={
            "hide_mode": "hide_video_7",
            "hv7_audio_profile": "gentle",
            "hv7_audio_intensity": 0.2,
            "hv7_seed": 7,
            "hv7_metadata_mode": "preserve",
        },
    )
    result = run_hv7_pipeline(job, str(source), lambda *_: None, False)

    assert result["validation"]["decodable"] is True
    assert result["validation"]["audio_streams"] == 1
    assert result["validation"]["duration"] > 0
    assert result["media_kind"] == ("audio" if audio_only else "video")
    assert Path(result["output_video"]).stat().st_size > 0


@pytest.mark.parametrize(
    ("layout", "streams", "channels"),
    [
        ("dual_track", 2, [1, 1]),
        ("stereo_split", 1, [2]),
        ("discrete_4ch", 1, [4]),
    ],
)
def test_hv7_real_ab_layout_matches_manifest(tmp_path, layout, streams, channels):
    source = tmp_path / "source.wav"
    subprocess.run(
        [
            get_ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
            "sine=frequency=330:duration=0.4", "-c:a", "pcm_s16le", "-y", str(source),
        ],
        check=True,
        capture_output=True,
    )
    job = Job(
        job_id=f"hv7-{layout}",
        video_id="fixture",
        workspace_root=tmp_path,
        config={
            "hide_mode": "hide_video_7",
            "hv7_audio_profile": "gentle",
            "hv7_audio_intensity": 0.2,
            "hv7_seed": 19,
            "hv7_ab_enabled": True,
            "hv7_ab_layout": layout,
        },
    )

    result = run_hv7_pipeline(job, str(source), lambda *_: None, False)

    assert result["validation"]["audio_streams"] == streams
    assert result["validation"]["channels"] == channels
    assert result["hv7"]["ab_manifest"]["layout"] == layout
    assert result["hv7"]["ab_manifest"]["claim"] == "explicit_ab_comparison"
