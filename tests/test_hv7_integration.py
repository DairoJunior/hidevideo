import importlib
import subprocess
import time
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest

from backend.core.audio_media_io import probe_media
from backend.core.ffmpeg_path import get_ffmpeg
from backend.core.job_manager import Job, JobManager, JobStatus
from backend.pipeline import orchestrator


def engine():
    return importlib.import_module("backend.audio.hide_audio_51")


def make_video(path: Path, *, with_audio: bool) -> None:
    command = [
        get_ffmpeg(), "-v", "error",
        "-f", "lavfi", "-i", "color=c=blue:s=64x64:d=2:r=10",
    ]
    if with_audio:
        command += ["-f", "lavfi", "-i", "sine=frequency=440:duration=2"]
    command += ["-c:v", "mpeg4"]
    if with_audio:
        command += ["-c:a", "aac"]
    command += ["-t", "2", "-y", str(path)]
    subprocess.run(command, check=True, capture_output=True)


def make_mp3(path: Path) -> None:
    subprocess.run(
        [
            get_ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
            "sine=frequency=60:duration=0.4", "-c:a", "libmp3lame", "-y", str(path),
        ],
        check=True,
        capture_output=True,
    )


def make_short_audio_video(path: Path) -> None:
    subprocess.run(
        [
            get_ffmpeg(), "-v", "error",
            "-f", "lavfi", "-i", "color=c=blue:s=64x64:d=3:r=10",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=0.5",
            "-c:v", "mpeg4", "-c:a", "aac", "-y", str(path),
        ],
        check=True,
        capture_output=True,
    )


def lfe_peak(path: Path) -> int:
    completed = subprocess.run(
        [
            get_ffmpeg(), "-v", "error", "-i", str(path),
            "-map", "0:a:0", "-af", "pan=mono|c0=LFE",
            "-f", "s16le", "-acodec", "pcm_s16le", "-",
        ],
        check=True,
        capture_output=True,
    )
    samples = memoryview(completed.stdout).cast("h")
    return max((abs(sample) for sample in samples), default=0)


class Jobs:
    def __init__(self, jobs):
        self.jobs = {job.job_id: job for job in jobs}

    def get(self, job_id):
        return self.jobs.get(job_id)

    def list(self):
        return list(self.jobs.values())

    def list_artifacts(self, _job_id):
        return []

    def delete(self, job_id):
        self.jobs.pop(job_id, None)


class Uploads:
    object_store = None

    def __init__(self):
        self.deleted = []

    def delete_file(self, upload_id):
        self.deleted.append(upload_id)


@pytest.mark.parametrize("gain_mode", ["original", "attenuated"])
@pytest.mark.parametrize("with_audio", [True, False])
def test_hide_audio_builds_decodable_51_with_nonzero_lfe(
    tmp_path, gain_mode, with_audio,
):
    source = tmp_path / f"source-{with_audio}.mp4"
    layer = tmp_path / "layer.mp3"
    output = tmp_path / f"result-{gain_mode}-{with_audio}.mp4"
    make_video(source, with_audio=with_audio)
    make_mp3(layer)

    report = engine().apply_hide_audio_51(
        source, layer, output, gain_mode=gain_mode,
    )
    facts = probe_media(output)
    audio = [item for item in facts["streams"] if item.get("codec_type") == "audio"]
    video = [item for item in facts["streams"] if item.get("codec_type") == "video"]
    duration = float(facts["format"]["duration"])

    assert report["decodable"] is True
    assert report["gain_mode"] == gain_mode
    assert len(video) == 1
    assert len(audio) == 1
    assert audio[0]["codec_name"] == "aac"
    assert int(audio[0]["channels"]) == 6
    assert audio[0].get("channel_layout") in {"5.1", "5.1(side)"}
    assert abs(duration - 2.0) <= 0.1
    assert lfe_peak(output) > 0


