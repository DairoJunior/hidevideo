"""Targeted adversarial attack against the Whisper ASR model (HV4 core).

Research / robustness-testing tool. Given original audio (Text A) and a target
transcription (Text B), it optimizes a small, near-inaudible perturbation delta
so that Whisper transcribes Text B while a human still hears Text A.

This is the Carlini & Wagner (2018) style targeted audio attack, adapted to the
OpenAI Whisper architecture:

    1. Build the log-mel spectrogram of (audio + delta) IN PYTORCH so gradients
       flow back to the waveform.
    2. Teacher-force the target token sequence (Text B) through the decoder and
       compute cross-entropy loss.
    3. Backprop to delta, take a signed/normalized gradient step (PGD), and
       clamp delta to an L-infinity epsilon budget to keep it quiet.
    4. Repeat until Whisper decodes Text B (or max iterations).

Requires `openai-whisper` and torch. CPU works (slow-ish); MPS is avoided for
the mel/STFT which uses ops with limited MPS support.
"""

import logging
import re
import unicodedata
from typing import Callable, List, Optional

import numpy as np
import torch
import torch.nn.functional as F

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000


def normalize_transcript(text: str) -> str:
    """Normalize an ASR transcript for a conservative exact-target check."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    without_marks = "".join(
        char for char in decomposed if not unicodedata.combining(char)
    )
    words_only = re.sub(r"[^\w\s]", " ", without_marks.casefold())
    return " ".join(words_only.split())


def target_match(transcript: str, target: str) -> bool:
    """Return True only when the complete normalized transcript matches target."""
    normalized_target = normalize_transcript(target)
    return bool(normalized_target) and normalize_transcript(transcript) == normalized_target


def perturbation_metrics(original: np.ndarray, adversarial: np.ndarray) -> dict:
    """Measure perturbation magnitude without producing NaN/Inf values."""
    original = np.asarray(original, dtype=np.float64)
    adversarial = np.asarray(adversarial, dtype=np.float64)
    if original.shape != adversarial.shape:
        raise ValueError("original and adversarial audio must have the same shape")

    delta = adversarial - original
    rms_original = float(np.sqrt(np.mean(original ** 2))) if original.size else 0.0
    rms_delta = float(np.sqrt(np.mean(delta ** 2))) if delta.size else 0.0
    snr_db = 20.0 * np.log10((rms_original + 1e-12) / (rms_delta + 1e-12))
    linf = float(np.max(np.abs(delta))) if delta.size else 0.0
    return {"snr_db": round(float(snr_db), 1), "linf": round(linf, 6)}


def _build_target_tokens(tokenizer, text: str) -> List[int]:
    """Build the decoder target sequence: SOT sequence + text tokens + EOT."""
    sot = list(tokenizer.sot_sequence_including_notimestamps)
    body = tokenizer.encode(" " + text.strip())
    return sot + body + [tokenizer.eot]


def run_asr_attack(
    audio: np.ndarray,
    target_text: str,
    model,
    tokenizer,
    epsilon: float = 0.02,
    steps: int = 200,
    lr: float = 0.002,
    language: str = "pt",
    progress_callback: Optional[Callable[[int, int, float], None]] = None,
    device: str = "cpu",
) -> np.ndarray:
    """Optimize an adversarial perturbation so Whisper transcribes target_text.

    Args:
        audio: Original mono waveform, float32 in [-1, 1] at 16kHz (Text A).
        target_text: Desired transcription (Text B).
        model: Loaded whisper model (whisper.load_model(...)).
        tokenizer: whisper tokenizer for the language.
        epsilon: L-infinity budget for the perturbation (0.01-0.05 typical).
                 Smaller = less audible, harder to succeed.
        steps: Max optimization iterations.
        lr: Step size for the PGD updates.
        language: Language hint (used to build the tokenizer target).
        progress_callback: Optional fn(step, total, loss) for progress.
        device: "cpu" recommended (mel STFT ops are unreliable on MPS).

    Returns:
        Perturbed waveform (float32) = clip(audio + delta, -1, 1).
    """
    import whisper.audio as wa

    model = model.to(device).eval()
    for p in model.parameters():
        p.requires_grad_(False)

    x = torch.tensor(audio, dtype=torch.float32, device=device)
    x = torch.clamp(x, -1.0, 1.0)

    # Perturbation we optimize.
    delta = torch.zeros_like(x, requires_grad=True)

    target_ids = _build_target_tokens(tokenizer, target_text)
    target = torch.tensor(target_ids, dtype=torch.long, device=device)

    # Decoder input = target[:-1], labels = target[1:] (teacher forcing).
    dec_input = target[:-1].unsqueeze(0)
    labels = target[1:].unsqueeze(0)

    optimizer = torch.optim.Adam([delta], lr=lr)
    n_mels = model.dims.n_mels

    best_loss = float("inf")
    best_adv = None

    for step in range(steps):
        optimizer.zero_grad()

        adv = torch.clamp(x + delta, -1.0, 1.0)

        # log-mel in torch (gradient flows through). padding=N_SAMPLES pads to
        # 30s as Whisper expects; it also trims if longer.
        mel = wa.log_mel_spectrogram(adv, n_mels, padding=wa.N_SAMPLES)
        # Take the first 30s window (n_audio_ctx*2 frames = 3000).
        mel = mel[:, : wa.N_FRAMES].unsqueeze(0)

        audio_features = model.encoder(mel)
        logits = model.decoder(dec_input, audio_features)

        loss = F.cross_entropy(
            logits.reshape(-1, logits.size(-1)), labels.reshape(-1)
        )

        loss.backward()
        optimizer.step()

        # Project delta back into the L-infinity epsilon ball.
        with torch.no_grad():
            delta.clamp_(-epsilon, epsilon)

        loss_val = float(loss.item())
        if loss_val < best_loss:
            best_loss = loss_val
            best_adv = torch.clamp(x + delta, -1.0, 1.0).detach().cpu().numpy()

        if progress_callback and (step % 5 == 0 or step == steps - 1):
            progress_callback(step + 1, steps, loss_val)

        if step % 20 == 0 or step == steps - 1:
            logger.info("ASR attack step %d/%d loss=%.4f", step + 1, steps, loss_val)

    if best_adv is None:
        best_adv = torch.clamp(x + delta, -1.0, 1.0).detach().cpu().numpy()

    return best_adv.astype(np.float32)


def transcribe(audio: np.ndarray, model, language: str = "pt") -> str:
    """Convenience: transcribe a waveform array (no PATH ffmpeg needed)."""
    result = model.transcribe(audio.astype(np.float32), language=language, fp16=False)
    return result.get("text", "").strip()


WINDOW_SEC = 30


def attack_video_audio(
    video_path: str,
    output_path: str,
    target_text: str,
    model_name: str = "base",
    epsilon: float = 0.01,
    steps: int = 150,
    lr: float = 0.002,
    language: str = "pt",
    progress_callback: Optional[Callable[[float, str], None]] = None,
    verify: bool = False,
    audio_perturb: bool = False,
    audio_mode: str = "combined",
    audio_intensity: float = 0.5,
    audio_seed: int = None,
) -> dict:
    """End-to-end HV4: perturb a video's audio so Whisper transcribes target_text.

    Extracts the audio, attacks it in 30s windows toward target_text, and muxes
    the adversarial audio back onto the original video. Reusable by both the CLI
    and the web pipeline.

    Args:
        video_path: Input video (source of the original "Text A" audio).
        output_path: Where to write the resulting video.
        target_text: Desired ASR transcription ("Text B").
        model_name: Whisper model (tiny|base|small).
        epsilon: L-infinity perturbation budget.
        steps: Optimization steps per 30s window.
        lr: Step size.
        language: Language hint.
        progress_callback: fn(percent, message) for UI progress (0-100).
        verify: If True, re-transcribe and include original/adversarial text.

    Returns:
        Result dict with keys: output_video, target_text, windows, and (if
        verify) original_transcript / adversarial_transcript / snr_db / linf.
    """
    import subprocess
    import tempfile

    import whisper
    from whisper.tokenizer import get_tokenizer
    from backend.core.model_paths import whisper_download_root

    from backend.audio.audio_perturb import AudioPerturber, _read_wav_pcm, _write_wav_pcm
    from backend.audio.asr_target_plan import AudioWindow, evaluate_target, plan_target
    from backend.audio.asr_registry import resolve_asr_readiness
    from backend.audio.asr_adapters import XLSRAdapter
    from backend.core.device import empty_cache
    from backend.core.ffmpeg_path import get_ffmpeg
    from backend.core.video_io import mux_audio_video, get_video_sar

    def _progress(pct, msg):
        if progress_callback:
            progress_callback(pct, msg)

    if model_name != "base":
        raise ValueError("hv4_requires_whisper_base")
    _progress(2, "Carregando Whisper Base local...")
    model = whisper.load_model(
        model_name, device="cpu", download_root=str(whisper_download_root())
    )
    tokenizer = get_tokenizer(
        model.is_multilingual, num_languages=model.num_languages,
        language=language, task="transcribe",
    )

    with tempfile.TemporaryDirectory(prefix="hv4atk_") as tmp:
        a_wav = f"{tmp}/a16.wav"
        _progress(8, "Extracting original audio...")
        r = subprocess.run(
            [get_ffmpeg(), "-i", video_path, "-vn", "-acodec", "pcm_s16le",
             "-ar", str(SAMPLE_RATE), "-ac", "1", "-y", a_wav],
            capture_output=True, text=True, timeout=120,
        )
        if r.returncode != 0:
            raise RuntimeError("Could not extract audio from video (has audio track?)")

        original_audio, sr, _ = _read_wav_pcm(a_wav)
        original_audio = original_audio.astype(np.float32)
        optimizer_audio = original_audio
        transform_evidence = {"enabled": False, "modes": [], "intensity": 0.0, "seed": audio_seed}
        if audio_perturb:
            shared_wav = f"{tmp}/shared16.wav"
            perturber = AudioPerturber(intensity=audio_intensity, mode=audio_mode, seed=audio_seed)
            if not perturber.perturb_audio_file(a_wav, shared_wav):
                raise RuntimeError("hv4_shared_audio_transform_failed")
            optimizer_audio, _, _ = _read_wav_pcm(shared_wav)
            optimizer_audio = optimizer_audio.astype(np.float32)
            transform_evidence = {"enabled": True, "modes": list(perturber.modes), "intensity": float(audio_intensity), "seed": audio_seed}
        total = len(optimizer_audio)
        win = SAMPLE_RATE * WINDOW_SEC
        n_windows = max(1, int(np.ceil(total / win)))
        logger.info("HV4: audio %.1fs -> %d window(s)", total / sr, n_windows)

        windows = []
        for i in range(n_windows):
            start = i * win
            end = min(start + win, total)
            chunk = optimizer_audio[start:end]
            speech_seconds = (len(chunk) / sr) if chunk.size and float(np.sqrt(np.mean(chunk.astype(np.float64) ** 2))) >= 1e-4 else 0.0
            windows.append(AudioWindow(i, start, end, speech_seconds))
        assignments = plan_target(target_text, windows, tokenizer)
        assignment_by_window = {item.window_index: item for item in assignments}
        if not assignments:
            raise RuntimeError("hv4_no_speech_window_for_target")

        adv_full = optimizer_audio.copy()
        for i in range(n_windows):
            start = i * win
            end = min(start + win, total)
            chunk = optimizer_audio[start:end]
            assignment = assignment_by_window.get(i)
            if len(chunk) < SAMPLE_RATE or assignment is None:
                continue

            def _win_cb(step, tot, loss, _i=i):
                base = 10 + (_i / n_windows) * 80
                span = 80 / n_windows
                _progress(base + span * (step / tot),
                          f"Attacking audio window {_i + 1}/{n_windows} (loss={loss:.3f})")

            adv_chunk = run_asr_attack(
                chunk, assignment.target_text, model, tokenizer,
                epsilon=epsilon, steps=steps, lr=lr, language=language,
                progress_callback=_win_cb,
            )
            adv_full[start:end] = adv_chunk[: end - start]

        adv_wav = f"{tmp}/adv16.wav"
        _write_wav_pcm(adv_wav, adv_full, sr, 1)

        result = {
            "output_video": output_path,
            "target_text": target_text,
            "windows": n_windows,
            "target_plan": [{"window_index": item.window_index, "target_text": item.target_text} for item in assignments],
            "epsilon": epsilon,
            "audio_transform": transform_evidence,
        }

        _progress(95, "Muxing adversarial audio onto video...")
        sar = get_video_sar(video_path)
        mux_audio_video(video_path, adv_wav, output_path, sar=sar)

        if verify:
            _progress(97, "Validando o MP4 final com Whisper Base...")
            final_wav = f"{tmp}/final16.wav"
            encoded = subprocess.run(
                [get_ffmpeg(), "-i", output_path, "-vn", "-acodec", "pcm_s16le", "-ar", str(SAMPLE_RATE), "-ac", "1", "-y", final_wav],
                capture_output=True, text=True, timeout=120,
            )
            if encoded.returncode != 0:
                raise RuntimeError("hv4_final_audio_extract_failed")
            final_audio, _, _ = _read_wav_pcm(final_wav)
            final_audio = final_audio.astype(np.float32)
            orig_t = transcribe(original_audio, model, language)
            final_t = transcribe(final_audio, model, language)
            window_transcripts = {}
            for assignment in assignments:
                window = windows[assignment.window_index]
                window_transcripts[assignment.window_index] = transcribe(final_audio[window.start_sample:window.end_sample], model, language)
            evaluation = evaluate_target(assignments, window_transcripts)
            metrics = perturbation_metrics(original_audio[:len(final_audio)], final_audio[:len(original_audio)])
            xlsr_readiness = resolve_asr_readiness("xlsr", language, whisper_download_root().parent)
            result.update({
                "schema_version": 2,
                "original_transcript": orig_t,
                "adversarial_transcript": final_t,
                "target_matched": evaluation.exact,
                "target_similarity": evaluation.similarity,
                "asr_evaluations": {
                    "whisper": {"model": "Whisper Base", "status": "validated", "exact": evaluation.exact, "similarity": evaluation.similarity, "transcript": evaluation.normalized_transcript, "windows": list(evaluation.windows)},
                    "xlsr": {"model": "Wav2Vec2/XLS-R CTC", **xlsr_readiness.public_dict()},
                },
            })
            result.update(metrics)
            if xlsr_readiness.status == "installed":
                model = None
                empty_cache()
                xlsr = XLSRAdapter(whisper_download_root().parent, language)
                try:
                    xlsr_windows = {}
                    for assignment in assignments:
                        window = windows[assignment.window_index]
                        xlsr_windows[assignment.window_index] = xlsr.transcribe(final_audio[window.start_sample:window.end_sample], SAMPLE_RATE)
                    xlsr_evaluation = evaluate_target(assignments, xlsr_windows)
                    result["asr_evaluations"]["xlsr"] = {
                        "model": "Wav2Vec2/XLS-R CTC",
                        "status": "validated",
                        "exact": xlsr_evaluation.exact,
                        "similarity": xlsr_evaluation.similarity,
                        "transcript": xlsr_evaluation.normalized_transcript,
                        "windows": list(xlsr_evaluation.windows),
                    }
                finally:
                    xlsr.close()

    _progress(100, "HV4 complete")
    return result
