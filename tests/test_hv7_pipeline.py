from pathlib import Path
from types import SimpleNamespace
import zipfile
import numpy as np
import pytest

from backend.core.job_manager import Job
from backend.pipeline import hv7_pipeline, orchestrator


@pytest.fixture(autouse=True)
def stub_hv7_media_normalization(monkeypatch):
    def normalize(source, _destination, *, audio_only=False):
        return None if audio_only else Path(source)

    monkeypatch.setattr(orchestrator, "normalize_hv7_visual_audio", normalize)
    monkeypatch.setattr(hv7_pipeline, "normalize_hv7_visual_audio", normalize)


def hv7_job(tmp_path, *, variation_mode="automatic", variation_count=1):
    audio = tmp_path / "layer.mp3"
    audio.write_bytes(b"mp3")
    return Job(
        job_id="hv7-job",
        video_id="sale.mp4",
        workspace_root=tmp_path,
        config={
            "hide_mode": "hide_video_7",
            "quality": "vps_cpu",
            "metadata_clean": False,
            "hv2_robustness": "classic",
            "lsb_mode": "cloak",
            "lsb_intensity": 0.8,
            "lsb_affect_bits": 1,
            "hv2_variation_mode": variation_mode,
            "hv2_variation_count": variation_count,
            "hv2_variation_template_ids": [],
            "_hv2_variation_seed": 7,
            "_source_filename": "sale.mp4",
            "_hv7_audio_path": str(audio),
            "hv7_lfe_gain_mode": "attenuated",
        },
    )


@pytest.mark.parametrize("flags,selected", [
    ({"ocr_attack": True}, ["anti_ocr"]),
    ({"face_attack": True}, ["anti_face"]),
    ({"ocr_attack": True, "face_attack": True}, ["anti_ocr", "anti_face"]),
])
def test_classic_hv7_runs_selected_processors_before_lsb_on_base_and_variation(monkeypatch, tmp_path, flags, selected):
    from backend.video_variations import hv2_reprotect, pipeline as variations

    job = hv7_job(tmp_path, variation_mode="manual")
    job.config.update(flags, hv2_variation_template_ids=["blur_entrada"])
    events = []
    factories = []

    class Processor:
        def perturb_frames(self, frames):
            events.extend(selected)
            return frames

    class LSB:
        def __init__(self, **kwargs):
            pass

        def perturb_frames(self, frames):
            events.append("lsb")
            return frames

    def factory(config):
        factories.append(dict(config))
        return LSB() if config["hide_mode"] == "hide_video_2" else Processor()

    def reconstruct(**options):
        frame = np.zeros((8, 8, 3), dtype=np.uint8)
        result = options["apply_fn"](frame)
        Path(options["output_path"]).write_bytes(b"protected")
        return options["output_path"], [result], [0]

    def edit(_profile, _source, destination, *_args, **kwargs):
        events.append("edit")
        destination.write_bytes(b"edited")

    def audio(source, *_args, gain_mode=None):
        events.append("audio-base" if Path(source) == job.output_video_path else "audio-variation")
        return {"decodable": True}

    monkeypatch.setattr(orchestrator, "create_attack", factory)
    monkeypatch.setattr(hv2_reprotect, "LSBAttack", LSB)
    monkeypatch.setattr(hv2_reprotect, "create_attack", factory, raising=False)
    facts = {"fps": 30, "width": 8, "height": 8, "total_frames": 1, "duration_sec": 1 / 30}
    monkeypatch.setattr(orchestrator, "get_video_info", lambda _: facts)
    monkeypatch.setattr(hv2_reprotect, "get_video_info", lambda _: facts)
    monkeypatch.setattr(orchestrator, "reconstruct_hv2_streaming", reconstruct)
    monkeypatch.setattr(hv2_reprotect, "reconstruct_hv2_streaming", reconstruct)
    monkeypatch.setattr(orchestrator, "validate_hv2_delivery", lambda **_: {"technical_status": "passed", "effect_status": "retained"})
    monkeypatch.setattr(variations, "render_edit_intermediate", edit)
    monkeypatch.setattr(variations, "validate_variation", lambda *_: {"status": "verified"})
    monkeypatch.setattr(hv7_pipeline, "apply_hide_audio_51", audio)
    result = orchestrator.run_pipeline(job, "source.mp4", manage_job_lifecycle=False)

    assert events == [*selected, "lsb", "edit", *selected, "lsb", "audio-base", "audio-variation"]
    processor_configs = [config for config in factories if config["hide_mode"] != "hide_video_2"]
    assert len(processor_configs) == 2
    assert all(all(config.get(flag) is True for flag in flags) for config in processor_configs)
    assert all(config["lambda_yolo"] == 0.0 for config in processor_configs)
    assert all(config["lambda_clip"] == 0.0 for config in processor_configs)
    assert result["module_execution"]["executed"] == [*selected, "lsb"]
    assert result["variations"][0]["module_execution"]["executed"] == [*selected, "lsb"]


