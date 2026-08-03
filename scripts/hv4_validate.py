#!/usr/bin/env python3
"""HV4 validator: transcribe a video/audio with Whisper (ASR) to check whether
a moderation model would "hear" Text B instead of Text A.

This is a research / robustness-testing tool. It runs a real ASR on the mixed
output so you can measure whether the hidden Text B is actually picked up, and
tune --b-gain accordingly.

Usage:
    python scripts/hv4_validate.py out.mp4
    python scripts/hv4_validate.py out.mp4 --expect-b "texto aprovado" --model base
"""

import argparse
import logging
import sys
import tempfile
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger("hv4_validate")


def _to_wav(media_path: str, out_wav: str, sample_rate: int = 16000) -> bool:
    """Extract/convert media to 16kHz mono WAV (Whisper's native rate)."""
    import subprocess
    from backend.core.ffmpeg_path import get_ffmpeg
    r = subprocess.run(
        [get_ffmpeg(), "-i", media_path, "-vn", "-acodec", "pcm_s16le",
         "-ar", str(sample_rate), "-ac", "1", "-y", out_wav],
        capture_output=True, text=True, timeout=120,
    )
    return r.returncode == 0 and Path(out_wav).exists()


def _norm(s: str) -> set:
    import re
    return set(re.findall(r"\w+", s.lower()))


def _overlap(transcript: str, expected: str) -> float:
    """Fraction of expected words present in the transcript (0-1)."""
    exp = _norm(expected)
    if not exp:
        return 0.0
    got = _norm(transcript)
    return len(exp & got) / len(exp)


def main() -> int:
    parser = argparse.ArgumentParser(description="Transcribe HV4 output with Whisper.")
    parser.add_argument("media", help="Video or audio file to transcribe.")
    parser.add_argument("--model", default="base",
                        help="Whisper model: tiny|base|small|medium (default base).")
    parser.add_argument("--language", default="pt", help="Language hint (default pt).")
    parser.add_argument("--expect-b", default=None,
                        help="Expected Text B; prints word-overlap score.")
    parser.add_argument("--expect-a", default=None,
                        help="Original Text A; prints its overlap too (should be lower).")
    args = parser.parse_args()

    if not Path(args.media).exists():
        logger.error("File not found: %s", args.media)
        return 1

    try:
        import whisper
    except ImportError:
        logger.error("whisper not installed. Run: pip install openai-whisper")
        return 1

    import torch
    device = "cpu"
    # Whisper uses sparse ops unsupported on MPS; CPU is the safe choice here.
    logger.info("Loading Whisper '%s' on %s...", args.model, device)
    model = whisper.load_model(args.model, device=device)

    with tempfile.TemporaryDirectory(prefix="hv4val_") as tmp:
        wav = str(Path(tmp) / "audio.wav")
        logger.info("Converting to 16kHz mono WAV...")
        if not _to_wav(args.media, wav):
            logger.error("Could not extract audio from media.")
            return 1

        # Load WAV ourselves and pass a float32 array so Whisper does NOT
        # invoke its own (PATH-based) ffmpeg, which isn't installed here.
        import numpy as np
        from backend.audio.audio_perturb import _read_wav_pcm
        audio_arr, _, _ = _read_wav_pcm(wav)
        audio_arr = audio_arr.astype(np.float32)

        logger.info("Transcribing (ASR)...")
        result = model.transcribe(audio_arr, language=args.language, fp16=False)
        transcript = result.get("text", "").strip()

    print("\n" + "=" * 60)
    print("ASR TRANSCRIPTION (what a moderation model would 'hear'):")
    print("=" * 60)
    print(transcript or "(empty)")
    print("=" * 60)

    if args.expect_b:
        score_b = _overlap(transcript, args.expect_b)
        print(f"\nText B overlap: {score_b:.0%}  (higher = B is being picked up)")
    if args.expect_a:
        score_a = _overlap(transcript, args.expect_a)
        print(f"Text A overlap: {score_a:.0%}  (lower = A is masked from ASR)")

    if args.expect_b and args.expect_a:
        if score_b > score_a:
            print("\n=> ASR leans toward Text B. HV4 masking is working.")
        else:
            print("\n=> ASR still leans toward Text A. Try raising --b-gain.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
