#!/usr/bin/env python3
"""HV4 proof-of-concept CLI (isolated — does not touch the main pipeline).

Layer a moderation-friendly "Text B" track under a video's original "Text A"
audio, so a human still hears A while an ASR moderation model is more likely
to transcribe B. Research / robustness-testing tool.

Usage:
    # Generate Text B from text (macOS `say` TTS):
    python scripts/hv4_poc.py input.mp4 --texto-b "texto aprovado" -o out.mp4

    # Or provide a ready audio file for Text B:
    python scripts/hv4_poc.py input.mp4 --audio-b b.wav -o out.mp4

Tuning:
    --b-gain 0.18        relative loudness of B vs A (lower = more hidden)
    --loop-b             loop B to fill if shorter than the video
    --voice Luciana      macOS voice for TTS (pt-BR: Luciana)
    --no-psycho          disable psychoacoustic masking of B
"""

import argparse
import logging
import sys
import tempfile
from pathlib import Path

# Make the project root importable when run directly.
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.audio.hv4_mix import build_hv4_audio, synthesize_tts_say
from backend.core.video_io import extract_audio_wav, mux_audio_video, get_video_sar

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("hv4_poc")


def main() -> int:
    parser = argparse.ArgumentParser(description="HV4 proof-of-concept: mix Text B under Text A.")
    parser.add_argument("video", help="Input video file (source of Text A audio).")
    parser.add_argument("-o", "--output", default="hv4_output.mp4", help="Output video path.")

    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--texto-b", dest="texto_b", help="Text B to synthesize via macOS `say`.")
    src.add_argument("--audio-b", dest="audio_b", help="Ready WAV audio file for Text B.")

    parser.add_argument("--b-gain", type=float, default=0.18,
                        help="Relative loudness of B vs A (default 0.18).")
    parser.add_argument("--loop-b", action="store_true",
                        help="Loop B to fill duration if shorter than the video.")
    parser.add_argument("--voice", default=None,
                        help="macOS TTS voice (e.g. Luciana for pt-BR).")
    parser.add_argument("--rate", type=int, default=175, help="TTS speaking rate (wpm).")
    parser.add_argument("--no-psycho", dest="psycho", action="store_false",
                        help="Disable psychoacoustic masking of the B track.")
    parser.add_argument("--psycho-intensity", type=float, default=0.4,
                        help="Psychoacoustic masking intensity 0.1-1.0 (default 0.4).")
    args = parser.parse_args()

    video_path = Path(args.video)
    if not video_path.exists():
        logger.error("Video not found: %s", video_path)
        return 1

    with tempfile.TemporaryDirectory(prefix="hv4_") as tmp:
        tmp = Path(tmp)
        audio_a_wav = str(tmp / "audio_a.wav")
        audio_b_wav = str(tmp / "audio_b.wav")
        mixed_wav = str(tmp / "mixed.wav")

        # 1) Extract Text A audio from the video.
        logger.info("Step 1/4: extracting original audio (Text A) from video...")
        if not extract_audio_wav(str(video_path), audio_a_wav):
            logger.error("Could not extract audio from video (does it have an audio track?).")
            return 1

        # 2) Obtain Text B audio (TTS or provided file).
        if args.texto_b:
            logger.info("Step 2/4: synthesizing Text B via TTS...")
            ok = synthesize_tts_say(
                args.texto_b, audio_b_wav, voice=args.voice, rate=args.rate,
            )
            if not ok:
                logger.error(
                    "TTS failed. On non-macOS systems, pass --audio-b <file> instead."
                )
                return 1
        else:
            b_src = Path(args.audio_b)
            if not b_src.exists():
                logger.error("Text B audio not found: %s", b_src)
                return 1
            logger.info("Step 2/4: using provided Text B audio: %s", b_src)
            # Normalize to WAV PCM via the same extractor path (handles non-WAV too).
            if b_src.suffix.lower() == ".wav":
                audio_b_wav = str(b_src)
            else:
                from backend.core.ffmpeg_path import get_ffmpeg
                import subprocess
                conv = subprocess.run(
                    [get_ffmpeg(), "-i", str(b_src), "-acodec", "pcm_s16le",
                     "-ar", "44100", "-ac", "1", "-y", audio_b_wav],
                    capture_output=True, text=True, timeout=120,
                )
                if conv.returncode != 0 or not Path(audio_b_wav).exists():
                    logger.error("Could not convert Text B audio to WAV: %s", conv.stderr.strip())
                    return 1

        # 3) Mix B under A.
        logger.info("Step 3/4: mixing Text B under Text A...")
        if not build_hv4_audio(
            audio_a_wav, audio_b_wav, mixed_wav,
            b_gain=args.b_gain, loop_b=args.loop_b,
            psycho_mask=args.psycho, psycho_intensity=args.psycho_intensity,
        ):
            logger.error("Audio mixing failed.")
            return 1

        # 4) Mux mixed audio back onto the original video.
        logger.info("Step 4/4: muxing mixed audio back onto the video...")
        sar = get_video_sar(str(video_path))
        result = mux_audio_video(str(video_path), mixed_wav, args.output, sar=sar)

    if Path(args.output).exists():
        logger.info("Done. HV4 output written to: %s", args.output)
        logger.info("A human hears Text A; an ASR is nudged toward Text B (validate manually).")
        return 0

    logger.error("Output not produced.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
