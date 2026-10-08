from collections import defaultdict
from types import SimpleNamespace

from backend.video_variations import pipeline as variation_pipeline
from backend.video_variations.ffmpeg_engine import MediaProbe


def test_twenty_jobs_each_render_five_distinct_variations_sequentially(monkeypatch, tmp_path):
    active = defaultdict(int)
    maximum = defaultdict(int)

    def render(profile_id, source, destination, seed, timeout_seconds):
        job_key = source.parent.name
        active[job_key] += 1
        maximum[job_key] = max(maximum[job_key], active[job_key])
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(f"{profile_id}:{seed}".encode())
        active[job_key] -= 1
        return {"output_path": str(destination), "byte_size": destination.stat().st_size}

    def reprotect(source, destination, config, progress_callback=None):
        destination.write_bytes(source.read_bytes())
        return {"sample_indices": [], "intended_samples": []}

    monkeypatch.setattr(variation_pipeline, "render_edit_intermediate", render)
    monkeypatch.setattr(
        variation_pipeline, "probe_media",
        lambda _path: MediaProbe(160, 120, 12.0, 1.0, False),
    )
    monkeypatch.setattr(variation_pipeline, "reapply_hv2", reprotect)
    monkeypatch.setattr(
        variation_pipeline, "validate_variation",
        lambda *_args, **_kwargs: {"status": "not_available"},
    )

    for index in range(20):
        job_dir = tmp_path / f"job-{index:02d}"
        job_dir.mkdir()
        base = job_dir / "output.mp4"
        base.write_bytes(b"protected")
        job = SimpleNamespace(
            job_id=f"job-{index:02d}", job_dir=job_dir, output_video_path=base,
            video_id=f"upload-{index:02d}",
            config={
                "hv2_variation_mode": "automatic",
                "hv2_variation_count": 5,
                "_hv2_variation_seed": 1000 + index,
            },
        )
        result = variation_pipeline.run_hv2_variations(
            job, {"hide_mode": "hide_video_2", "output_video": str(base)},
            lambda *_args: None,
        )
        completed = [item for item in result["variations"] if item["state"] == "completed"]
        assert len(completed) == 5
        assert len({item["artifact_id"] for item in completed}) == 5
        assert len({item["template_id"] for item in completed}) == 5

    assert set(maximum.values()) == {1}
