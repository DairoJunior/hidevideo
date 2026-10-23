"""Audio perturbation for adversarial defense against speech/audio AI models.

Applies imperceptible modifications to audio that disrupt AI analysis:
- High-frequency noise (>14kHz): inaudible to most humans, confuses spectrograms
- Time-domain jitter: micro time-shifts that break phonetic alignment
- Psychoacoustic masking: noise hidden below perceptual thresholds
- Pitch micro-shifting: subtle pitch changes that break ASR features
- Formant perturbation: disrupts speaker ID by perturbing vocal resonances
- Spectral notch injection: narrow-band IIR artifacts invisible to humans
- Room impulse response spoofing: synthetic reverb confuses authenticity models
- Phase randomization: small content-aware spectral phase offsets
- Non-uniform quantization: mu-law companding with intensity-controlled precision
- Psychoacoustic dithering: low-level triangular, noise-shaped dither
- Combined: noise + jitter together
- All: every technique in sequence

Uses only numpy (no scipy, librosa, or torchaudio).
"""

import logging
import struct
import tempfile
from pathlib import Path
from typing import List, Tuple

import numpy as np

from backend.audio.transform_registry import normalize_audio_modes

logger = logging.getLogger(__name__)

# Valid perturbation modes
VALID_MODES = {
    "noise", "jitter", "combined",
    "psycho", "pitch", "formant", "notch", "room",
    "phase", "quantize", "dither",
    "all",
}

# Order for "all" mode: signal-level first, then spectral, then spatial
_ALL_MODE_CHAIN = [
    "_apply_pitch_micro_shift",
    "_apply_time_jitter",
    "_add_high_freq_noise",
    "_apply_psychoacoustic_masking",
    "_apply_formant_perturbation",
    "_apply_spectral_notch_injection",
    "_apply_room_impulse_response",
    "_apply_phase_randomization",
    "_apply_non_uniform_quantization",
    "_apply_psychoacoustic_dither",
]

# Map mode name → method name (for multi-mode dispatch)
_MODE_DISPATCH = {
    "noise": "_add_high_freq_noise",
    "jitter": "_apply_time_jitter",
    "psycho": "_apply_psychoacoustic_masking",
    "pitch": "_apply_pitch_micro_shift",
    "formant": "_apply_formant_perturbation",
    "notch": "_apply_spectral_notch_injection",
    "room": "_apply_room_impulse_response",
    "phase": "_apply_phase_randomization",
    "quantize": "_apply_non_uniform_quantization",
    "dither": "_apply_psychoacoustic_dither",
}


