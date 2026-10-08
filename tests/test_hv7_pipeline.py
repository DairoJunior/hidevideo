import hashlib
from pathlib import Path
import zipfile

import pytest

from backend.core.job_manager import Job
from backend.pipeline import hv7_pipeline, orchestrator
from backend.video_variations import pipeline as variations


def _fixture(monkeypatch, tmp_path, *, count=3, edit_failure=None, audio_failure=None, video_encoder="libx264"):
    mp3 = tmp_path / "owned.mp3"
    mp3.write_bytes(b"owned audio")
    job = Job(job_id="hv7", video_id="source", workspace_root=tmp_path, config={
        "hide_mode": "hide_video_7", "quality": "vps_cpu",
        "hv2_variation_mode": "automatic" if count else "none",
        "hv2_variation_count": count, "_hv2_variation_seed": 42,
        "_source_filename": "campaign.mp4", "_hv7_audio_path": str(mp3),
        "hv7_lfe_gain_mode": "original", "lsb_intensity": 0.61,
        "hv2_robustness": "lsb_dct", "metadata_clean": False,
    })
    events = []

    def protect(**kwargs):
        assert kwargs["config"]["hide_mode"] == "hide_video_2"
        assert kwargs["config"]["hv2_variation_mode"] == "none"
        assert kwargs["config"]["lsb_intensity"] == 0.61
        assert kwargs["config"]["hv2_robustness"] == "lsb_dct"
        events.append("protect")
        job.output_video_path.write_bytes(b"protected")
        return {"hide_mode": "hide_video_2", "output_video": str(job.output_video_path),
                "video_encoder": video_encoder, "gpu_acceleration_requested": video_encoder == "h264_nvenc",
                "gpu_acceleration_used": video_encoder == "h264_nvenc", "video_encoder_fallback": False,
                "validation": {"valid": True}, "hv2_robustness": {"profile": "lsb_dct"}}

    def edit(_profile, source, destination, _seed, timeout_seconds):
        assert source.read_bytes() == b"protected"
        artifact_id = destination.name.split("-")[0]
        events.append(("edit", artifact_id))
        if artifact_id == edit_failure:
            raise variations.VariationRenderError("variation_render_failed", "encoder")
        destination.write_bytes(b"edited")

    def reprotect(source, destination, config, progress_callback=None):
        assert source.read_bytes() == b"edited"
        assert config["lsb_intensity"] == 0.61
        events.append(("reprotect", destination.stem))
        destination.write_bytes(b"reprotected")
        return {"sample_indices": [], "intended_samples": []}

    def hide_audio(source, audio, destination, *, gain_mode):
        assert audio == mp3
        assert gain_mode == "original"
        assert source == destination
        events.append(("hide_audio", source.stem))
        if source.stem == audio_failure:
            raise ValueError("output_audio_layout_invalid")
        destination.write_bytes(source.read_bytes() + b"+5.1")
        return {"gain_mode": gain_mode, "channels": 6, "codec": "aac", "decodable": True}

    monkeypatch.setattr(orchestrator, "_run_hv2_streaming_pipeline", protect)
    monkeypatch.setattr(variations, "render_edit_intermediate", edit)
    monkeypatch.setattr(variations, "reapply_hv2", reprotect)
    monkeypatch.setattr(variations, "validate_variation", lambda *_: {"status": "verified"})
    monkeypatch.setattr(hv7_pipeline, "apply_hide_audio_51", hide_audio, raising=False)
    monkeypatch.setattr(hv7_pipeline, "probe_media", lambda _: {"streams": []})
    return job, events


def test_hv7_protects_and_edits_before_finalizing_all_audio(monkeypatch, tmp_path):
    job, events = _fixture(monkeypatch, tmp_path)
    progress = []
    result = orchestrator.run_pipeline(job, "source.mp4", lambda pct, _: progress.append(pct), False)
    assert events == ["protect", ("edit", "var01"), ("reprotect", "var01"),
                      ("edit", "var02"), ("reprotect", "var02"),
                      ("edit", "var03"), ("reprotect", "var03"),
                      ("hide_audio", "output"), ("hide_audio", "var01"),
                      ("hide_audio", "var02"), ("hide_audio", "var03")]
    assert progress == sorted(progress)
    assert result["hide_mode"] == job.config["hide_mode"] == "hide_video_7"
    assert result["media_kind"] == "video"
    assert result["hv7"]["visual_processing"] is True
    assert result["hv7"]["audio"]["channels"] == 6
    assert result["hv2_robustness"] == {"profile": "lsb_dct"}
    assert job.output_video_path.read_bytes() == b"protected+5.1"
    assert "_path" not in repr(result["variations"])
    records = {item["artifact_id"]: item for item in result["artifacts"]}
    assert records["var01"]["filename"] == "approved_campaign-hv7-var01.mp4"
    assert records["var01"]["checksum"] == hashlib.sha256(b"reprotected+5.1").hexdigest()
    assert records["bundle"]["filename"] == "approved_campaign-hv7-variations.zip"
    with zipfile.ZipFile(records["bundle"]["path"]) as archive:
        assert archive.namelist() == ["approved_campaign-hv7.mp4", "approved_campaign-hv7-var01.mp4",
                                     "approved_campaign-hv7-var02.mp4", "approved_campaign-hv7-var03.mp4"]
        assert archive.read("approved_campaign-hv7-var01.mp4") == b"reprotected+5.1"


