"""Small real-media fixtures check channel routing, gain and atomic validation."""

import importlib
import importlib.util
import shutil
import subprocess

import numpy as np
import pytest

from backend.core.audio_media_io import probe_media
from backend.core.ffmpeg_path import get_ffmpeg


pytestmark = pytest.mark.skipif(not shutil.which(get_ffmpeg()), reason="FFmpeg unavailable")


def _finalizer():
    assert importlib.util.find_spec("backend.audio.hide_audio_51") is not None, "HV7 5.1 finalizer is missing"
    return importlib.import_module("backend.audio.hide_audio_51")


def _encode(command):
    subprocess.run([get_ffmpeg(), "-v", "error", *command], check=True, capture_output=True)


def _fixtures(tmp_path, has_audio, mp3_duration=0.25, picture_duration=1.2):
    source = tmp_path / "source.mp4"
    mp3 = tmp_path / "owned.mp3"
    command = ["-f", "lavfi", "-i", f"color=c=blue:s=64x64:d={picture_duration}:r=10"]
    if has_audio:
        command += ["-f", "lavfi", "-i", "aevalsrc=0.1*sin(2*PI*440*t)|0.1*sin(2*PI*660*t):s=48000:d=0.6", "-c:a", "aac"]
    _encode([*command, "-c:v", "mpeg4", "-y", str(source)])
    _encode(["-f", "lavfi", "-i", f"sine=frequency=60:sample_rate=48000:duration={mp3_duration}", "-c:a", "libmp3lame", "-y", str(mp3)])
    return source, mp3


def test_short_mp3_loop_keeps_decoded_lfe_for_full_three_second_picture(tmp_path):
    source, mp3 = _fixtures(tmp_path, False, picture_duration=3.0)
    output = tmp_path / "output.mp4"
    report = _finalizer().apply_hide_audio_51(source, mp3, output)
    assert report["duration"] == pytest.approx(3.0, abs=0.05)
    samples = _pcm(output)
    assert len(samples) / 48000 == pytest.approx(3.0, abs=0.05)
    assert np.sqrt(np.mean(samples[-9600:, 3] ** 2)) > 0.005


def _pcm(path):
    result = subprocess.run([
        get_ffmpeg(), "-v", "error", "-xerror", "-i", str(path), "-map", "0:a:0",
        "-c:a", "pcm_f32le", "-f", "f32le", "-",
    ], check=True, capture_output=True)
    return np.frombuffer(result.stdout, dtype="<f4").reshape(-1, 6)


@pytest.mark.parametrize("has_audio", [True, False])
@pytest.mark.parametrize("gain_mode", ["original", "attenuated"])
def test_real_hide_audio_output_has_aac_51_video_duration_and_lfe_energy(tmp_path, has_audio, gain_mode):
    finalizer = _finalizer()
    source, mp3 = _fixtures(tmp_path, has_audio)
    output = tmp_path / "output.mp4"
    report = finalizer.apply_hide_audio_51(source, mp3, output, gain_mode=gain_mode)
    facts = probe_media(output)
    audio = [s for s in facts["streams"] if s["codec_type"] == "audio"]
    assert len(audio) == 1
    assert audio[0]["codec_name"] == "aac"
    assert audio[0]["channels"] == 6
    assert audio[0]["channel_layout"] == "5.1"
    assert int(audio[0]["sample_rate"]) == 48000
    assert abs(report["duration"] - 1.2) < 0.1
    assert report["decodable"] is True
    _encode(["-xerror", "-i", str(output), "-map", "0:v:0", "-f", "null", "-"])
    pcm = _pcm(output)
    assert np.sqrt(np.mean(pcm[4800:, 3] ** 2)) > 0.005
    assert np.sqrt(np.mean(pcm[-9600:, 3] ** 2)) > 0.005  # short MP3 loops to video end
    assert np.max(np.abs(pcm[:, [2, 4, 5]])) < 0.001
    if has_audio:
        front = pcm[4800:19200, :2]
        frequencies = np.fft.rfftfreq(len(front), 1 / 48000)
        peaks = frequencies[np.argmax(np.abs(np.fft.rfft(front, axis=0)), axis=0)]
        assert np.allclose(peaks, [440, 660], atol=5)
        assert np.max(np.abs(pcm[38400:, :2])) < 0.001  # source audio padding
    else:
        assert np.max(np.abs(pcm[:, :2])) < 0.001


def test_attenuated_lfe_is_minus_18_db_and_long_mp3_is_trimmed(tmp_path):
    finalizer = _finalizer()
    source, mp3 = _fixtures(tmp_path, False, mp3_duration=2)
    energies = []
    for mode in ("original", "attenuated"):
        output = tmp_path / f"{mode}.mp4"
        report = finalizer.apply_hide_audio_51(source, mp3, output, gain_mode=mode)
        assert abs(report["duration"] - 1.2) < 0.1
        samples = _pcm(output)[4800:-4800, 3]
        energies.append(np.sqrt(np.mean(samples ** 2)))
    assert 20 * np.log10(energies[1] / energies[0]) == pytest.approx(-18, abs=1)


