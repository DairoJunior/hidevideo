from pathlib import Path
from types import SimpleNamespace

from backend.pipeline import orchestrator
from backend.video_variations import pipeline as variation_pipeline


def test_hv2_protects_base_once_before_variations(monkeypatch, tmp_path):
    events = []
    job = SimpleNamespace(job_id="job", job_dir=tmp_path,
        output_video_path=tmp_path / "output.mp4",
        config={"hide_mode": "hide_video_2", "quality": "vps_cpu",
                "hv2_variation_mode": "automatic", "hv2_variation_count": 2})

    def protect(**_kwargs):
        events.append("protect")
        job.output_video_path.write_bytes(b"protected")
        return {"hide_mode": "hide_video_2", "output_video": str(job.output_video_path)}

    def vary(_job, base_results, _progress):
        events.extend([
            ("edit", Path(base_results["output_video"]).name),
            ("reprotect", "cloak"),
        ])
        return {**base_results, "variations": []}

    monkeypatch.setattr(orchestrator, "_run_hv2_streaming_pipeline", protect)
    monkeypatch.setattr(orchestrator, "run_hv2_variations", vary)
    orchestrator.run_pipeline(job, str(tmp_path / "source.mp4"), manage_job_lifecycle=False)
    assert events == ["protect", ("edit", "output.mp4"), ("reprotect", "cloak")]


def test_failed_middle_variation_keeps_indices_and_later_success(monkeypatch, tmp_path):
    job = SimpleNamespace(job_id="job", job_dir=tmp_path,
        output_video_path=tmp_path / "output.mp4",
        config={"hv2_variation_mode": "manual",
                "hv2_variation_template_ids": ["gelo", "neon_pop", "limpo_pro"]})
    job.output_video_path.write_bytes(b"protected")
    manifest = [
        {"index": i, "artifact_id": f"var{i:02d}", "template_id": profile,
         "label": profile, "seed": i, "state": "pending"}
        for i, profile in enumerate(("gelo", "neon_pop", "limpo_pro"), 1)
    ]
    monkeypatch.setattr(variation_pipeline, "resolve_manifest", lambda **_values: manifest)

    def render(profile_id, source, destination, seed, timeout_seconds):
        assert source == job.output_video_path
        if profile_id == "neon_pop":
            raise variation_pipeline.VariationRenderError("variation_render_failed", "encoder")
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(profile_id.encode())
        return {"output_path": str(destination), "byte_size": destination.stat().st_size}

    monkeypatch.setattr(variation_pipeline, "render_edit_intermediate", render)

    def reprotect(source, destination, config, progress_callback=None):
        destination.write_bytes(source.read_bytes())
        return {"output_path": str(destination), "intended_samples": [], "sample_indices": []}

    monkeypatch.setattr(variation_pipeline, "reapply_hv2", reprotect)
    monkeypatch.setattr(variation_pipeline, "validate_variation", lambda *_args, **_kwargs: {"status": "not_available"})
    result = variation_pipeline.run_hv2_variations(job, {"hide_mode": "hide_video_2"}, lambda *_args: None)
    assert [item["artifact_id"] for item in result["variations"]] == ["var01", "var02", "var03"]
    assert [item["state"] for item in result["variations"]] == ["completed", "failed", "completed"]
    assert result["variation_summary"]["state"] == "partial_success"
    assert job.output_video_path.read_bytes() == b"protected"
    assert (tmp_path / "variations.zip").is_file()


def test_deferred_variation_progress_stops_before_hide_audio(monkeypatch, tmp_path):
    job = SimpleNamespace(
        job_id="job", job_dir=tmp_path, output_video_path=tmp_path / "output.mp4",
        config={
            "hv2_variation_mode": "manual",
            "hv2_variation_template_ids": ["blur_entrada"],
        },
    )
    job.output_video_path.write_bytes(b"protected")
    manifest = [{
        "index": 1, "artifact_id": "var01", "template_id": "blur_entrada",
        "label": "Blur", "seed": 1, "state": "pending",
    }]
    monkeypatch.setattr(variation_pipeline, "resolve_manifest", lambda **_values: manifest)
    monkeypatch.setattr(
        variation_pipeline,
        "render_edit_intermediate",
        lambda _profile, _source, destination, _seed, _timeout: destination.write_bytes(b"edit"),
    )
    monkeypatch.setattr(
        variation_pipeline,
        "reapply_hv2",
        lambda source, destination, _config, progress_callback=None:
            destination.write_bytes(source.read_bytes()) or {"intended_samples": [], "sample_indices": []},
    )
    monkeypatch.setattr(
        variation_pipeline,
        "validate_variation",
        lambda *_args, **_kwargs: {"status": "not_available"},
    )
    updates = []

    variation_pipeline.run_hv2_variations(
        job,
        {"output_video": str(job.output_video_path)},
        lambda percent, _message: updates.append(percent),
        output_module="hv7",
        defer_packaging=True,
    )

    assert updates == sorted(updates)
    assert updates[-1] == 90