def test_hv7_orders_visual_variations_before_audio(monkeypatch, tmp_path):
    events = []
    job = hv7_job(tmp_path)
    job.config.pop("hv7_lfe_gain_mode")
    job.config["hv7_lfe_gain_db"] = -7
    applied_gains = []

    def protect(**_kwargs):
        events.append("protect-base")
        job.output_video_path.write_bytes(b"protected")
        return {"hide_mode": "hide_video_2", "output_video": str(job.output_video_path)}

    def vary(_job, base_results, _progress, **options):
        events.extend(["edit", "reprotect"])
        assert options["output_module"] == "hv7"
        assert options["defer_packaging"] is True
        assert callable(options["prepare_intermediate"])
        variation = job.job_dir / "variations" / "var01.mp4"
        variation.parent.mkdir(parents=True, exist_ok=True)
        variation.write_bytes(b"variation")
        return {
            **base_results,
            "variations": [{
                "index": 1, "artifact_id": "var01", "label": "Ajuste",
                "state": "completed", "filename": "approved_sale-hv7-var01.mp4",
                "validation": {"status": "verified"}, "_path": str(variation),
            }],
            "variation_summary": {"state": "completed", "requested": 1, "completed": 1, "failed": 0},
        }

    def add_audio(source, _audio, target, *, gain_db):
        label = "audio-base" if Path(source) == job.output_video_path else "audio-var01"
        events.append(label)
        applied_gains.append(gain_db)
        if Path(source) != Path(target):
            Path(target).write_bytes(Path(source).read_bytes())
        return {"decodable": True, "channel_layout": "5.1"}

    monkeypatch.setattr(orchestrator, "_run_hv2_streaming_pipeline", protect)
    monkeypatch.setattr(hv7_pipeline, "run_hv2_variations", vary)
    monkeypatch.setattr(hv7_pipeline, "apply_hide_audio_51", add_audio)

    result = orchestrator.run_pipeline(
        job, str(tmp_path / "input.mp4"), manage_job_lifecycle=False,
    )

    assert events == ["protect-base", "edit", "reprotect", "audio-base", "audio-var01"]
    assert applied_gains == [-7, -7]
    assert result["hide_mode"] == "hide_video_7"
    assert result["variations"][0]["filename"] == "approved_sale-hv7-var01.mp4"


def test_hv7_without_variations_still_finalizes_base(monkeypatch, tmp_path):
    job = hv7_job(tmp_path, variation_mode="none", variation_count=0)
    job.output_video_path.write_bytes(b"protected")
    calls = []
    monkeypatch.setattr(
        hv7_pipeline,
        "run_hv2_variations",
        lambda _job, base, _progress, **_options: base,
    )
    monkeypatch.setattr(
        hv7_pipeline,
        "apply_hide_audio_51",
        lambda source, _audio, _target, *, gain_mode: calls.append((Path(source), gain_mode)) or {
            "decodable": True,
            "gain_mode": gain_mode,
        },
    )

    result = hv7_pipeline.complete_hv7_job(
        job, {"output_video": str(job.output_video_path)}, lambda *_: None, False,
    )

    assert calls == [(job.output_video_path, "attenuated")]
    assert result["hv7"]["audio"]["gain_mode"] == "attenuated"


def test_hv7_records_optional_validation_after_hide_audio(monkeypatch, tmp_path):
    events = []
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    job = hv7_job(tmp_path, variation_mode="none", variation_count=0)
    job.config["face_attack"] = True
    job.output_video_path.write_bytes(b"protected")
    monkeypatch.setattr(
        hv7_pipeline,
        "run_hv2_variations",
        lambda _job, base, _progress, **_options: base,
    )
    monkeypatch.setattr(
        hv7_pipeline,
        "apply_hide_audio_51",
        lambda *_args, **_kwargs: events.append("audio") or {"decodable": True},
    )

    def validate(result, *, config, source_path):
        events.append("validation")
        assert config is job.config
        assert Path(source_path) == source
        return {**result, "model_validation": {"face_validator": {"status": "completed"}}}

    monkeypatch.setattr(hv7_pipeline, "attach_optional_model_validation", validate)

    result = hv7_pipeline.complete_hv7_job(
        job,
        {"output_video": str(job.output_video_path)},
        lambda *_: None,
        False,
        source_path=source,
    )

    assert events == ["audio", "validation"]
    assert result["model_validation"]["face_validator"]["status"] == "completed"


