from pathlib import Path
from unittest.mock import patch

from backend.core.job_manager import Job
from backend.pipeline.hv7_pipeline import run_hv7_pipeline


def test_hv7_pipeline_is_audio_only_and_cpu(tmp_path):
    job = Job(
        job_id="hv7-test",
        video_id="media-1",
        workspace_root=tmp_path,
        config={
            "hide_mode": "hide_video_7",
            "hv7_audio_profile": "balanced",
            "hv7_seed": 11,
        },
    )
    output = job.output_video_path

    def apply_profile(_source, target, profile, seed):
        Path(target).write_bytes(b"wav-b")
        return {
            "profile": profile.id,
            "modes": list(profile.modes),
            "intensity": profile.intensity,
            "cpu_only": True,
            "seed": seed,
        }

    with (
        patch("backend.pipeline.hv7_pipeline.extract_audio_pcm") as extract,
        patch("backend.pipeline.hv7_pipeline.apply_audio_profile") as apply,
        patch("backend.pipeline.hv7_pipeline.mux_transformed_audio") as mux,
        patch("backend.pipeline.hv7_pipeline.validate_audio_result") as validate,
    ):
        extract.side_effect = lambda _source, target: Path(target).write_bytes(b"wav-a")
        apply.side_effect = apply_profile
        mux.side_effect = lambda _source, _audio, target: Path(target).write_bytes(b"mp4")
        validate.return_value = {"duration": 1.0, "audio_streams": 1}

        result = run_hv7_pipeline(job, "input.mp4", lambda *_: None, False)

    assert result["hide_mode"] == "hide_video_7"
    assert result["media_kind"] == "video"
    assert result["hv7"]["execution"] == {"cpu_only": True, "device": "cpu"}
    assert result["hv7"]["visual_processing"] is False
    assert result["hv7"]["audio"]["seed"] == 11
    assert output.read_bytes() == b"mp4"