def _normalize_mode_list(modes: List[str]) -> List[str]:
    """Expand aggregate modes and remove duplicate transforms in stable order."""
    return list(normalize_audio_modes(modes))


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
            mode: Single mode name, comma-separated list (e.g. "noise,pitch,formant"),
                  or "all" / "combined".
            seed: Random seed for reproducibility.
        """
        self.intensity = max(0.1, min(1.0, intensity))

        # Parse comma-separated modes into list
        if isinstance(mode, str) and "," in mode:
            self.modes = [m.strip() for m in mode.split(",") if m.strip()]
        else:
            self.modes = [mode]

        # Validate each mode, remove invalid ones
        invalid = [m for m in self.modes if m not in VALID_MODES]
        if invalid:
            logger.warning(f"Unknown audio mode(s) {invalid}, skipping")
        self.modes = [m for m in self.modes if m in VALID_MODES]
        if not self.modes:
            logger.warning("No valid audio modes, falling back to 'combined'")
            self.modes = ["combined"]
        self.modes = _normalize_mode_list(self.modes)

        # Backward compat: self.mode = single string
        self.mode = self.modes[0] if len(self.modes) == 1 else "multi"
        self.rng = np.random.RandomState(seed)
        self.last_report = {
            "status": "pending",
            "modes": list(self.modes),
            "intensity": self.intensity,
        }

    def perturb_audio_file(self, input_wav: str, output_wav: str) -> bool:
        """Perturb a WAV audio file.

        Args:
            input_wav: Path to input WAV file (PCM 16-bit).
            output_wav: Path to write perturbed WAV file.

        Returns:
            True if perturbation was applied successfully.
        """
        target = Path(output_wav)
        temporary = None
        current_mode = None
        report = {
            "status": "pending",
            "modes": list(self.modes),
            "intensity": self.intensity,
            "transforms": [],
        }
        self.last_report = report
        try:
            audio, sample_rate, n_channels = _read_wav_pcm(input_wav)

            if audio is None or len(audio) == 0:
                logger.warning("Audio file is empty or unreadable")
                report.update(status="not_applied", reason="empty_input")
                return False

            input_rms = float(np.sqrt(np.mean(np.square(audio, dtype=np.float64))))
            input_peak = float(np.max(np.abs(audio)))
            report.update(
                sample_rate=int(sample_rate),
                channels=int(n_channels),
                sample_count=int(np.size(audio)),
                input_rms=input_rms,
                input_peak=input_peak,
            )
            if input_rms <= 1.0 / 32768.0:
                report.update(status="not_applied", reason="silent_input")
                return False

            modes_str = ",".join(self.modes)
            logger.info(
                f"Audio perturbation: {len(audio)} samples, "
                f"{sample_rate}Hz, {n_channels}ch, modes=[{modes_str}]"
            )

            perturbed = audio.copy()

            for mode in self.modes:
                current_mode = mode
                before = perturbed.copy()
                perturbed = self._apply_single_mode(
                    perturbed, sample_rate, mode
                )
                if perturbed.shape != audio.shape or not np.isfinite(perturbed).all():
                    raise ValueError("audio_transform_invalid_output")
                report["transforms"].append({
                    "mode": mode,
                    "status": "applied",
                    "max_abs_delta": float(np.max(np.abs(perturbed - before))),
                })

            if np.array_equal(perturbed, audio):
                report.update(status="failed", reason="no_measurable_effect")
                return False

            output_rms = float(np.sqrt(np.mean(np.square(perturbed, dtype=np.float64))))
            if not np.isfinite(output_rms) or output_rms <= 0:
                raise ValueError("audio_transform_invalid_output")
            perturbed *= input_rms / output_rms
            output_peak = float(np.max(np.abs(perturbed)))
            if output_peak > 0.98:
                perturbed *= 0.98 / output_peak

            normalized_rms = float(np.sqrt(np.mean(np.square(perturbed, dtype=np.float64))))
            normalized_peak = float(np.max(np.abs(perturbed)))
            rms_ratio = normalized_rms / input_rms
            if not 0.95 <= rms_ratio <= 1.05:
                raise ValueError("audio_level_out_of_range")

            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                prefix=f".{target.stem}.", suffix=".wav",
                dir=target.parent, delete=False,
            ) as handle:
                temporary = Path(handle.name)
            _write_wav_pcm(str(temporary), perturbed, sample_rate, n_channels)
            delivered, delivered_rate, delivered_channels = _read_wav_pcm(str(temporary))
            if (
                delivered is None
                or delivered.shape != audio.shape
                or delivered_rate != sample_rate
                or delivered_channels != n_channels
            ):
                raise ValueError("audio_output_validation_failed")
            delta = delivered - audio
            changed = np.abs(delta) >= (1.0 / 32768.0)
            changed_ratio = float(np.count_nonzero(changed) / changed.size)
            if changed_ratio == 0:
                report.update(status="failed", reason="no_measurable_effect")
                return False
            delivered_rms = float(np.sqrt(np.mean(np.square(delivered, dtype=np.float64))))
            delivered_peak = float(np.max(np.abs(delivered)))
            delivered_ratio = delivered_rms / input_rms
            if delivered_peak > 0.9801 or not 0.95 <= delivered_ratio <= 1.05:
                raise ValueError("audio_output_level_out_of_range")
            temporary.replace(target)
            temporary = None
            report.update(
                status="applied",
                changed_sample_ratio=changed_ratio,
                delta_rms=float(np.sqrt(np.mean(np.square(delta, dtype=np.float64)))),
                output_rms=delivered_rms,
                output_peak=delivered_peak,
                rms_ratio=delivered_ratio,
                normalization={
                    "target_peak": 0.98,
                    "pre_encode_rms": normalized_rms,
                    "pre_encode_peak": normalized_peak,
                },
            )
            logger.info(f"Audio perturbed and saved to {output_wav}")
            return True

        except Exception as e:
            logger.error(f"Audio perturbation failed: {e}")
            report.update(
                status="failed",
                reason="transform_failed" if current_mode else "processing_failed",
                error=str(e),
            )
            return False
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def _apply_single_mode(
        self, audio: np.ndarray, sample_rate: int, mode: str
    ) -> np.ndarray:
        """Apply a single perturbation mode, returning modified audio."""
        if mode == "combined":
            # Legacy mode: noise + jitter together
            audio = self._add_high_freq_noise(audio, sample_rate)
            audio = self._apply_time_jitter(audio, sample_rate)
            return audio

        if mode == "all":
            # Direct legacy use of the aggregate name still executes the full
            # chain, but a failed transform must fail the requested operation.
            for method_name in _ALL_MODE_CHAIN:
                method = getattr(self, method_name)
                audio = method(audio, sample_rate)
                logger.debug(f"Audio '{method_name}' applied")
            return audio

        # Individual mode via dispatch table
        method_name = _MODE_DISPATCH.get(mode)
        if method_name:
            method = getattr(self, method_name)
            audio = method(audio, sample_rate)
            logger.debug(f"Audio mode '{mode}' applied")
        else:
            raise ValueError(f"No dispatch for audio mode '{mode}'")

        return audio

    # ── Existing methods ──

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
            # Sample rate too low for high-freq noise — use upper quarter of spectrum
            logger.warning(
                f"Sample rate {sample_rate}Hz too low for high-freq noise, "
                "using mid-high range"
            )
            nyquist = sample_rate // 2
            max_freq = max(nyquist - 100, nyquist // 2)
            min_freq = max(nyquist // 2, 500)
            if min_freq >= max_freq:
                # Extremely low sample rate — use whatever range we can
                min_freq = max(100, nyquist // 4)
                max_freq = max(min_freq + 100, nyquist - 50)
            if min_freq >= max_freq:
                logger.warning(f"Sample rate {sample_rate}Hz too low for any HF noise, skipping")
                return result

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
        scale = self.intensity * 0.01
        result = result + noise * scale

        return result

    def _apply_time_jitter(
        self, audio: np.ndarray, sample_rate: int
    ) -> np.ndarray:
        """Apply micro time-domain shifts to audio segments.

        Shifts small segments by +/-1-5ms, which disrupts the precise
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

    # ── New methods ──

    def _apply_phase_randomization(
        self, audio: np.ndarray, sample_rate: int
    ) -> np.ndarray:
        """Apply subtle, block-wise spectral phase offsets.

        Magnitudes are preserved. Hann overlap-add keeps frame boundaries
        continuous so the transform does not introduce clicks or change the
        number of samples.
        """
        n_samples = len(audio)
        if n_samples < 64:
            return audio.copy()

        preferred = 1024 if sample_rate >= 32000 else 512
        frame_size = min(preferred, 1 << int(np.floor(np.log2(n_samples))))
        if frame_size < 64:
            return audio.copy()
        hop_size = frame_size // 2
        left_pad = frame_size // 2
        padded = np.pad(audio, (left_pad, left_pad + frame_size), mode="reflect")
        window = np.hanning(frame_size)
        accumulated = np.zeros_like(padded, dtype=np.float64)
        weights = np.zeros_like(padded, dtype=np.float64)
        max_phase = np.deg2rad(0.75 + 5.25 * self.intensity)

        for start in range(0, len(padded) - frame_size + 1, hop_size):
            frame = padded[start:start + frame_size] * window
            spectrum = np.fft.rfft(frame)
            offsets = self.rng.normal(0.0, max_phase, len(spectrum))
            if len(offsets) > 4:
                offsets = np.convolve(offsets, np.ones(5) / 5.0, mode="same")
            offsets[0] = 0.0
            if frame_size % 2 == 0:
                offsets[-1] = 0.0
            shifted = np.fft.irfft(
                np.abs(spectrum) * np.exp(1j * (np.angle(spectrum) + offsets)),
                n=frame_size,
            )
            accumulated[start:start + frame_size] += shifted * window
            weights[start:start + frame_size] += window * window

        valid = weights > 1e-10
        accumulated[valid] /= weights[valid]
        accumulated[~valid] = padded[~valid]
        return accumulated[left_pad:left_pad + n_samples]

    def _apply_non_uniform_quantization(
        self, audio: np.ndarray, sample_rate: int
    ) -> np.ndarray:
        """Quantize in a mu-law companded domain, preserving quiet detail."""
        del sample_rate  # The companding curve is sample-rate independent.
        clipped = np.clip(audio, -1.0, 1.0)
        mu = 63.0 + 192.0 * self.intensity
        compressed = np.sign(clipped) * np.log1p(mu * np.abs(clipped)) / np.log1p(mu)
        bits = int(round(15.0 - 5.0 * self.intensity))
        bits = max(9, min(15, bits))
        levels = float((1 << bits) - 1)
        quantized = np.round((compressed + 1.0) * 0.5 * levels) / levels
        quantized = quantized * 2.0 - 1.0
        result = np.sign(quantized) * np.expm1(
            np.abs(quantized) * np.log1p(mu)
        ) / mu
        result[clipped == 0.0] = 0.0
        return result

    def _apply_psychoacoustic_dither(
        self, audio: np.ndarray, sample_rate: int
    ) -> np.ndarray:
        """Add triangular dither shaped toward less sensitive frequencies."""
        n_samples = len(audio)
        if n_samples < 2:
            return audio.copy()

        triangular = self.rng.random(n_samples) - self.rng.random(n_samples)
        shaped = triangular.copy()
        shaped[1:] -= 0.85 * triangular[:-1]

        envelope_window = min(
            n_samples, max(8, min(256, sample_rate // 200))
        )
        envelope = np.convolve(
            np.abs(audio), np.ones(envelope_window) / envelope_window, mode="same"
        )
        peak = float(envelope.max())
        if peak > 0:
            envelope /= peak
        masking = 0.2 + 0.8 * np.sqrt(envelope)
        lsb_scale = (0.6 + 2.4 * self.intensity) / 32768.0
        return audio + shaped * masking * lsb_scale

    def _apply_psychoacoustic_masking(
        self, audio: np.ndarray, sample_rate: int
    ) -> np.ndarray:
        """Add noise below psychoacoustic masking thresholds.

        Uses a simplified psychoacoustic model:
        1. Compute FFT of windowed segments
        2. Compute spectral power density
        3. Estimate masking thresholds per frequency bin
        4. Inject noise just below masking thresholds

        The noise is imperceptible because it falls below what the human
        auditory system can detect in the presence of the masker signal.
        """
        result = audio.copy()
        n_samples = len(audio)

        # Window size: power of 2 for FFT (~23ms at 44.1kHz)
        window_size = 2048 if sample_rate > 32000 else 1024
        hop_size = window_size // 2

        # Hann window for smooth analysis
        window = 0.5 * (1 - np.cos(2 * np.pi * np.arange(window_size) / window_size))

        n_windows = max(1, (n_samples - window_size) // hop_size + 1)

        for w in range(n_windows):
            start = w * hop_size
            end = start + window_size
            if end > n_samples:
                break

            segment = audio[start:end] * window

            # FFT
            spectrum = np.fft.rfft(segment)
            power = np.abs(spectrum) ** 2
            power_db = 10 * np.log10(power + 1e-10)

            # Masking threshold: power_db minus offset
            # Higher intensity = smaller offset = more noise allowed
            masking_offset = 30.0 - 20.0 * self.intensity  # 10-30 dB below
            threshold_db = power_db - masking_offset

            # Generate noise spectrum below threshold
            noise_power_db = threshold_db - 6  # 6dB safety margin
            noise_magnitude = np.sqrt(np.maximum(10 ** (noise_power_db / 10), 0))
            noise_phase = self.rng.uniform(0, 2 * np.pi, len(spectrum))
            noise_spectrum = noise_magnitude * np.exp(1j * noise_phase)

            # Convert back to time domain
            noise_segment = np.fft.irfft(noise_spectrum, n=window_size)

            # Overlap-add
            result[start:end] += noise_segment * window * 0.5

        return result

    def _apply_pitch_micro_shift(
        self, audio: np.ndarray, sample_rate: int
    ) -> np.ndarray:
        """Apply subtle pitch shifts (+/-5-20 cents) to short segments.

        Uses linear interpolation resampling to shift pitch.
        Destroys Mel-spectrogram features that ASR models rely on
        while being nearly imperceptible to human listeners.
        """
        result = audio.copy()
        n_samples = len(audio)

        # Segment size: ~100ms
        segment_samples = int(sample_rate * 0.1)
        if segment_samples < 64:
            return result

        # Pitch shift range: 5-20 cents based on intensity
        max_cents = 5.0 + 15.0 * self.intensity

        n_segments = n_samples // segment_samples

        for seg_idx in range(n_segments):
            # Randomly decide whether to shift this segment
            if self.rng.random() > 0.6 * self.intensity + 0.2:
                continue

            start = seg_idx * segment_samples
            end = min(start + segment_samples, n_samples)
            length = end - start

            # Random shift in cents
            cents = self.rng.uniform(-max_cents, max_cents)
            if abs(cents) < 1.0:
                continue

            # Convert cents to resampling ratio
            ratio = 2.0 ** (cents / 1200.0)

            new_length = int(length * ratio)
            if new_length < 2 or new_length > length * 2:
                continue

            segment = result[start:end]

            # Linear interpolation resampling
            old_indices = np.arange(length)
            new_indices = np.linspace(0, length - 1, new_length)
            resampled = np.interp(new_indices, old_indices, segment)

            # Take center portion to match original length
            if len(resampled) >= length:
                offset = (len(resampled) - length) // 2
                shifted = resampled[offset:offset + length]
            else:
                shifted = np.zeros(length)
                offset = (length - len(resampled)) // 2
                shifted[offset:offset + len(resampled)] = resampled
                shifted[:offset] = segment[:offset]
                end_off = offset + len(resampled)
                if end_off < length:
                    shifted[end_off:] = segment[end_off:]

            # Crossfade at boundaries
            fade = min(8, length // 4)
            if fade > 1:
                fade_in = np.linspace(0, 1, fade)
                fade_out = np.linspace(1, 0, fade)
                shifted[:fade] = shifted[:fade] * fade_in + segment[:fade] * fade_out
                shifted[-fade:] = shifted[-fade:] * fade_out + segment[-fade:] * fade_in

            result[start:start + length] = shifted[:length]

        return result

    def _apply_formant_perturbation(
        self, audio: np.ndarray, sample_rate: int
    ) -> np.ndarray:
        """Perturb vocal formant frequencies to confuse speaker ID.

        1. Detect formants via LPC (autocorrelation method)
        2. Identify F1-F4 frequencies
        3. Apply narrow-band perturbations around each formant

        This disrupts the spectral envelope that speaker recognition
        and voice identification models use as features.
        """
        result = audio.copy()
        n_samples = len(audio)

        # LPC order (rule of thumb: 2 + sample_rate/1000)
        lpc_order = min(16, 2 + sample_rate // 1000)

        # Process in voiced segments (~30ms frames)
        frame_size = int(sample_rate * 0.030)
        if frame_size < 64:
            return result
        hop = frame_size // 2

        # Perturbation amount: 20-100 Hz shift per formant
        max_shift_hz = 20.0 + 80.0 * self.intensity

        n_frames = (n_samples - frame_size) // hop + 1

        for f_idx in range(n_frames):
            start = f_idx * hop
            end = start + frame_size
            if end > n_samples:
                break

            segment = audio[start:end]

            # Check if segment has enough energy (voiced speech)
            energy = np.sum(segment ** 2) / frame_size
            if energy < 1e-6:
                continue

            # LPC via autocorrelation (Levinson-Durbin)
            formant_freqs = self._estimate_formants_lpc(
                segment, sample_rate, lpc_order
            )

            if not formant_freqs:
                continue

            # Apply narrow-band perturbation around each formant
            seg_result = result[start:end].copy()
            t = np.arange(frame_size, dtype=np.float64) / sample_rate

            for formant_freq in formant_freqs[:4]:  # F1-F4
                if formant_freq < 100 or formant_freq > sample_rate / 2:
                    continue

                # Random frequency shift for this formant
                shift = self.rng.uniform(-max_shift_hz, max_shift_hz)

                # Generate narrow-band perturbation tone
                amp = self.intensity * 0.005 * np.sqrt(energy)
                noise = amp * np.sin(
                    2 * np.pi * (formant_freq + shift) * t
                    + self.rng.uniform(0, 2 * np.pi)
                )

                seg_result += noise

            # Crossfade
            fade = min(8, frame_size // 8)
            if fade > 1:
                fin = np.linspace(0, 1, fade)
                fout = np.linspace(1, 0, fade)
                seg_result[:fade] = (
                    seg_result[:fade] * fin + result[start:start + fade] * fout
                )
                seg_result[-fade:] = (
                    seg_result[-fade:] * fout + result[end - fade:end] * fin
                )

            result[start:end] = seg_result

        return result

    def _estimate_formants_lpc(
        self,
        segment: np.ndarray,
        sample_rate: int,
        order: int,
    ) -> List[float]:
        """Estimate formant frequencies using LPC autocorrelation method."""
        # Pre-emphasis
        emphasized = np.append(segment[0], segment[1:] - 0.97 * segment[:-1])

        # Hamming window
        windowed = emphasized * np.hamming(len(emphasized))

        # Autocorrelation
        n = len(windowed)
        autocorr = np.correlate(windowed, windowed, mode='full')
        autocorr = autocorr[n - 1:n + order]

        if autocorr[0] == 0:
            return []

        # Levinson-Durbin recursion
        try:
            lpc_coeffs = self._levinson_durbin(autocorr, order)
        except Exception:
            return []

        # Find roots of LPC polynomial
        roots = np.roots(np.concatenate(([1], -lpc_coeffs)))

        # Keep roots inside unit circle with positive imaginary part
        roots = roots[np.imag(roots) > 0]
        roots = roots[np.abs(roots) < 1.0]

        if len(roots) == 0:
            return []

        # Convert to frequencies
        angles = np.angle(roots)
        freqs = sorted(angles * sample_rate / (2 * np.pi))

        # Filter to speech formant range (200-5000 Hz)
        formants = [f for f in freqs if 200 < f < 5000]

        return formants

    def _levinson_durbin(self, autocorr: np.ndarray, order: int) -> np.ndarray:
        """Levinson-Durbin recursion for LPC coefficients."""
        a = np.zeros(order)
        e = autocorr[0]

        for i in range(order):
            if e == 0:
                break

            # Compute reflection coefficient
            if i == 0:
                k = autocorr[1] / e
            else:
                acc = autocorr[i + 1]
                for j in range(i):
                    acc += a[j] * autocorr[i - j]
                k = acc / e

            # Update coefficients
            a_new = np.zeros(order)
            a_new[i] = k
            for j in range(i):
                a_new[j] = a[j] - k * a[i - 1 - j]
            a = a_new
            e = e * (1 - k * k)

        return a[:order]

    def _apply_spectral_notch_injection(
        self, audio: np.ndarray, sample_rate: int
    ) -> np.ndarray:
        """Add ultra-narrow notch filters at specific frequencies.

        Creates artifacts in spectrograms that AI reads but are
        imperceptible to humans. Uses second-order IIR notch filters
        implemented as direct form II transposed.
        """
        result = audio.copy()

        # Number of notches: 3-8 based on intensity
        n_notches = 3 + int(5 * self.intensity)

        # Frequency range for notches (1-8 kHz, where AI features live)
        min_freq = 1000
        max_freq = min(8000, sample_rate // 2 - 500)

        if min_freq >= max_freq:
            return result

        for _ in range(n_notches):
            # Random notch frequency
            notch_freq = self.rng.uniform(min_freq, max_freq)

            # Very narrow Q factor (high Q = narrow notch)
            q_factor = 30.0 + 70.0 * self.intensity

            # Notch depth: partial notch for subtlety
            depth = 0.3 + 0.5 * self.intensity

            # Design IIR notch filter coefficients
            w0 = 2 * np.pi * notch_freq / sample_rate
            # Bandwidth = notch_freq / Q; pole radius = 1 - π * BW / fs
            bw = notch_freq / q_factor
            r = 1.0 - (np.pi * bw / sample_rate) * depth
            r = max(0.5, min(r, 0.9999))

            # Feed-forward (zeros on unit circle)
            b0 = 1.0
            b1 = -2.0 * np.cos(w0)
            b2 = 1.0

            # Feedback (poles inside unit circle)
            a1 = -2.0 * r * np.cos(w0)
            a2 = r * r

            # Apply IIR filter (direct form II transposed)
            filtered = self._apply_iir_filter(
                result, [b0, b1, b2], [1.0, a1, a2]
            )

            # Blend: partial notch rather than full
            blend = depth * 0.5
            result = result * (1.0 - blend) + filtered * blend

        return result

    def _apply_iir_filter(
        self, x: np.ndarray, b: list, a: list
    ) -> np.ndarray:
        """Apply IIR filter using direct form II transposed (numpy only)."""
        n = len(x)
        y = np.zeros(n)
        b0, b1, b2 = b
        a1, a2 = a[1], a[2]
        d1 = 0.0
        d2 = 0.0

        for i in range(n):
            y[i] = b0 * x[i] + d1
            d1 = b1 * x[i] - a1 * y[i] + d2
            d2 = b2 * x[i] - a2 * y[i]

        return y

    def _apply_room_impulse_response(
        self, audio: np.ndarray, sample_rate: int
    ) -> np.ndarray:
        """Apply synthetic room reverb via convolution with a generated IR.

        Generates a synthetic room impulse response (RIR) that simulates
        a small room. Confuses audio authenticity/deepfake detection models
        that analyze reverb characteristics.
        """
        n_samples = len(audio)

        # RT60 (reverb time): 0.1-0.5s based on intensity
        rt60 = 0.1 + 0.4 * self.intensity
        ir_length = int(sample_rate * rt60)
        ir_length = max(64, min(ir_length, sample_rate))  # Cap at 1 second

        # Build IR: exponentially decaying noise with early reflections
        t = np.arange(ir_length, dtype=np.float64) / sample_rate

        # Decay envelope: 60dB decay over RT60
        decay = np.exp(-6.908 * t / rt60)

        # Random noise modulated by decay
        ir = self.rng.randn(ir_length) * decay

        # Add early reflections (3-7 discrete reflections)
        n_reflections = 3 + int(4 * self.intensity)
        for _ in range(n_reflections):
            delay_ms = self.rng.uniform(5, 50)
            delay_samples = int(sample_rate * delay_ms / 1000)
            if delay_samples < ir_length:
                amplitude = self.rng.uniform(0.2, 0.6)
                ir[delay_samples] += amplitude

        # Direct sound
        ir[0] = 1.0

        # Normalize IR
        ir_max = np.abs(ir).max()
        if ir_max > 0:
            ir = ir / ir_max

        # FFT-based convolution for speed
        conv_length = n_samples + ir_length - 1
        fft_length = 1
        while fft_length < conv_length:
            fft_length *= 2

        audio_fft = np.fft.rfft(audio, n=fft_length)
        ir_fft = np.fft.rfft(ir, n=fft_length)
        convolved = np.fft.irfft(audio_fft * ir_fft, n=fft_length)

        # Trim to original length
        convolved = convolved[:n_samples]

        # Mix: wet/dry ratio based on intensity (subtle: 5-20% wet)
        wet_ratio = 0.05 + 0.15 * self.intensity
        result = audio * (1.0 - wet_ratio) + convolved * wet_ratio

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
        raw_data = None

        while True:
            chunk_id = f.read(4)
            if len(chunk_id) < 4:
                break

            size_bytes = f.read(4)
            if len(size_bytes) < 4:
                break
            chunk_size = struct.unpack("<I", size_bytes)[0]

            if chunk_id == b"fmt ":
                if chunk_size < 16:
                    # Malformed fmt chunk — skip it
                    f.read(chunk_size)
                    continue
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

        # Validate sample_rate
        if sample_rate <= 0:
            logger.warning(f"Invalid sample_rate={sample_rate} in WAV, defaulting to 44100")
            sample_rate = 44100

        # Convert to numpy
        bytes_per_sample = bits_per_sample // 8
        if bits_per_sample == 16:
            # Trim to aligned length
            aligned_len = len(raw_data) - (len(raw_data) % 2)
            samples = np.frombuffer(raw_data[:aligned_len], dtype=np.int16)
            audio = samples.astype(np.float64) / 32768.0
        elif bits_per_sample == 32:
            aligned_len = len(raw_data) - (len(raw_data) % 4)
            samples = np.frombuffer(raw_data[:aligned_len], dtype=np.int32)
            audio = samples.astype(np.float64) / 2147483648.0
        else:
            # 8-bit unsigned
            samples = np.frombuffer(raw_data, dtype=np.uint8)
            audio = (samples.astype(np.float64) - 128.0) / 128.0

        # Convert to mono for processing
        if n_channels > 1:
            # Trim samples to be divisible by n_channels
            trim = len(audio) - (len(audio) % n_channels)
            audio = audio[:trim].reshape(-1, n_channels).mean(axis=1)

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
