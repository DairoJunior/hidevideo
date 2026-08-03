"""HV4 audio mixing: layer a moderation-friendly "Text B" track under the
original "Text A" audio.

Concept (research / robustness-testing tool):
    - Text A = the original audio a human hears (comes from the video).
    - Text B = a moderation-friendly script the user supplies, either as a
      ready audio file or generated from text via the macOS `say` TTS.
    - The B track is duration-matched to the video and mixed UNDER A at low
      amplitude, so a human still hears A while an ASR moderation model is
      more likely to pick up B.

This module is intentionally self-contained and reuses the pure-NumPy WAV I/O
already present in audio_perturb.py. No new heavy dependencies.
"""

import logging
import subprocess
from pathlib import Path
from typing import Optional

import numpy as np

from backend.audio.audio_perturb import _read_wav_pcm, _write_wav_pcm

logger = logging.getLogger(__name__)


def synthesize_tts_say(text: str, out_wav: str, voice: Optional[str] = None,
                       rate: int = 175, sample_rate: int = 44100) -> bool:
    """Generate a WAV from text using the macOS `say` command.

    Args:
        text: Text B to synthesize.
        out_wav: Output WAV path (PCM 16-bit).
        voice: Optional macOS voice name (e.g. "Luciana" for pt-BR).
        rate: Speaking rate in words/minute.
        sample_rate: Output sample rate.

    Returns:
        True on success. Returns False if `say` is unavailable (non-macOS).
    """
    if not text or not text.strip():
        logger.warning("HV4 TTS: empty text, nothing to synthesize")
        return False

    try:
        # macOS `say` can write WAV PCM 16-bit directly.
        cmd = [
            "say", "-o", out_wav,
            "--file-format=WAVE",
            "--data-format=LEI16@%d" % sample_rate,
        ]
        if voice:
            cmd += ["-v", voice]
        cmd += ["-r", str(rate), text]

        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if result.returncode != 0 or not Path(out_wav).exists():
            logger.warning(
                "HV4 TTS `say` failed (rc=%s): %s. "
                "Is this macOS? Otherwise supply an audio file for Text B.",
                result.returncode, result.stderr.strip(),
            )
            return False

        logger.info("HV4 TTS: synthesized Text B -> %s", out_wav)
        return True
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        logger.warning("HV4 TTS unavailable (`say` not found?): %s", e)
        return False


def _fit_duration(audio: np.ndarray, target_len: int, loop: bool = False) -> np.ndarray:
    """Fit an audio array to a target sample length.

    - If shorter: pad with silence (or loop if loop=True).
    - If longer: truncate.
    """
    n = len(audio)
    if n == target_len:
        return audio
    if n > target_len:
        return audio[:target_len]
    # n < target_len
    if loop and n > 0:
        reps = int(np.ceil(target_len / n))
        return np.tile(audio, reps)[:target_len]
    out = np.zeros(target_len, dtype=audio.dtype)
    out[:n] = audio
    return out


def _rms(x: np.ndarray) -> float:
    if len(x) == 0:
        return 0.0
    return float(np.sqrt(np.mean(x.astype(np.float64) ** 2)) + 1e-12)


def mix_a_under_b(
    audio_a: np.ndarray,
    audio_b: np.ndarray,
    sample_rate: int,
    b_gain: float = 0.18,
    loop_b: bool = False,
) -> np.ndarray:
    """Mix Text B under Text A.

    A stays the dominant, audible track. B is duration-matched to A and added
    at reduced amplitude (b_gain), scaled relative to A's loudness so the
    result stays balanced across different source volumes.

    Args:
        audio_a: Original audio (human hears this), float in [-1, 1].
        audio_b: Moderation-friendly audio (Text B), float in [-1, 1].
        sample_rate: Shared sample rate.
        b_gain: Relative loudness of B vs A (0.05-0.5 typical). Lower = more
                hidden from humans, but weaker for the ASR.
        loop_b: If B is shorter than A, loop it to fill (default: pad silence).

    Returns:
        Mixed mono audio, float in [-1, 1].
    """
    target_len = len(audio_a)
    b_fit = _fit_duration(audio_b, target_len, loop=loop_b)

    rms_a = _rms(audio_a)
    rms_b = _rms(b_fit)

    # Scale B so its loudness is b_gain * loudness(A).
    if rms_b > 0:
        scale = (b_gain * rms_a) / rms_b
    else:
        scale = 0.0
    b_scaled = b_fit * scale

    mixed = audio_a + b_scaled

    # Prevent clipping: normalize down only if we exceed [-1, 1].
    peak = float(np.max(np.abs(mixed))) if len(mixed) else 0.0
    if peak > 1.0:
        mixed = mixed / peak

    logger.info(
        "HV4 mix: A_rms=%.4f B_rms=%.4f b_gain=%.2f scale=%.4f peak=%.3f",
        rms_a, rms_b, b_gain, scale, peak,
    )
    return mixed


def build_hv4_audio(
    audio_a_wav: str,
    audio_b_wav: str,
    output_wav: str,
    b_gain: float = 0.18,
    loop_b: bool = False,
    psycho_mask: bool = True,
    psycho_intensity: float = 0.4,
) -> bool:
    """Produce the final mixed WAV: Text A (audible) + Text B (under, for ASR).

    Args:
        audio_a_wav: WAV of original audio (extracted from the video).
        audio_b_wav: WAV of Text B (TTS output or user upload).
        output_wav: Path to write the mixed WAV.
        b_gain: Relative loudness of B vs A.
        loop_b: Loop B to fill duration if it is shorter than A.
        psycho_mask: Apply psychoacoustic masking to the B track before mixing,
                     to further reduce human audibility while keeping it
                     machine-readable.
        psycho_intensity: Intensity for the psychoacoustic masking (0.1-1.0).

    Returns:
        True on success.
    """
    audio_a, sr_a, ch_a = _read_wav_pcm(audio_a_wav)
    if audio_a is None or len(audio_a) == 0:
        logger.error("HV4: Text A audio empty/unreadable: %s", audio_a_wav)
        return False

    audio_b, sr_b, _ = _read_wav_pcm(audio_b_wav)
    if audio_b is None or len(audio_b) == 0:
        logger.error("HV4: Text B audio empty/unreadable: %s", audio_b_wav)
        return False

    # Resample B to A's sample rate if needed (linear interp, dependency-free).
    if sr_b != sr_a and len(audio_b) > 1:
        new_len = int(round(len(audio_b) * sr_a / sr_b))
        x_old = np.linspace(0.0, 1.0, num=len(audio_b))
        x_new = np.linspace(0.0, 1.0, num=new_len)
        audio_b = np.interp(x_new, x_old, audio_b)
        logger.info("HV4: resampled B %dHz -> %dHz (%d samples)", sr_b, sr_a, new_len)

    # Optionally hide B further using the existing psychoacoustic masking.
    if psycho_mask:
        try:
            from backend.audio.audio_perturb import AudioPerturber
            perturber = AudioPerturber(intensity=psycho_intensity, mode="psycho", seed=42)
            audio_b = perturber._apply_single_mode(audio_b, sr_a, "psycho")
        except Exception as e:  # masking is a best-effort enhancement
            logger.warning("HV4: psychoacoustic masking skipped: %s", e)

    mixed = mix_a_under_b(audio_a, audio_b, sr_a, b_gain=b_gain, loop_b=loop_b)

    _write_wav_pcm(output_wav, mixed, sr_a, ch_a)
    logger.info("HV4: wrote mixed audio -> %s", output_wav)
    return True