def test_hv7_without_variations_keeps_orchestrator_progress_monotonic(monkeypatch, tmp_path):
    job = hv7_job(tmp_path, variation_mode="none", variation_count=0)
    updates = []

    def protect(**kwargs):
        job.output_video_path.write_bytes(b"protected")
        kwargs["progress"](100, "Proteção visual concluída")
        return {"output_video": str(job.output_video_path)}

    monkeypatch.setattr(orchestrator, "_run_hv2_streaming_pipeline", protect)
    monkeypatch.setattr(
        hv7_pipeline,
        "run_hv2_variations",
        lambda _job, base, _progress, **_options: base,
    )
    monkeypatch.setattr(
        hv7_pipeline,
        "apply_hide_audio_51",
        lambda *_args, **_kwargs: {"decodable": True},
    )

    orchestrator.run_pipeline(
        job,
        str(tmp_path / "input.mp4"),
        progress_callback=lambda percent, _message: updates.append(percent),
        manage_job_lifecycle=False,
    )

    assert updates == sorted(updates)
    assert updates == [90, 91, 100]


def test_partial_variation_failure_excludes_failed_file_from_bundle(monkeypatch, tmp_path):
    job = hv7_job(tmp_path, variation_count=2)
    job.output_video_path.write_bytes(b"protected")
    variation = job.job_dir / "variations" / "var01.mp4"
    variation.parent.mkdir(parents=True, exist_ok=True)
    variation.write_bytes(b"variation")

    monkeypatch.setattr(
        hv7_pipeline,
        "run_hv2_variations",
        lambda _job, base, _progress, **_options: {
            **base,
            "variations": [
                {
                    "index": 1, "artifact_id": "var01", "label": "OK",
                    "state": "completed", "filename": "approved_sale-hv7-var01.mp4",
                    "validation": {"status": "verified"}, "_path": str(variation),
                },
                {
                    "index": 2, "artifact_id": "var02", "label": "Falhou",
                    "state": "failed", "error": "variation_render_failed",
                    "validation": {"status": "failed"},
                },
            ],
            "variation_summary": {"state": "partial_success", "requested": 2, "completed": 1, "failed": 1},
        },
    )
    monkeypatch.setattr(
        hv7_pipeline,
        "apply_hide_audio_51",
        lambda *_args, **_kwargs: {"decodable": True, "channel_layout": "5.1"},
    )

    result = hv7_pipeline.complete_hv7_job(
        job, {"output_video": str(job.output_video_path)}, lambda *_: None, False,
    )

    assert result["variation_summary"]["state"] == "partial_success"
    with zipfile.ZipFile(job.job_dir / "variations.zip") as archive:
        assert archive.namelist() == [
            "approved_sale-hv7.mp4",
            "approved_sale-hv7-var01.mp4",
        ]
    assert {item["artifact_id"] for item in result["artifacts"]} == {"var01", "bundle"}


def test_five_variations_finalize_base_and_every_success(monkeypatch, tmp_path):
    job = hv7_job(tmp_path, variation_count=5)
    job.output_video_path.write_bytes(b"protected")
    variations = []
    for index in range(1, 6):
        path = job.job_dir / "variations" / f"var{index:02d}.mp4"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(str(index).encode())
        variations.append({
            "index": index, "artifact_id": f"var{index:02d}", "label": str(index),
            "state": "completed", "filename": f"approved_sale-hv7-var{index:02d}.mp4",
            "validation": {"status": "verified"}, "_path": str(path),
        })
    monkeypatch.setattr(
        hv7_pipeline,
        "run_hv2_variations",
        lambda _job, base, _progress, **_options: {
            **base, "variations": variations,
            "variation_summary": {"state": "completed", "requested": 5, "completed": 5, "failed": 0},
        },
    )
    finalized = []
    monkeypatch.setattr(
        hv7_pipeline,
        "apply_hide_audio_51",
        lambda source, *_args, gain_mode=None: finalized.append(Path(source)) or {"decodable": True},
    )

    hv7_pipeline.complete_hv7_job(
        job, {"output_video": str(job.output_video_path)}, lambda *_: None, False,
    )

    assert finalized == [job.output_video_path] + [
        job.job_dir / "variations" / f"var{index:02d}.mp4" for index in range(1, 6)
    ]
