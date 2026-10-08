"""Real HV2 + editing + Hide Audio composition, including silent videos."""

from pathlib import Path
import hashlib
import shutil
import subprocess
import zipfile

import numpy as np
import pytest

from backend.core.audio_media_io import probe_media
from backend.core.ffmpeg_path import get_ffmpeg
from backend.core.job_manager import Job
from backend.core.video_io import get_video_info
from backend.pipeline import hv7_pipeline
from backend.pipeline.orchestrator import run_pipeline
from backend.video_variations import pipeline as variation_pipeline


pytestmark = pytest.mark.skipif(not shutil.which(get_ffmpeg()), reason="FFmpeg unavailable")


@pytest.mark.parametrize(
    ("has_audio", "gain_mode", "robustness", "picture_duration", "audio_duration"),
    [(True, "original", "classic", 0.75, 0.75),
     (False, "attenuated", "lsb_dct", 0.75, 0),
     (True, "original", "classic", 3.0, 0.5),
     (True, "attenuated", "lsb_dct", 3.0, 0.5)],
)
def test_hv7_real_base_and_variations_have_validated_51_audio(
    monkeypatch, tmp_path, has_audio, gain_mode, robustness, picture_duration, audio_duration,
):
    source = tmp_path / "campaign.mp4"
    mp3 = tmp_path / "owned.mp3"
    command = [get_ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
               f"testsrc2=size=96x64:rate=8:duration={picture_duration}"]
    if has_audio:
        command += ["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={audio_duration}",
                    "-c:a", "aac"]
    command += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-y", str(source)]
    subprocess.run(command, check=True, capture_output=True)
    source_checksum = hashlib.sha256(source.read_bytes()).hexdigest()
    subprocess.run([
        get_ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
        "sine=frequency=60:sample_rate=48000:duration=0.25",
        "-c:a", "libmp3lame", "-y", str(mp3),
    ], check=True, capture_output=True)
    job = Job(job_id="hv7-real", video_id="campaign", workspace_root=tmp_path / "jobs", config={
        "hide_mode": "hide_video_7", "quality": "vps_cpu", "ocr_attack": False,
        "face_attack": False, "metadata_clean": False, "_source_filename": source.name,
        "_hv7_audio_path": str(mp3), "hv7_lfe_gain_mode": gain_mode,
        "hv2_robustness": robustness, "lsb_intensity": 0.61,
        "hv2_variation_mode": "manual",
        "hv2_variation_template_ids": ["sutil_clean", "warm_crop"],
        "_hv2_variation_seed": 13,
    })
    picture_durations = {}
    edited_durations = {}
    real_finalizer = hv7_pipeline.apply_hide_audio_51
    real_reprotect = variation_pipeline.reapply_hv2

    def reprotect(source, destination, config, progress_callback=None):
        edited_durations[destination] = get_video_info(str(source))["duration_sec"]
        return real_reprotect(source, destination, config, progress_callback)

    def finalize(source, audio, destination, *, gain_mode):
        # The visual templates may change speed. Independently measure each
        # protected picture before audio muxing to catch accidental truncation.
        picture_durations[destination] = get_video_info(str(source))["duration_sec"]
        return real_finalizer(source, audio, destination, gain_mode=gain_mode)

    monkeypatch.setattr(hv7_pipeline, "apply_hide_audio_51", finalize)
    monkeypatch.setattr(variation_pipeline, "reapply_hv2", reprotect)
    result = run_pipeline(job, str(source), manage_job_lifecycle=False)
    assert hashlib.sha256(source.read_bytes()).hexdigest() == source_checksum
    assert not list(job.job_dir.glob("hv7-visual-*"))
    assert not list(job.job_dir.rglob(".hv7-soundtrack-*"))

    assert result["hide_mode"] == "hide_video_7"
    assert result["hv7"]["visual_processing"] is True
    assert result["hv7"]["audio"]["gain_mode"] == gain_mode
    assert result["hv7"]["audio"]["decodable"] is True
    assert result["variation_summary"] == {
        "state": "completed", "requested": 2, "completed": 2, "failed": 0,
        "bundle_state": "completed",
    }, result["variations"]
    assert all(item["hide_audio"]["decodable"] for item in result["variations"])
    assert picture_durations[job.output_video_path] == pytest.approx(picture_duration)
    assert all(abs(picture_durations[path] - duration) < 0.1 for path, duration in edited_durations.items()), [(path.name, duration, picture_durations[path]) for path, duration in edited_durations.items()]
    videos = [job.output_video_path, *[
        Path(item["path"]) for item in result["artifacts"] if item["kind"] == "variation"
    ]]
    for output in videos:
        facts = probe_media(output)
        audio = [s for s in facts["streams"] if s["codec_type"] == "audio"]
        assert len(audio) == 1
        assert audio[0]["codec_name"] == "aac"
        assert audio[0]["channels"] == 6
        assert audio[0]["channel_layout"] == "5.1"
        assert int(audio[0]["sample_rate"]) == 48000
        assert abs(float(facts["format"]["duration"]) - picture_durations[output]) < 0.1
        decoded = subprocess.run([
            get_ffmpeg(), "-v", "error", "-xerror", "-i", str(output),
            "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-",
        ], capture_output=True)
        assert decoded.returncode == 0, decoded.stderr
        pcm = subprocess.run([
            get_ffmpeg(), "-v", "error", "-i", str(output), "-map", "0:a:0",
            "-c:a", "pcm_f32le", "-f", "f32le", "-",
        ], check=True, capture_output=True)
        samples = np.frombuffer(pcm.stdout, dtype="<f4").reshape(-1, 6)[4800:-4800]
        assert np.sqrt(np.mean(samples[:, 3] ** 2)) > 0.005
        assert np.max(np.abs(samples[:, [2, 4, 5]])) < 0.001
        if has_audio:
            assert np.sqrt(np.mean(samples[:9600, :2] ** 2)) > 0.02
            if audio_duration < picture_duration:
                assert np.max(np.abs(samples[-9600:, :2])) < 0.001
        else:
            assert np.max(np.abs(samples[:, :2])) < 0.001

    with zipfile.ZipFile(job.job_dir / "variations.zip") as archive:
        assert archive.namelist() == [
            "approved_campaign-hv7.mp4", "approved_campaign-hv7-var01.mp4",
            "approved_campaign-hv7-var02.mp4",
        ]
        assert archive.read("approved_campaign-hv7.mp4") == job.output_video_path.read_bytes()
