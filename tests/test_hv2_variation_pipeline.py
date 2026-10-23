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


def test_hv2_records_optional_validation_after_variations(monkeypatch, tmp_path):
    events = []
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    job = SimpleNamespace(
        job_id="job",
        job_dir=tmp_path,
        output_video_path=tmp_path / "output.mp4",
        config={"hide_mode": "hide_video_2", "face_attack": True},
    )
    monkeypatch.setattr(
        orchestrator,
        "run_hv2_variations",
        lambda _job, result, _progress: events.append("variations") or result,
    )

    def validate(result, *, config, source_path):
        events.append("validation")
        assert config is job.config
        assert Path(source_path) == source
        return {**result, "model_validation": {"face_validator": {"status": "completed"}}}

    monkeypatch.setattr(orchestrator, "attach_optional_model_validation", validate)

    result = orchestrator._complete_hv2_job(
        job,
        {"output_video": str(job.output_video_path)},
        lambda *_: None,
        False,
        source_path=source,
    )

    assert events == ["variations", "validation"]
    assert result["model_validation"]["face_validator"]["status"] == "completed"


def test_hv2_face_validation_progress_is_monotonic_with_variations(monkeypatch, tmp_path):
    updates = []
    job = SimpleNamespace(
        job_id="job", job_dir=tmp_path, output_video_path=tmp_path / "output.mp4",
        config={
            "hide_mode": "hide_video_2", "face_validation": True,
            "hv2_variation_mode": "automatic", "hv2_variation_count": 1,
        },
    )

    def protect(**kwargs):
        job.output_video_path.write_bytes(b"protected")
        kwargs["progress"](100, "Proteção concluída")
        return {"output_video": str(job.output_video_path)}

    def vary(_job, result, progress):
        progress(100, "Variações concluídas")
        return result

    monkeypatch.setattr(orchestrator, "_run_hv2_streaming_pipeline", protect)
    monkeypatch.setattr(orchestrator, "run_hv2_variations", vary)
    monkeypatch.setattr(
        orchestrator,
        "attach_optional_model_validation",
        lambda result, **_kwargs: {
            **result, "model_validation": {"face_validator": {"status": "completed"}},
        },
    )

    orchestrator.run_pipeline(
        job, str(tmp_path / "input.mp4"),
        progress_callback=lambda percent, _message: updates.append(percent),
        manage_job_lifecycle=False,
    )

    assert updates == sorted(updates)
    assert updates[-2:] == [99, 100]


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


def test_unconfirmed_variation_is_retained_but_delivery_is_partial(monkeypatch, tmp_path):
    job = SimpleNamespace(
        job_id="job", job_dir=tmp_path, output_video_path=tmp_path / "output.mp4",
        config={
            "hv2_variation_mode": "manual",
            "hv2_variation_template_ids": ["gelo"],
        },
    )
    job.output_video_path.write_bytes(b"protected")
    monkeypatch.setattr(variation_pipeline, "resolve_manifest", lambda **_values: [{
        "index": 1, "artifact_id": "var01", "template_id": "gelo",
        "label": "Gelo", "seed": 1, "state": "pending",
    }])
    monkeypatch.setattr(
        variation_pipeline,
        "render_edit_intermediate",
        lambda _profile, _source, destination, _seed, timeout_seconds:
            (destination.write_bytes(b"edited"), {})[1],
    )
    monkeypatch.setattr(
        variation_pipeline,
        "reapply_hv2",
        lambda source, destination, _config, progress_callback=None:
            (destination.write_bytes(source.read_bytes()), {
                "intended_samples": [], "sample_indices": [],
                "module_execution": {"requested": ["lsb"], "executed": ["lsb"]},
            })[1],
    )
    monkeypatch.setattr(
        variation_pipeline,
        "validate_variation",
        lambda *_args, **_kwargs: {"status": "not_detected"},
    )

    result = variation_pipeline.run_hv2_variations(
        job, {"output_video": str(job.output_video_path)}, lambda *_args: None,
    )
    delivered = variation_pipeline.attach_delivery_status(result)

    assert result["variations"][0]["state"] == "completed"
    assert (tmp_path / "variations" / "var01.mp4").read_bytes() == b"edited"
    assert result["variation_summary"]["validation_failed"] == 1
    assert result["variation_summary"]["state"] == "partial_success"
    assert delivered["delivery_status"] == "partial_success"