def test_hv7_audio_failure_excludes_only_failed_variation(monkeypatch, tmp_path):
    job, events = _fixture(monkeypatch, tmp_path, edit_failure="var01", audio_failure="var02")
    result = hv7_pipeline.run_hv7_pipeline(job, "source.mp4", lambda *_: None, False)
    assert ("hide_audio", "var01") not in events
    assert [item["state"] for item in result["variations"]] == ["failed", "failed", "completed"]
    assert result["variations"][1]["error"] == "hide_audio_processing_failed"
    assert result["variation_summary"] == {"state": "partial_success", "requested": 3,
                                            "completed": 1, "failed": 2, "bundle_state": "completed"}
    assert not (job.job_dir / "variations" / "var02.mp4").exists()
    assert (job.job_dir / "variations" / "var03.mp4").read_bytes() == b"reprotected+5.1"
    assert {item["artifact_id"] for item in result["artifacts"]} == {"var03", "bundle"}
    with zipfile.ZipFile(job.job_dir / "variations.zip") as archive:
        assert archive.namelist() == ["approved_campaign-hv7.mp4", "approved_campaign-hv7-var03.mp4"]


def test_hv7_base_validation_failure_never_completes_or_deletes_successful_variations(monkeypatch, tmp_path):
    job, events = _fixture(monkeypatch, tmp_path, count=1, audio_failure="output")
    monkeypatch.setattr(hv7_pipeline.job_manager, "mark_completed", lambda *_: pytest.fail("invalid base published"))
    monkeypatch.setattr(hv7_pipeline.job_manager, "register_artifacts", lambda *_: pytest.fail("invalid artifacts published"))
    with pytest.raises(ValueError, match="output_audio_layout_invalid"):
        hv7_pipeline.run_hv7_pipeline(job, "source.mp4", lambda *_: None)
    assert events[-1] == ("hide_audio", "output")
    assert job.output_video_path.read_bytes() == b"protected"
    assert (job.job_dir / "variations" / "var01.mp4").read_bytes() == b"reprotected"
    assert not (job.job_dir / "variations.zip").exists()


def test_hv7_missing_mp3_fails_before_visual_processing(monkeypatch, tmp_path):
    job, events = _fixture(monkeypatch, tmp_path)
    job.config.pop("_hv7_audio_path")
    with pytest.raises(ValueError, match="hv7_audio_file_missing"):
        hv7_pipeline.run_hv7_pipeline(job, "source.mp4", lambda *_: None, False)
    assert events == []


def test_hv7_without_variations_completes_after_validated_base(monkeypatch, tmp_path):
    job, events = _fixture(monkeypatch, tmp_path, count=0)
    monkeypatch.setattr(hv7_pipeline.job_manager, "register_artifacts", lambda _id, records: events.append(("register", records)))
    monkeypatch.setattr(hv7_pipeline.job_manager, "mark_completed", lambda _id, result: events.append(("complete", result["hv7"]["audio"]["decodable"])))
    result = hv7_pipeline.run_hv7_pipeline(job, "source.mp4", lambda *_: None)
    assert events == ["protect", ("hide_audio", "output"), ("register", []), ("complete", True)]
    assert "variations" not in result
    assert not (job.job_dir / "variations.zip").exists()


def test_hv7_all_variations_fail_but_base_remains_downloadable(monkeypatch, tmp_path):
    job, _ = _fixture(monkeypatch, tmp_path, count=1, audio_failure="var01")
    result = hv7_pipeline.run_hv7_pipeline(job, "source.mp4", lambda *_: None, False)
    assert result["variation_summary"] == {"state": "failed", "requested": 1, "completed": 0, "failed": 1}
    assert result["artifacts"] == []
    assert job.output_video_path.read_bytes() == b"protected+5.1"
    assert not (job.job_dir / "variations.zip").exists()


