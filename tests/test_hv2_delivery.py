import numpy as np
import pytest
import wave


@pytest.mark.parametrize("builder", ["raw", "master"])
def test_gpu_delivery_uses_nvenc_quality_options_and_preserves_audio(monkeypatch, builder):
    from backend.core import ffmpeg_encoder
    from backend.pipeline import hv2_delivery

    monkeypatch.setenv("HIDEVIDEO_GPU_ACCELERATION", "1")
    monkeypatch.setattr(ffmpeg_encoder, "_probe_default", lambda: "h264_nvenc")
    if builder == "master":
        command = hv2_delivery.build_hv2_delivery_from_master_command(
            ffmpeg_path="ffmpeg", master_path="master.mkv", output_path="delivery.mp4",
        )
    else:
        command = hv2_delivery.build_hv2_ffmpeg_command(
            ffmpeg_path="ffmpeg", width=16, height=8, fps=25.0,
            audio_source="original.mp4", audio_was_perturbed=False,
            output_path="delivery.mp4", sar="1:1",
        )
    assert command[command.index("-c:v") + 1] == "h264_nvenc"
    assert command[command.index("-preset") + 1] == "p4"
    assert command[command.index("-cq") + 1] == "18"
    assert "-crf" not in command
    assert command[command.index("-c:a") + 1] == "copy"
    assert "+faststart" in command


def test_cpu_delivery_does_not_probe_nvenc(monkeypatch):
    from backend.core import ffmpeg_encoder
    from backend.pipeline import hv2_delivery

    monkeypatch.setenv("HIDEVIDEO_GPU_ACCELERATION", "0")
    monkeypatch.setattr(ffmpeg_encoder, "_probe_default", lambda: pytest.fail("CPU probe"))
    command = hv2_delivery.build_hv2_delivery_from_master_command(
        ffmpeg_path="ffmpeg", master_path="master.mkv", output_path="delivery.mp4",
    )
    assert command[command.index("-c:v") + 1] == "libx264"
    assert command[command.index("-preset") + 1] == "veryfast"
    assert command[command.index("-crf") + 1] == "18"


def test_hv2_lossless_command_uses_ffv1_rgb_and_copies_audio():
    from backend.pipeline.hv2_delivery import build_hv2_lossless_ffmpeg_command

    command = build_hv2_lossless_ffmpeg_command(
        ffmpeg_path="ffmpeg",
        width=16,
        height=8,
        fps=25.0,
        audio_source="original.mp4",
        output_path="master.mkv",
        sar="1:1",
    )

    assert command[command.index("-c:v") + 1] == "ffv1"
    assert command[command.index("-pix_fmt", command.index("-c:v")) + 1] == "bgr0"
    assert command[command.index("-c:a") + 1] == "copy"
    assert "libx264" not in command


def test_hv2_delivery_command_transcodes_master_to_one_h264_pass():
    from backend.pipeline.hv2_delivery import build_hv2_delivery_from_master_command

    command = build_hv2_delivery_from_master_command(
        ffmpeg_path="ffmpeg",
        master_path="master.mkv",
        output_path="delivery.mp4",
    )

    assert command.count("libx264") == 1
    assert command[command.index("-c:a") + 1] == "copy"
    assert "ffv1" not in command


def test_hv2_command_encodes_video_once_and_copies_unmodified_audio():
    from backend.pipeline.hv2_delivery import build_hv2_ffmpeg_command

    command = build_hv2_ffmpeg_command(
        ffmpeg_path="ffmpeg",
        width=16,
        height=8,
        fps=25.0,
        audio_source="original.mp4",
        audio_was_perturbed=False,
        output_path="output.mp4",
        sar=None,
    )

    assert command.count("libx264") == 1
    assert command[command.index("-c:a") + 1] == "copy"
    assert "mp4v" not in command
    assert command.count("pipe:0") == 1


def test_hv2_command_encodes_perturbed_audio_once_as_aac():
    from backend.pipeline.hv2_delivery import build_hv2_ffmpeg_command

    command = build_hv2_ffmpeg_command(
        ffmpeg_path="ffmpeg",
        width=16,
        height=8,
        fps=25.0,
        audio_source="perturbed.wav",
        audio_was_perturbed=True,
        output_path="output.mp4",
        sar="1:1",
    )

    assert command[command.index("-c:a") + 1] == "aac"
    assert command.count("libx264") == 1
    assert "setsar=1/1" in command


def test_requested_audio_on_silence_is_reported_without_false_success(monkeypatch, tmp_path):
    from backend.pipeline import hv2_delivery

    def extract(_source, destination):
        with wave.open(str(destination), "wb") as target:
            target.setnchannels(1)
            target.setsampwidth(2)
            target.setframerate(16000)
            target.writeframes(np.zeros(1600, dtype="<i2").tobytes())
        return True

    monkeypatch.setattr(hv2_delivery, "has_audio_stream", lambda _path: True)
    monkeypatch.setattr(hv2_delivery, "extract_audio_wav", extract)
    evidence = {}

    source, applied = hv2_delivery._prepare_audio_source(
        "source.mp4", tmp_path,
        {"enabled": True, "mode": "phase", "intensity": 0.5},
        evidence,
    )

    assert source == "source.mp4"
    assert applied is False
    assert evidence["status"] == "not_applied"
    assert evidence["reason"] == "silent_input"


