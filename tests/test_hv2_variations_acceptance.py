import subprocess

from backend.auth.labels import sanitize_for_user
from backend.auth.models import User
from backend.core.ffmpeg_path import get_ffmpeg
from backend.core.job_manager import Job
from backend.pipeline import orchestrator
from backend.video_variations import pipeline as variation_pipeline


PROTECTED_SIGNAL_STATUSES = {
    "verified",
    "degraded",
    "not_detected",
    "not_available",
    "failed",
}


def _make_video(path, *, with_audio):
    command = [
        get_ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
        "testsrc2=size=96x64:rate=8",
    ]
    if with_audio:
        command += ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100"]
    command += ["-t", "0.75", "-c:v", "libx264", "-pix_fmt", "yuv420p"]
    command += ["-c:a", "aac"] if with_audio else ["-an"]
    command += ["-y", str(path)]
    subprocess.run(command, check=True, capture_output=True, text=True)


def _assert_decodes(path):
    decoded = subprocess.run(
        [get_ffmpeg(), "-v", "error", "-i", str(path), "-f", "null", "-"],
        capture_output=True,
        text=True,
    )
    assert decoded.returncode == 0, decoded.stderr


def test_manual_and_automatic_hv2_variations_complete_real_media_workflow(monkeypatch, tmp_path):
    with_audio = tmp_path / "campaign-a.mp4"
    silent = tmp_path / "campaign-b.mp4"
    _make_video(with_audio, with_audio=True)
    _make_video(silent, with_audio=False)

    events = []
    active_job = {"id": None}
    real_base = orchestrator._run_hv2_streaming_pipeline
    real_edit = variation_pipeline.render_edit_intermediate
    real_reprotect = variation_pipeline.reapply_hv2

    def track_base(**kwargs):
        events.append((kwargs["job"].job_id, "base"))
        return real_base(**kwargs)

    def track_edit(profile_id, source, destination, seed, timeout_seconds):
        events.append((active_job["id"], "edit", profile_id, destination.name))
        return real_edit(profile_id, source, destination, seed, timeout_seconds)

    def track_reprotect(source, destination, config, progress_callback=None):
        events.append((
            active_job["id"],
            "reprotect",
            source.name,
            config["lsb_mode"],
            config["lsb_intensity"],
            config["lsb_affect_bits"],
            config["hv2_robustness"],
        ))
        return real_reprotect(source, destination, config, progress_callback)

    monkeypatch.setattr(orchestrator, "_run_hv2_streaming_pipeline", track_base)
    monkeypatch.setattr(variation_pipeline, "render_edit_intermediate", track_edit)
    monkeypatch.setattr(variation_pipeline, "reapply_hv2", track_reprotect)

    cases = (
        (
            with_audio,
            "manual-job",
            {
                "hv2_variation_mode": "manual",
                "hv2_variation_template_ids": ["sutil_clean", "blur_entrada"],
                "hv2_variation_count": 0,
                "_hv2_variation_seed": 13,
                "lsb_mode": "cloak",
                "lsb_intensity": 0.61,
                "lsb_affect_bits": 1,
                "hv2_robustness": "classic",
            },
            2,
        ),
        (
            silent,
            "automatic-job",
            {
                "hv2_variation_mode": "automatic",
                "hv2_variation_template_ids": [],
                "hv2_variation_count": 5,
                "_hv2_variation_seed": 2**60 + 42,
                "lsb_mode": "embed",
                "lsb_intensity": 0.37,
                "lsb_affect_bits": 2,
                "hv2_robustness": "lsb_dct",
            },
            5,
        ),
    )

    for source, job_id, specific_config, requested_count in cases:
        config = {
            "hide_mode": "hide_video_2",
            "quality": "vps_cpu",
            "ocr_attack": False,
            "face_attack": False,
            "metadata_clean": False,
            "_source_filename": source.name,
            **specific_config,
        }
        job = Job(job_id=job_id, video_id=source.stem, owner_id="owner", config=config, workspace_root=tmp_path / "jobs")
        active_job["id"] = job_id
        result = orchestrator.run_pipeline(job, str(source), manage_job_lifecycle=False)

        _assert_decodes(job.output_video_path)
        assert [event for event in events if event[:2] == (job_id, "base")] == [(job_id, "base")]
        assert len(result["variations"]) == requested_count
        assert [item["artifact_id"] for item in result["variations"]] == [
            f"var{index:02d}" for index in range(1, requested_count + 1)
        ]
        assert len({item["template_id"] for item in result["variations"]}) == requested_count
        assert all(item["state"] == "completed" for item in result["variations"]), result["variations"]

        job_events = [event for event in events if event[0] == job_id and event[1] != "base"]
        assert [event[1] for event in job_events] == [step for _ in range(requested_count) for step in ("edit", "reprotect")]
        reprotections = [event for event in job_events if event[1] == "reprotect"]
        assert all(event[3:] == (
            config["lsb_mode"],
            config["lsb_intensity"],
            config["lsb_affect_bits"],
            config["hv2_robustness"],
        ) for event in reprotections)

        artifacts = {item["artifact_id"]: item for item in result["artifacts"]}
        for index, item in enumerate(result["variations"], start=1):
            assert item["state"] == "completed"
            assert item["filename"] == variation_pipeline._variation_filename(job, index)
            assert item["filename"] == f"approved_{source.stem}-hv2-var{index:02d}.mp4"
            assert item["validation"]["status"] in PROTECTED_SIGNAL_STATUSES
            _assert_decodes(artifacts[item["artifact_id"]]["path"])

        regular = sanitize_for_user(result, User(id="owner", username="owner", password_hash="x"))
        regular_repr = repr(regular)
        assert "output_video" not in regular_repr
        assert "command_summary" not in regular_repr
        assert str(job.job_dir) not in regular_repr
