#!/usr/bin/env python3
"""HV4 adversarial ASR attack CLI (isolated PoC).

Perturb a video's audio so the Whisper ASR transcribes a chosen Text B, while a
human still hears the original Text A. Research / robustness-testing tool.

The audio is processed in 30-second windows (Whisper's context limit); each
window is attacked toward Text B and the results are concatenated.

Usage:
    python scripts/hv4_attack.py input.mp4 --texto-b "texto aprovado" -o out.mp4
    python scripts/hv4_attack.py input.mp4 --texto-b "..." --model tiny \\
        --epsilon 0.01 --steps 150 -o out.mp4
"""

import argparse
import logging
import subprocess
import sys
import tempfile
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import numpy as np  # noqa: E402

from backend.audio.audio_perturb import _read_wav_pcm, _write_wav_pcm  # noqa: E402
from backend.core.ffmpeg_path import get_ffmpeg  # noqa: E402
from backend.core.video_io import mux_audio_video, get_video_sar  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger("hv4_attack")

WHISPER_SR = 16000
WINDOW_SEC = 30


def _extract_16k_mono(video_path: str, out_wav: str) -> bool:
    r = subprocess.run(
        [get_ffmpeg(), "-i", video_path, "-vn", "-acodec", "pcm_s16le",
         "-ar", str(WHISPER_SR), "-ac", "1", "-y", out_wav],
        capture_output=True, text=True, timeout=120,
    )
    return r.returncode == 0 and Path(out_wav).exists()


def main() -> int:
    parser = argparse.ArgumentParser(description="HV4 adversarial ASR attack.")
    parser.add_argument("video", help="Input video (source of Text A audio).")
    parser.add_argument("--texto-b", dest="texto_b", required=True,
                        help="Target transcription the ASR should output (Text B).")
    parser.add_argument("-o", "--output", default="hv4_attack_output.mp4",
                        help="Output video path.")
    parser.add_argument("--model", default="tiny",
                        help="Whisper model: tiny|base|small (default tiny).")
    parser.add_argument("--epsilon", type=float, default=0.01,
                        help="L-inf perturbation budget (0.005-0.03). Lower=quieter.")
    parser.add_argument("--steps", type=int, default=150,
                        help="Optimization steps per 30s window.")
    parser.add_argument("--lr", type=float, default=0.002, help="Step size.")
    parser.add_argument("--language", default="pt", help="Language hint.")
    parser.add_argument("--verify", action="store_true",
                        help="Re-transcribe the result and print it.")
    args = parser.parse_args()

    if not Path(args.video).exists():
        logger.error("Video not found: %s", args.video)
        return 1

    try:
        import whisper
        from whisper.tokenizer import get_tokenizer
    except ImportError:
        logger.error("whisper not installed. Run: pip install openai-whisper")
        return 1

    from backend.audio.asr_attack import run_asr_attack, transcribe

    logger.info("Loading Whisper '%s' (CPU)...", args.model)
    model = whisper.load_model(args.model, device="cpu")
    tokenizer = get_tokenizer(
        model.is_multilingual, num_languages=model.num_languages,
        language=args.language, task="transcribe",
    )

    with tempfile.TemporaryDirectory(prefix="hv4atk_") as tmp:
        tmp = Path(tmp)
        a_wav = str(tmp / "a16.wav")

        logger.info("Extracting original audio (16kHz mono)...")
        if not _extract_16k_mono(str(args.video), a_wav):
            logger.error("Could not extract audio (does the video have audio?).")
            return 1

        audio, sr, ch = _read_wav_pcm(a_wav)
        audio = audio.astype(np.float32)
        total = len(audio)
        win = WHISPER_SR * WINDOW_SEC
        n_windows = int(np.ceil(total / win))
        logger.info("Audio %.1fs -> %d window(s) of %ds", total / sr, n_windows, WINDOW_SEC)

        adv_full = audio.copy()
        for i in range(n_windows):
            start = i * win
            end = min(start + win, total)
            chunk = audio[start:end]
            if len(chunk) < WHISPER_SR:  # skip <1s tail, not worth attacking
                logger.info("Window %d/%d too short (%.2fs), leaving as-is",
                            i + 1, n_windows, len(chunk) / sr)
                continue
            logger.info("Attacking window %d/%d (%.1fs)...", i + 1, n_windows, len(chunk) / sr)
            adv_chunk = run_asr_attack(
                chunk, args.texto_b, model, tokenizer,
                epsilon=args.epsilon, steps=args.steps, lr=args.lr,
                language=args.language,
            )
            adv_full[start:end] = adv_chunk[: end - start]

        # Write adversarial audio back at 16k, then mux (ffmpeg resamples to AAC).
        adv_wav = str(tmp / "adv16.wav")
        _write_wav_pcm(adv_wav, adv_full, sr, 1)

        if args.verify:
            logger.info("Verifying with ASR...")
            logger.info("ORIGINAL: %s", transcribe(audio, model, args.language))
            logger.info("ADVERSARIAL: %s", transcribe(adv_full, model, args.language))
            d = adv_full - audio
            rms_a = np.sqrt(np.mean(audio ** 2)) + 1e-9
            snr = 20 * np.log10(rms_a / (np.sqrt(np.mean(d ** 2)) + 1e-9))
            logger.info("Perturbation: Linf=%.4f  SNR=%.1fdB (higher=quieter)",
                        float(np.max(np.abs(d))), snr)

        logger.info("Muxing adversarial audio onto video...")
        sar = get_video_sar(str(args.video))
        mux_audio_video(str(args.video), adv_wav, args.output, sar=sar)

    if Path(args.output).exists():
        logger.info("Done. HV4 adversarial output: %s", args.output)
        return 0
    logger.error("Output not produced.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