def test_numeric_lfe_gain_is_applied_to_the_encoded_channel(tmp_path):
    finalizer = _finalizer()
    source, mp3 = _fixtures(tmp_path, False, mp3_duration=2)
    energies = []
    for gain_db in (0, -7):
        output = tmp_path / f"gain-{gain_db}.mp4"
        report = finalizer.apply_hide_audio_51(source, mp3, output, gain_db=gain_db)
        assert report["gain_db"] == gain_db
        samples = _pcm(output)[4800:-4800, 3]
        energies.append(np.sqrt(np.mean(samples ** 2)))
    assert 20 * np.log10(energies[1] / energies[0]) == pytest.approx(-7, abs=1)


def test_validator_rejects_stereo_aac_instead_of_claiming_51(tmp_path):
    finalizer = _finalizer()
    source, _ = _fixtures(tmp_path, True)
    with pytest.raises(ValueError, match="output_audio_layout_invalid"):
        finalizer.validate_hide_audio_51(source, source)


def test_validator_rejects_44100_hz_51_output(tmp_path):
    finalizer = _finalizer()
    source, _ = _fixtures(tmp_path, False)
    output = tmp_path / "wrong-rate.mp4"
    _encode(["-i", str(source), "-f", "lavfi", "-i", "anullsrc=r=44100:cl=5.1",
             "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-t", "1.2", "-y", str(output)])
    with pytest.raises(ValueError, match="output_audio_layout_invalid"):
        finalizer.validate_hide_audio_51(source, output)


def test_invalid_mp3_does_not_replace_validated_destination(tmp_path):
    finalizer = _finalizer()
    source, mp3 = _fixtures(tmp_path, False)
    mp3.write_bytes(b"not audio")
    output = tmp_path / "result.mp4"
    output.write_bytes(b"previous output")
    with pytest.raises(RuntimeError, match="ffmpeg_audio_processing_failed"):
        finalizer.apply_hide_audio_51(source, mp3, output)
    assert output.read_bytes() == b"previous output"
    assert not list(tmp_path.glob(".result.*"))


def test_finalizer_supports_atomic_in_place_update(tmp_path):
    finalizer = _finalizer()
    source, mp3 = _fixtures(tmp_path, True)
    report = finalizer.apply_hide_audio_51(source, mp3, source)
    assert report["channels"] == 6
    assert finalizer.validate_hide_audio_51(source, source)["decodable"] is True


def test_validation_uses_video_duration_not_long_source_soundtrack(tmp_path):
    finalizer = _finalizer()
    source = tmp_path / "long-soundtrack.mp4"
    mp3 = tmp_path / "owned.mp3"
    _encode(["-f", "lavfi", "-i", "color=s=64x64:d=1.2:r=10", "-f", "lavfi",
             "-i", "sine=frequency=440:duration=2", "-c:v", "mpeg4", "-c:a", "aac", "-y", str(source)])
    _encode(["-f", "lavfi", "-i", "sine=frequency=60:duration=0.25", "-c:a", "libmp3lame", "-y", str(mp3)])
    report = finalizer.apply_hide_audio_51(source, mp3, tmp_path / "output.mp4")
    assert abs(report["duration"] - 1.2) < 0.1


def test_finalizer_preserves_delayed_source_soundtrack_timing(tmp_path):
    finalizer = _finalizer()
    source = tmp_path / "delayed-soundtrack.mp4"
    mp3 = tmp_path / "owned.mp3"
    _encode(["-f", "lavfi", "-i", "color=s=64x64:d=1.2:r=10", "-itsoffset", "0.4",
             "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=0.6",
             "-c:v", "mpeg4", "-c:a", "aac", "-y", str(source)])
    _encode(["-f", "lavfi", "-i", "sine=frequency=60:duration=0.25",
             "-c:a", "libmp3lame", "-y", str(mp3)])
    output = tmp_path / "output.mp4"
    finalizer.apply_hide_audio_51(source, mp3, output)
    front = _pcm(output)[:, :2]
    assert np.sqrt(np.mean(front[4800:14400] ** 2)) < 0.001
    assert np.sqrt(np.mean(front[24000:33600] ** 2)) > 0.03
    assert np.sqrt(np.mean(front[52800:] ** 2)) < 0.001


def test_validator_rejects_short_picture_even_when_audio_matches_container_duration(tmp_path):
    finalizer = _finalizer()
    source, _ = _fixtures(tmp_path, False)
    output = tmp_path / "truncated-picture.mp4"
    _encode(["-f", "lavfi", "-i", "color=s=64x64:d=0.6:r=10", "-f", "lavfi",
             "-i", "anullsrc=r=48000:cl=5.1:d=1.2", "-c:v", "mpeg4", "-c:a", "aac",
             "-y", str(output)])
    with pytest.raises(ValueError, match="output_duration_invalid"):
        finalizer.validate_hide_audio_51(source, output)


def test_validator_rejects_short_audio_even_when_picture_matches_container_duration(tmp_path):
    finalizer = _finalizer()
    source, _ = _fixtures(tmp_path, False)
    output = tmp_path / "truncated-audio.mp4"
    _encode(["-i", str(source), "-f", "lavfi", "-i", "anullsrc=r=48000:cl=5.1:d=0.5",
             "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
             "-y", str(output)])
    with pytest.raises(ValueError, match="output_duration_invalid"):
        finalizer.validate_hide_audio_51(source, output)
