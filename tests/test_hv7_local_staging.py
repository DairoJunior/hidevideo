from pathlib import Path
from unittest.mock import patch

import pytest

from backend.core.job_manager import Job


@pytest.mark.parametrize("pipeline_fails", [False, True])
def test_local_hv7_stages_owned_mp3_privately_and_cleans_it(tmp_path, pipeline_fails):
    from backend.api import routes_process

    original = tmp_path / "uploaded.mp3"
    original.write_bytes(b"secondary")
    job = Job(
        job_id="local-hv7", video_id="video", owner_id="owner",
        workspace_root=tmp_path,
        config={"hide_mode": "hide_video_7", "hv7_audio_upload_id": "audio",
                "_hv7_audio_path": "/stale/previous-attempt.mp3"},
    )
    record = {
        "owner_id": "owner", "state": "available", "kind": "audio",
        "filename": "uploaded.mp3", "path": str(original),
        "video_info": {"codec": "mp3", "duration_sec": 1, "channels": 2,
                       "sample_rate": 48000, "audio_streams": 1},
    }
    observed = []

    def pipeline(received, source, **kwargs):
        audio = Path(received.config["_hv7_audio_path"])
        assert audio.name == "hide-audio.mp3"
        assert audio != original
        assert audio.is_relative_to(job.job_dir)
        assert audio.read_bytes() == b"secondary"
        observed.append(audio)
        if pipeline_fails:
            raise RuntimeError("pipeline failed")

    routes_process._pipeline_shutdown_event.clear()
    with patch.object(routes_process.job_manager, "get_job", return_value=job), \
         patch.object(routes_process.job_manager, "mark_processing"), \
         patch.object(routes_process.job_manager, "mark_failed") as failed, \
         patch.object(routes_process.file_store, "get_file", return_value=record), \
         patch("backend.pipeline.orchestrator.run_pipeline", side_effect=pipeline):
        routes_process._run_pipeline_sync(job.job_id, "primary.mp4", job.config)
    assert len(observed) == 1
    assert not observed[0].exists()
    assert not observed[0].parent.exists()
    assert original.read_bytes() == b"secondary"
    assert "_hv7_audio_path" not in job.config
    assert bool(failed.call_count) == pipeline_fails


@pytest.mark.parametrize("changes", [{"owner_id": "other"}, {"state": "deleted"}, {"path": "missing.mp3"}])
def test_local_hv7_rejects_invalid_secondary_before_pipeline(tmp_path, changes):
    from backend.api import routes_process

    source = tmp_path / "uploaded.mp3"
    source.write_bytes(b"secondary")
    job = Job(
        job_id="local-hv7", video_id="video", owner_id="owner", workspace_root=tmp_path,
        config={"hide_mode": "hide_video_7", "hv7_audio_upload_id": "audio",
                "_hv7_audio_path": "/stale/previous-attempt.mp3"},
    )
    record = {
        "owner_id": "owner", "state": "available", "kind": "audio",
        "filename": "uploaded.mp3", "path": str(source),
        "video_info": {"codec": "mp3", "duration_sec": 1, "channels": 2,
                       "sample_rate": 48000, "audio_streams": 1}, **changes,
    }
    routes_process._pipeline_shutdown_event.clear()
    with patch.object(routes_process.job_manager, "get_job", return_value=job), \
         patch.object(routes_process.job_manager, "mark_processing"), \
         patch.object(routes_process.job_manager, "mark_failed") as failed, \
         patch.object(routes_process.file_store, "get_file", return_value=record), \
         patch("backend.pipeline.orchestrator.run_pipeline", side_effect=AssertionError("pipeline must not run")) as pipeline:
        routes_process._run_pipeline_sync(job.job_id, "primary.mp4", job.config)
    assert not pipeline.called
    assert failed.call_count == 1
    assert "_hv7_audio_path" not in job.config
    assert source.exists()