def test_hv7_bundle_failure_keeps_finalized_individual_downloads(monkeypatch, tmp_path):
    job, _ = _fixture(monkeypatch, tmp_path, count=1)

    def fail_bundle(*_args):
        raise OSError("disk full")

    monkeypatch.setattr(variations, "_build_bundle", fail_bundle)
    result = hv7_pipeline.run_hv7_pipeline(job, "source.mp4", lambda *_: None, False)
    assert result["variation_summary"]["bundle_state"] == "failed"
    assert result["variation_summary"]["completed"] == 1
    assert [item["artifact_id"] for item in result["artifacts"]] == ["var01"]
    assert Path(result["artifacts"][0]["path"]).read_bytes() == b"reprotected+5.1"
    assert job.output_video_path.read_bytes() == b"protected+5.1"


@pytest.mark.parametrize("video_encoder", ["libx264", "h264_nvenc"])
def test_hv7_preserves_base_encoder_and_reports_copy_mux_with_aac_51(monkeypatch, tmp_path, video_encoder):
    from backend.audio.hide_audio_51 import build_hide_audio_command

    job, _ = _fixture(monkeypatch, tmp_path, count=1, video_encoder=video_encoder)
    result = hv7_pipeline.run_hv7_pipeline(job, "source.mp4", lambda *_: None, False)
    assert result["video_encoder"] == video_encoder
    assert result["gpu_acceleration_used"] is (video_encoder == "h264_nvenc")
    assert result["hv7"]["video_stream_copy"] is True
    assert result["hv7"]["execution"]["cpu_only"] is (video_encoder == "libx264")
    assert result["hv7"]["execution"]["device"] == ("gpu" if video_encoder == "h264_nvenc" else "cpu")
    assert result["hv7"]["audio"]["codec"] == "aac"
    assert result["hv7"]["audio"]["channels"] == 6
    # The final command must copy the already-selected base picture, not encode it again.
    command = build_hide_audio_command(Path("base.mp4"), Path("audio.mp3"), Path("final.mp4"), duration=1, has_source_audio=True)
    assert command[command.index("-c:v") + 1] == "copy"
    assert command[command.index("-c:a") + 1] == "aac"
    assert command[command.index("-ac") + 1] == "6"
    assert "video_encoder" not in result["variations"][0]  # uninstrumented renderers do not claim NVENC


@pytest.mark.parametrize(("base_encoder", "variation_encoder"), [
    ("h264_nvenc", "libx264"), ("libx264", "h264_nvenc"),
])
def test_hv7_variation_encoder_evidence_stays_separate_from_base(monkeypatch, tmp_path, base_encoder, variation_encoder):
    job, _ = _fixture(monkeypatch, tmp_path, count=1, video_encoder=base_encoder)
    edit = variations.render_edit_intermediate
    reprotect = variations.reapply_hv2

    def instrumented_edit(*args, **kwargs):
        edit(*args, **kwargs)
        return {"video_encoder": base_encoder}

    def instrumented_reprotect(*args, **kwargs):
        return {
            **reprotect(*args, **kwargs),
            "video_encoder": variation_encoder,
            "gpu_acceleration_requested": True,
            "gpu_acceleration_used": variation_encoder == "h264_nvenc",
            "video_encoder_fallback": variation_encoder == "libx264",
        }

    monkeypatch.setattr(variations, "render_edit_intermediate", instrumented_edit)
    monkeypatch.setattr(variations, "reapply_hv2", instrumented_reprotect)

    result = hv7_pipeline.run_hv7_pipeline(job, "source.mp4", lambda *_: None, False)

    assert result["video_encoder"] == result["hv7"]["execution"]["video_encoder"] == base_encoder
    assert result["hv7"]["execution"]["device"] == ("gpu" if base_encoder == "h264_nvenc" else "cpu")
    item = result["variations"][0]
    assert item["state"] == "completed"
    assert item["video_encoder"] == variation_encoder
    assert item["gpu_acceleration_used"] is (variation_encoder == "h264_nvenc")
    assert item["admin_diagnostics"]["render"]["video_encoder"] == base_encoder
    assert item["admin_diagnostics"]["reprotection"]["video_encoder"] == variation_encoder
    assert item["hide_audio"]["channels"] == 6