def test_hv7_real_media_runs_hv2_edit_hide_audio_and_bundle(tmp_path):
    source = tmp_path / "campaign.mp4"
    layer = tmp_path / "layer.mp3"
    make_video(source, with_audio=True)
    make_mp3(layer)
    job = Job(
        job_id="hv7-real-media",
        video_id="campaign",
        workspace_root=tmp_path / "jobs",
        config={
            "hide_mode": "hide_video_7",
            "quality": "vps_cpu",
            "ocr_attack": False,
            "face_attack": False,
            "metadata_clean": False,
            "hv2_robustness": "classic",
            "lsb_mode": "cloak",
            "lsb_intensity": 0.8,
            "lsb_affect_bits": 1,
            "visual_noise_enabled": True,
            "visual_noise_type": "gaussian",
            "visual_noise_intensity": 0.05,
            "hv2_variation_mode": "manual",
            "hv2_variation_template_ids": ["blur_entrada"],
            "hv2_variation_count": 0,
            "_hv2_variation_seed": 17,
            "_source_filename": source.name,
            "_hv7_audio_path": str(layer),
            "hv7_lfe_gain_mode": "attenuated",
        },
    )
    updates = []

    result = orchestrator.run_pipeline(
        job,
        str(source),
        progress_callback=lambda percent, _message: updates.append(percent),
        manage_job_lifecycle=False,
    )

    assert updates == sorted(updates)
    assert updates[-1] == 100
    assert result["hide_mode"] == "hide_video_7"
    assert result["variation_summary"]["state"] == "completed"
    assert result["variation_summary"]["bundle_state"] == "completed"
    assert result["variations"][0]["filename"] == "approved_campaign-hv7-var01.mp4"

    base_audio = [
        item for item in probe_media(job.output_video_path)["streams"]
        if item.get("codec_type") == "audio"
    ]
    variation_path = job.job_dir / "variations" / "var01.mp4"
    variation_audio = [
        item for item in probe_media(variation_path)["streams"]
        if item.get("codec_type") == "audio"
    ]
    assert int(base_audio[0]["channels"]) == 6
    assert int(variation_audio[0]["channels"]) == 6
    with zipfile.ZipFile(job.job_dir / "variations.zip") as archive:
        assert archive.namelist() == [
            "approved_campaign-hv7.mp4",
            "approved_campaign-hv7-var01.mp4",
        ]


def test_hv7_short_source_audio_does_not_truncate_video(tmp_path):
    source = tmp_path / "short-audio.mp4"
    layer = tmp_path / "layer.mp3"
    make_short_audio_video(source)
    make_mp3(layer)
    job = Job(
        job_id="hv7-short-source-audio", video_id="campaign",
        workspace_root=tmp_path / "jobs",
        config={
            "hide_mode": "hide_video_7", "quality": "vps_cpu",
            "ocr_attack": False, "face_attack": False, "metadata_clean": False,
            "hv2_robustness": "classic", "lsb_mode": "cloak",
            "lsb_intensity": 0.8, "lsb_affect_bits": 1,
            "hv2_variation_mode": "none", "hv2_variation_count": 0,
            "_source_filename": source.name, "_hv7_audio_path": str(layer),
            "hv7_lfe_gain_mode": "attenuated",
        },
    )

    orchestrator.run_pipeline(job, str(source), manage_job_lifecycle=False)

    facts = probe_media(job.output_video_path)
    video = next(item for item in facts["streams"] if item.get("codec_type") == "video")
    assert abs(float(video.get("duration") or facts["format"]["duration"]) - 3.0) <= 0.15


def test_cleanup_retains_shared_mp3_until_the_last_referencing_job_expires(tmp_path):
    expired = Job(
        job_id="expired", video_id="video-1", workspace_root=tmp_path,
        status=JobStatus.COMPLETED, completed_at=time.time() - 100,
        config={"hide_mode": "hide_video_7", "hv7_audio_upload_id": "audio-1"},
    )
    pending = Job(
        job_id="pending", video_id="video-2", workspace_root=tmp_path,
        status=JobStatus.PENDING,
        config={"hide_mode": "hide_video_7", "hv7_audio_upload_id": "audio-1"},
    )
    repository = Jobs([expired, pending])
    uploads = Uploads()
    manager = JobManager(repository)

    with patch("backend.storage.file_store.file_store", uploads):
        assert manager.cleanup_old_jobs(max_age_sec=10) == 1
        assert uploads.deleted == ["video-1"]

        pending.status = JobStatus.COMPLETED
        pending.completed_at = time.time() - 100
        assert manager.cleanup_old_jobs(max_age_sec=10) == 1

    assert uploads.deleted == ["video-1", "video-2", "audio-1"]
