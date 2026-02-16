"""Audio perturbation for adversarial defense against speech/audio AI models.

Applies imperceptible modifications to audio that disrupt AI analysis:
- High-frequency noise (>14kHz): inaudible to most humans, confuses spectrograms
- Time-domain jitter: micro time-shifts that break phonetic alignment
- Combined mode: both techniques together

Uses only numpy + ffmpeg (subprocess), no additional dependencies.
"""

import logging
import struct
import subprocess
import tempfile
from pathlib import Path
from typing import Tuple

import numpy as np

logger = logging.getLogger(__name__)


class AudioPerturber:
    """Apply imperceptible perturbations to audio tracks."""

    def __init__(
        self,
        intensity: float = 0.5,
        mode: str = "combined",
        seed: int = None,
    ):
        """
        Args:
            intensity: 0.1-1.0, how aggressively to perturb audio.
            mode: "noise" (high-freq), "jitter" (time-domain), "combined" (both).
            seed: Random seed for reproducibility.
        """
        self.intensity = max(0.1, min(1.0, intensity))
        self.mode = mode
        self.rng = np.random.RandomState(seed)

    def perturb_audio_file(self, input_wav: str, output_wav: str) -> bool:
        """Perturb a WAV audio file.

        Args:
            input_wav: Path to input WAV file (PCM 16-bit).
            output_wav: Path to write perturbed WAV file.

        Returns:
            True if perturbation was applied successfully.
        """
        try:
            audio, sample_rate, n_channels = _read_wav_pcm(input_wav)

            if audio is None or len(audio) == 0:
                logger.warning("Audio file is empty or unreadable")
                return False

            logger.info(
                f"Audio perturbation: {len(audio)} samples, "
                f"{sample_rate}Hz, {n_channels}ch, mode={self.mode}"
            )

            if self.mode == "noise":
                perturbed = self._add_high_freq_noise(audio, sample_rate)
            elif self.mode == "jitter":
                perturbed = self._apply_time_jitter(audio, sample_rate)
            else:  # "combined"
                perturbed = self._add_high_freq_noise(audio, sample_rate)
                perturbed = self._apply_time_jitter(perturbed, sample_rate)

            # Ensure no clipping
            perturbed = np.clip(perturbed, -1.0, 1.0)

            _write_wav_pcm(output_wav, perturbed, sample_rate, n_channels)
            logger.info(f"Audio perturbed and saved to {output_wav}")
            return True

        except Exception as e:
            logger.error(f"Audio perturbation failed: {e}")
            return False

    def _add_high_freq_noise(
        self, audio: np.ndarray, sample_rate: int
    ) -> np.ndarray:
        """Add high-frequency noise above 14kHz.

        This frequency range is largely inaudible to adults but appears
        prominently in spectrograms used by AI models.
        """
        result = audio.copy()
        n_samples = len(audio)

        # Generate multiple high-frequency sine tones
        min_freq = 14000  # 14kHz — above most adult hearing
        max_freq = min(20000, sample_rate // 2 - 100)  # Below Nyquist

        if min_freq >= max_freq:
            # Sample rate too low for high-freq noise
            logger.warning(
                f"Sample rate {sample_rate}Hz too low for high-freq noise, "
                "using mid-high range"
            )
            min_freq = max(8000, sample_rate // 4)
            max_freq = sample_rate // 2 - 100

        t = np.arange(n_samples, dtype=np.float64) / sample_rate

        # Mix of 3-5 high-frequency tones with random phases
        n_tones = self.rng.randint(3, 6)
        noise = np.zeros(n_samples, dtype=np.float64)

        for _ in range(n_tones):
            freq = self.rng.uniform(min_freq, max_freq)
            phase = self.rng.uniform(0, 2 * np.pi)
            amplitude = self.rng.uniform(0.3, 1.0)
            noise += amplitude * np.sin(2 * np.pi * freq * t + phase)

        # Add random broadband noise in high-freq range
        broadband = self.rng.randn(n_samples)
        # Simple high-pass: subtract smoothed version
        kernel_size = max(3, sample_rate // min_freq)
        if kernel_size % 2 == 0:
            kernel_size += 1
        kernel = np.ones(kernel_size) / kernel_size
        smoothed = np.convolve(broadband, kernel, mode="same")
        high_passed = broadband - smoothed
        noise += high_passed * 0.5

        # Normalize noise
        noise_max = np.abs(noise).max()
        if noise_max > 0:
            noise = noise / noise_max

        # Scale by intensity (very small amplitude for imperceptibility)
        # At intensity=1.0, noise is about 1% of max amplitude
        # At intensity=0.1, noise is about 0.1% of max amplitude
        scale = self.intensity * 0.01
        result = result + noise * scale

        return result

    def _apply_time_jitter(
        self, audio: np.ndarray, sample_rate: int
    ) -> np.ndarray:
        """Apply micro time-domain shifts to audio segments.

        Shifts small segments by ±1-5ms, which disrupts the precise
        temporal alignment that speech recognition models rely on.
        """
        result = audio.copy()
        n_samples = len(audio)

        # Segment size: ~50ms
        segment_samples = int(sample_rate * 0.05)
        if segment_samples < 10:
            return result

        # Max jitter: 1-5ms depending on intensity
        max_jitter_ms = 1.0 + 4.0 * self.intensity
        max_jitter_samples = int(sample_rate * max_jitter_ms / 1000)
        max_jitter_samples = max(1, min(max_jitter_samples, segment_samples // 4))

        n_segments = n_samples // segment_samples

        for seg_idx in range(n_segments):
            # Only jitter some segments (proportional to intensity)
            if self.rng.random() > self.intensity * 0.7:
                continue

            start = seg_idx * segment_samples
            end = min(start + segment_samples, n_samples)

            jitter = self.rng.randint(-max_jitter_samples, max_jitter_samples + 1)
            if jitter == 0:
                continue

            src_start = max(0, start + jitter)
            src_end = min(n_samples, end + jitter)
            dst_start = max(0, start - jitter) if jitter < 0 else start
            dst_end = min(n_samples, end - jitter) if jitter > 0 else end

            length = min(src_end - src_start, dst_end - dst_start)
            if length <= 0:
                continue

            # Crossfade to avoid clicks
            fade_len = min(length // 4, max_jitter_samples * 2, 64)
            if fade_len < 2:
                result[dst_start:dst_start + length] = audio[src_start:src_start + length]
            else:
                shifted = audio[src_start:src_start + length].copy()
                original = result[dst_start:dst_start + length].copy()

                # Fade in/out
                fade_in = np.linspace(0, 1, fade_len)
                fade_out = np.linspace(1, 0, fade_len)

                shifted[:fade_len] = (
                    shifted[:fade_len] * fade_in + original[:fade_len] * fade_out
                )
                shifted[-fade_len:] = (
                    shifted[-fade_len:] * fade_out + original[-fade_len:] * fade_in
                )

                result[dst_start:dst_start + length] = shifted

        return result


def _read_wav_pcm(wav_path: str) -> Tuple[np.ndarray, int, int]:
    """Read a WAV file as float64 mono array.

    Returns:
        (audio_float64, sample_rate, original_n_channels)
    """
    with open(wav_path, "rb") as f:
        # Read RIFF header
        riff = f.read(4)
        if riff != b"RIFF":
            raise ValueError(f"Not a WAV file: {wav_path}")

        f.read(4)  # file size
        wave = f.read(4)
        if wave != b"WAVE":
            raise ValueError(f"Not a WAVE file: {wav_path}")

        # Find fmt chunk
        sample_rate = 44100
        n_channels = 1
        bits_per_sample = 16

        while True:
            chunk_id = f.read(4)
            if len(chunk_id) < 4:
                break

            chunk_size = struct.unpack("<I", f.read(4))[0]

            if chunk_id == b"fmt ":
                audio_format = struct.unpack("<H", f.read(2))[0]
                n_channels = struct.unpack("<H", f.read(2))[0]
                sample_rate = struct.unpack("<I", f.read(4))[0]
                f.read(4)  # byte rate
                f.read(2)  # block align
                bits_per_sample = struct.unpack("<H", f.read(2))[0]
                # Skip any extra fmt bytes
                remaining = chunk_size - 16
                if remaining > 0:
                    f.read(remaining)

            elif chunk_id == b"data":
                raw_data = f.read(chunk_size)
                break
            else:
                f.read(chunk_size)

        if not raw_data:
            return None, sample_rate, n_channels

        # Convert to numpy
        if bits_per_sample == 16:
            samples = np.frombuffer(raw_data, dtype=np.int16)
            audio = samples.astype(np.float64) / 32768.0
        elif bits_per_sample == 32:
            samples = np.frombuffer(raw_data, dtype=np.int32)
            audio = samples.astype(np.float64) / 2147483648.0
        else:
            # 8-bit unsigned
            samples = np.frombuffer(raw_data, dtype=np.uint8)
            audio = (samples.astype(np.float64) - 128.0) / 128.0

        # Convert to mono for processing
        if n_channels > 1:
            audio = audio.reshape(-1, n_channels).mean(axis=1)

        return audio, sample_rate, n_channels


def _write_wav_pcm(
    wav_path: str,
    audio: np.ndarray,
    sample_rate: int,
    n_channels: int,
) -> None:
    """Write a float64 mono array to WAV PCM 16-bit.

    If original was stereo, duplicates mono to both channels.
    """
    # Convert back to int16
    audio_int16 = (np.clip(audio, -1.0, 1.0) * 32767).astype(np.int16)

    # If original was multi-channel, duplicate to all channels
    if n_channels > 1:
        audio_int16 = np.column_stack([audio_int16] * n_channels).flatten()

    raw_data = audio_int16.tobytes()
    bits_per_sample = 16
    byte_rate = sample_rate * n_channels * (bits_per_sample // 8)
    block_align = n_channels * (bits_per_sample // 8)

    with open(wav_path, "wb") as f:
        # RIFF header
        data_size = len(raw_data)
        file_size = 36 + data_size

        f.write(b"RIFF")
        f.write(struct.pack("<I", file_size))
        f.write(b"WAVE")

        # fmt chunk
        f.write(b"fmt ")
        f.write(struct.pack("<I", 16))  # chunk size
        f.write(struct.pack("<H", 1))  # PCM format
        f.write(struct.pack("<H", n_channels))
        f.write(struct.pack("<I", sample_rate))
        f.write(struct.pack("<I", byte_rate))
        f.write(struct.pack("<H", block_align))
        f.write(struct.pack("<H", bits_per_sample))

        # data chunk
        f.write(b"data")
        f.write(struct.pack("<I", data_size))
        f.write(raw_data)