def test_audio_transform_failure_is_terminal_and_keeps_evidence(monkeypatch, tmp_path):
    from backend.pipeline import hv2_delivery

    class FailedPerturber:
        last_report = {"status": "failed", "reason": "transform_failed", "error": "boom"}

        def __init__(self, **_kwargs):
            pass

        def perturb_audio_file(self, _source, _target):
            return False

    monkeypatch.setattr(hv2_delivery, "has_audio_stream", lambda _path: True)
    monkeypatch.setattr(hv2_delivery, "extract_audio_wav", lambda _source, _target: True)
    monkeypatch.setattr(hv2_delivery, "AudioPerturber", FailedPerturber)
    evidence = {}

    with pytest.raises(RuntimeError, match="did not complete"):
        hv2_delivery._prepare_audio_source(
            "source.mp4", tmp_path,
            {"enabled": True, "mode": "phase", "intensity": 0.5},
            evidence,
        )

    assert evidence == FailedPerturber.last_report


def test_streaming_encoder_broken_pipe_includes_ffmpeg_diagnostics(monkeypatch, tmp_path):
    from backend.pipeline import hv2_delivery

    class FakeCapture:
        def __init__(self):
            self.reads = 0

        def isOpened(self):
            return True

        def get(self, prop):
            return {
                hv2_delivery.cv2.CAP_PROP_FRAME_COUNT: 1,
                hv2_delivery.cv2.CAP_PROP_FRAME_WIDTH: 16,
                hv2_delivery.cv2.CAP_PROP_FRAME_HEIGHT: 8,
            }.get(prop, 0)

        def read(self):
            self.reads += 1
            if self.reads == 1:
                return True, np.zeros((8, 16, 3), dtype=np.uint8)
            return False, None

        def release(self):
            pass

    class BrokenInput:
        def write(self, _data):
            raise BrokenPipeError("closed")

    class FailedProcess:
        def __init__(self, *, stderr):
            self.stdin = BrokenInput()
            self._stderr = stderr
            stderr.write(b"audio stream ended before video frames")
            stderr.flush()

        def poll(self):
            return 1

        def wait(self, timeout):
            return 1

    monkeypatch.setenv("HIDEVIDEO_GPU_ACCELERATION", "0")
    monkeypatch.setattr(hv2_delivery.cv2, "VideoCapture", lambda _path: FakeCapture())
    monkeypatch.setattr(hv2_delivery, "has_audio_stream", lambda _path: False)
    monkeypatch.setattr(hv2_delivery, "get_video_sar", lambda _path: None)
    monkeypatch.setattr(
        hv2_delivery.subprocess,
        "Popen",
        lambda _command, **kwargs: FailedProcess(stderr=kwargs["stderr"]),
    )

    with pytest.raises(
        RuntimeError,
        match="audio stream ended before video frames",
    ):
        hv2_delivery.reconstruct_hv2_streaming(
            video_path="edited.mp4",
            output_path=str(tmp_path / "output.mp4"),
            fps=25.0,
            apply_fn=lambda frame: frame,
        )


def test_sample_comparison_reports_retained_lsb_and_visible_delta():
    from backend.pipeline.hv2_delivery import compare_hv2_samples

    original = np.full((2, 2, 3), 101, dtype=np.uint8)
    intended = np.full((2, 2, 3), 100, dtype=np.uint8)
    delivered = intended.copy()

    report = compare_hv2_samples(
        original_samples=[original],
        intended_samples=[intended],
        delivered_samples=[delivered],
        affect_bits=1,
    )

    assert report["sample_count"] == 1
    assert report["lsb_retention_ratio"] == 1.0
    assert report["changed_value_ratio"] == 1.0
    assert report["mean_absolute_delta"] == 1.0
    assert report["effect_status"] == "retained"
    assert report["effect_survived"] is True


def test_sample_comparison_does_not_claim_survival_at_random_bit_agreement():
    from backend.pipeline.hv2_delivery import compare_hv2_samples

    original = np.zeros((1, 4, 3), dtype=np.uint8)
    intended = np.array([[[0, 0, 0], [0, 0, 0], [1, 1, 1], [1, 1, 1]]], dtype=np.uint8)
    delivered = np.zeros((1, 4, 3), dtype=np.uint8)

    report = compare_hv2_samples(
        original_samples=[original],
        intended_samples=[intended],
        delivered_samples=[delivered],
        affect_bits=1,
    )

    assert report["lsb_retention_ratio"] == 0.5
    assert report["effect_status"] == "not_retained"
    assert report["effect_survived"] is False


def test_sample_comparison_uses_mean_squared_error_for_psnr():
    from backend.pipeline.hv2_delivery import compare_hv2_samples

    original = np.zeros((1, 2, 3), dtype=np.uint8)
    intended = np.zeros((1, 2, 3), dtype=np.uint8)
    delivered = np.array([[[0, 0, 0], [2, 2, 2]]], dtype=np.uint8)

    report = compare_hv2_samples(
        original_samples=[original],
        intended_samples=[intended],
        delivered_samples=[delivered],
        affect_bits=1,
    )

    assert report["mean_absolute_delta"] == 1.0
    assert report["psnr_db"] == 45.121


def test_delivery_validation_rejects_lost_audio(monkeypatch, tmp_path):
    from backend.pipeline import hv2_delivery

    output_path = tmp_path / "output.mp4"
    output_path.write_bytes(b"final-mp4")

    monkeypatch.setattr(
        hv2_delivery,
        "get_video_info",
        lambda _path: {
            "fps": 25.0,
            "width": 16,
            "height": 8,
            "total_frames": 10,
            "duration_sec": 0.4,
        },
    )
    monkeypatch.setattr(
        hv2_delivery,
        "has_audio_stream",
        lambda path: path == "original.mp4",
    )

    with pytest.raises(RuntimeError, match="audio stream was not preserved"):
        hv2_delivery.validate_hv2_delivery(
            original_path="original.mp4",
            output_path=str(output_path),
            sample_indices=[],
            intended_samples=[],
            affect_bits=1,
        )
