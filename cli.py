#!/usr/bin/env python3
"""
Hide Ads — CLI Mode

Processa vídeos diretamente sem browser/FastAPI.

Uso:
    python cli.py --input video.mp4 --output resultado.mp4
    python cli.py -i video.mp4 -o resultado.mp4 --compression-robust --hash-attack --embedding-diversity
    python cli.py -i video.mp4 -o resultado.mp4 --hide-mode hide_video_2 --lsb-intensity 80
    python cli.py --input-dir videos/ --output-dir resultados/ --compression-robust
"""

import argparse
import json
import logging
import shutil
import sys
import time
from pathlib import Path

# Ensure backend is importable
sys.path.insert(0, str(Path(__file__).parent))

# Lazy imports — deferred to avoid requiring torch/numpy just for --help
_backend_imported = False
job_manager = None
run_pipeline = None
JobManagerSink = None
SUPPORTED_FORMATS = {".mp4", ".avi", ".mov", ".mkv"}  # fallback for arg parsing


def _import_backend():
    """Import backend modules (requires torch, numpy, etc.)."""
    global _backend_imported, job_manager, run_pipeline, JobManagerSink, SUPPORTED_FORMATS
    if _backend_imported:
        return
    from backend.config import SUPPORTED_FORMATS as _sf
    from backend.core.job_manager import job_manager as _jm, JobManagerSink as _jms
    from engine.pipeline.orchestrator import run_pipeline as _rp
    SUPPORTED_FORMATS = _sf
    job_manager = _jm
    JobManagerSink = _jms
    run_pipeline = _rp
    _backend_imported = True


def parse_args():
    parser = argparse.ArgumentParser(
        description="Hide Ads — Processamento adversarial de vídeo via CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Exemplos:
  python cli.py -i video.mp4 -o out.mp4
  python cli.py -i video.mp4 -o out.mp4 --eps 8 --compression-robust --hash-attack
  python cli.py -i video.mp4 -o out.mp4 --hide-mode hide_video_2
  python cli.py --input-dir videos/ --output-dir results/ --compression-robust
        """,
    )

    # Input/Output
    io_group = parser.add_argument_group("Input/Output")
    io_group.add_argument("--input", "-i", help="Vídeo de entrada")
    io_group.add_argument("--output", "-o", help="Vídeo de saída")
    io_group.add_argument("--input-dir", help="Diretório com vídeos (modo batch)")
    io_group.add_argument("--output-dir", help="Diretório de saída (modo batch)")

    # Mode
    mode_group = parser.add_argument_group("Modo")
    mode_group.add_argument(
        "--hide-mode",
        default="hide_video_1",
        choices=["hide_video_1", "hide_video_2", "hide_video_3", "hide_video_4"],
        help="Modo de processamento (default: hide_video_1). "
        "hide_video_3 = ataque OCR + áudio; "
        "hide_video_4 = laboratório ASR local (somente áudio)",
    )

    # HV1 settings
    hv1_group = parser.add_argument_group("Hide Video 1 — Perturbação Adversarial")
    hv1_group.add_argument(
        "--target-model",
        default="both",
        choices=["yolo", "clip", "both"],
        help="Modelo alvo (default: both)",
    )
    hv1_group.add_argument(
        "--method", default="pgd", choices=["fgsm", "pgd"], help="Método de ataque"
    )
    hv1_group.add_argument(
        "--quality",
        default="standard",
        choices=["preview", "fast", "standard", "high", "vps_cpu"],
        help="Preset de qualidade (default: standard)",
    )
    hv1_group.add_argument(
        "--eps",
        type=int,
        default=4,
        help="Epsilon em /255 (default: 4, recomendado: 4-12)",
    )
    hv1_group.add_argument(
        "--clip-target",
        default="an empty room",
        help='Texto alvo CLIP (default: "an empty room")',
    )
    hv1_group.add_argument(
        "--yolo-mode",
        default="suppress",
        choices=["suppress", "misclassify"],
        help="Modo YOLO",
    )
    hv1_group.add_argument("--lambda-yolo", type=float, default=0.5, help="Peso YOLO")
    hv1_group.add_argument("--lambda-clip", type=float, default=0.5, help="Peso CLIP")
    hv1_group.add_argument(
        "--batch-size", type=int, default=8, help="Tamanho do batch (default: 8)"
    )

    # HV3 settings (OCR + Audio)
    hv3_group = parser.add_argument_group("Hide Video 3 — OCR + Áudio")
    hv3_group.add_argument(
        "--lambda-ocr",
        type=float,
        default=1.0,
        help="Peso do ataque OCR em HV3 (default: 1.0)",
    )
    hv3_group.add_argument(
        "--ocr-feature-weight",
        type=float,
        default=0.5,
        help="Balanço logits vs. features no OCR (default: 0.5)",
    )

    # HV4 settings (local ASR robustness lab)
    hv4_group = parser.add_argument_group("Hide Video 4 — Laboratório ASR local")
    hv4_group.add_argument(
        "--hv4-target-text",
        default="",
        help="Texto B desejado na transcrição do ASR local",
    )
    hv4_group.add_argument(
        "--hv4-language", default="pt", help="Idioma ASR em código ISO de 2 letras"
    )
    hv4_group.add_argument(
        "--hv4-model",
        default="tiny",
        choices=["tiny", "base", "small"],
        help="Modelo Whisper local (default: tiny)",
    )
    hv4_group.add_argument(
        "--hv4-epsilon",
        type=float,
        default=0.01,
        help="Limite L-infinito da perturbação, entre 0.003 e 0.05",
    )
    hv4_group.add_argument(
        "--hv4-steps",
        type=int,
        default=150,
        help="Passos de otimização por janela, entre 20 e 500",
    )

    # UAP
    uap_group = parser.add_argument_group("UAP — Universal Adversarial Perturbation")
    uap_group.add_argument("--uap-mode", action="store_true", help="Ativar modo UAP")
    uap_group.add_argument(
        "--uap-sample-size", type=int, default=15, help="Frames para amostra UAP"
    )
    uap_group.add_argument(
        "--uap-epochs", type=int, default=5, help="Épocas UAP"
    )

    # Ensemble
    ensemble_group = parser.add_argument_group("Ensemble")
    ensemble_group.add_argument(
        "--ensemble", action="store_true", help="Ativar ensemble de modelos"
    )
    ensemble_group.add_argument(
        "--ensemble-models",
        nargs="+",
        default=["yolov8n", "ViT-B/32", "resnet50"],
        help="Modelos para ensemble",
    )

    # Robustness
    rob_group = parser.add_argument_group("Robustez")
    rob_group.add_argument(
        "--compression-robust",
        action="store_true",
        help="Perturbações resistentes a compressão JPEG/H.264",
    )
    rob_group.add_argument(
        "--hash-attack",
        action="store_true",
        help="Maximizar divergência de hash perceptual (pHash/dHash)",
    )
    rob_group.add_argument(
        "--lambda-hash", type=float, default=0.3, help="Peso do hash attack"
    )
    rob_group.add_argument(
        "--embedding-diversity",
        action="store_true",
        help="Maximizar distância de embedding (anti-clustering)",
    )
    rob_group.add_argument(
        "--lambda-diversity", type=float, default=0.3, help="Peso da diversidade"
    )

    # Audio
    audio_group = parser.add_argument_group("Áudio")
    audio_group.add_argument(
        "--audio-perturb", action="store_true", help="Perturbar áudio"
    )
    audio_group.add_argument(
        "--audio-intensity", type=float, default=0.5, help="Intensidade áudio (0-1)"
    )
    audio_group.add_argument(
        "--audio-mode",
        default="combined",
        choices=["noise", "jitter", "combined"],
        help="Modo de perturbação de áudio",
    )

    # HV2 settings
    hv2_group = parser.add_argument_group("Hide Video 2 — LSB Steganography")
    hv2_group.add_argument(
        "--lsb-mode", default="cloak", choices=["cloak", "embed"], help="Modo LSB"
    )
    hv2_group.add_argument(
        "--lsb-intensity",
        type=int,
        default=80,
        help="Intensidade LSB em %% (0-100, default: 80)",
    )
    hv2_group.add_argument(
        "--lsb-bits", type=int, default=1, choices=[1, 2, 3], help="Bits LSB a afetar"
    )

    # Output options
    out_group = parser.add_argument_group("Opções de saída")
    out_group.add_argument("--save-json", help="Salvar resultados em arquivo JSON")
    out_group.add_argument(
        "--quiet", "-q", action="store_true", help="Modo silencioso"
    )
    out_group.add_argument(
        "--verbose", "-v", action="store_true", help="Logs detalhados"
    )

    args = parser.parse_args()

    if args.hide_mode == "hide_video_4":
        if not args.hv4_target_text.strip():
            parser.error("--hv4-target-text é obrigatório com hide_video_4")
        if not 0.003 <= args.hv4_epsilon <= 0.05:
            parser.error("--hv4-epsilon deve estar entre 0.003 e 0.05")
        if not 20 <= args.hv4_steps <= 500:
            parser.error("--hv4-steps deve estar entre 20 e 500")
        if len(args.hv4_language) != 2 or not args.hv4_language.isalpha():
            parser.error("--hv4-language deve ter duas letras")

    # Validate input args
    if args.input_dir:
        if not args.output_dir:
            parser.error("--output-dir é obrigatório com --input-dir")
    elif not args.input or not args.output:
        parser.error("--input e --output são obrigatórios (ou use --input-dir + --output-dir)")

    return args


def build_config(args) -> dict:
    """Convert CLI args to pipeline config dict."""
    config = {
        "hide_mode": args.hide_mode,
        "target_model": args.target_model,
        "method": args.method,
        "quality": args.quality,
        "eps": args.eps / 255,
        "clip_target_text": args.clip_target,
        "yolo_mode": args.yolo_mode,
        "lambda_yolo": args.lambda_yolo,
        "lambda_clip": args.lambda_clip,
        "batch_size": args.batch_size,
        # HV3 (OCR + Audio) — orchestrator forces OCR-only config for this mode
        "lambda_ocr": args.lambda_ocr,
        "ocr_feature_weight": args.ocr_feature_weight,
        # HV4 (local ASR robustness lab)
        "hv4_target_text": args.hv4_target_text,
        "hv4_language": args.hv4_language,
        "hv4_model": args.hv4_model,
        "hv4_epsilon": args.hv4_epsilon,
        "hv4_steps": args.hv4_steps,
        # UAP
        "uap_mode": args.uap_mode,
        "uap_sample_size": args.uap_sample_size,
        "uap_epochs": args.uap_epochs,
        # Ensemble
        "ensemble_enabled": args.ensemble,
        "ensemble_models": args.ensemble_models,
        # Robustness
        "compression_robust": args.compression_robust,
        "hash_attack": args.hash_attack,
        "lambda_hash": args.lambda_hash,
        "embedding_diversity": args.embedding_diversity,
        "lambda_diversity": args.lambda_diversity,
        # Audio
        "audio_perturb": args.audio_perturb,
        "audio_intensity": args.audio_intensity,
        "audio_mode": args.audio_mode,
        # HV2
        "lsb_mode": args.lsb_mode,
        "lsb_intensity": args.lsb_intensity / 100,
        "lsb_affect_bits": args.lsb_bits,
    }
    return config


class ProgressBar:
    """Terminal progress bar with stage info."""

    def __init__(self, quiet=False):
        self.quiet = quiet
        self.start_time = time.time()
        self.last_percent = -1

    def update(self, percent, message=""):
        if self.quiet:
            return
        percent = min(100, max(0, percent))
        if int(percent) == self.last_percent and percent < 100:
            return
        self.last_percent = int(percent)

        bar_width = 30
        filled = int(bar_width * percent / 100)
        bar = "\u2588" * filled + "\u2591" * (bar_width - filled)

        elapsed = time.time() - self.start_time
        elapsed_str = f"{int(elapsed // 60)}:{int(elapsed % 60):02d}"

        line = f"\r  [{bar}] {percent:5.1f}% | {elapsed_str} | {message}"
        # Pad to clear previous longer messages
        sys.stdout.write(f"{line:<100}")
        sys.stdout.flush()

        if percent >= 100:
            sys.stdout.write("\n")
            sys.stdout.flush()


def process_single(input_path, output_path, config, quiet=False):
    """Process a single video through the pipeline.

    Args:
        input_path: Path to input video.
        output_path: Path for output video.
        config: Pipeline config dict.
        quiet: Suppress terminal output.

    Returns:
        Results dict from pipeline, or None on failure.
    """
    _import_backend()
    input_path = Path(input_path).resolve()
    output_path = Path(output_path).resolve()

    # Validate input
    if not input_path.exists():
        print(f"  ERRO: Arquivo não encontrado: {input_path}")
        return None

    if input_path.suffix.lower() not in SUPPORTED_FORMATS:
        print(f"  ERRO: Formato não suportado: {input_path.suffix}")
        print(f"  Formatos suportados: {', '.join(SUPPORTED_FORMATS)}")
        return None

    # Ensure output directory exists
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Create job via job_manager (pipeline uses it internally)
    job = job_manager.create_job(video_id="cli", config=config)
    job_manager.mark_processing(job.job_id)

    progress_bar = ProgressBar(quiet=quiet)

    try:
        results = run_pipeline(
            job=job,
            video_path=str(input_path),
            progress_callback=lambda pct, msg: progress_bar.update(pct, msg),
            progress_sink=JobManagerSink(),
        )

        # Copy output from job dir to desired path
        pipeline_output = Path(results.get("output_video", job.output_video_path))
        if pipeline_output.exists():
            shutil.copy2(str(pipeline_output), str(output_path))
        else:
            print(f"  AVISO: Output do pipeline não encontrado em {pipeline_output}")
            return None

        return results

    except Exception as e:
        progress_bar.update(0, f"ERRO: {e}")
        print(f"\n  ERRO: {e}")
        if not quiet:
            logging.exception("Pipeline failed")
        return None

    finally:
        # Clean up job directory
        try:
            if job.job_dir.exists():
                shutil.rmtree(str(job.job_dir), ignore_errors=True)
        except Exception:
            pass


def print_summary(results, output_path, quiet=False):
    """Print results summary to terminal."""
    if quiet or not results:
        return

    hide_mode = results.get("hide_mode", "hide_video_1")
    mode_label = {
        "hide_video_1": "Hide Video 1 — Adversarial Perturbation",
        "hide_video_2": "Hide Video 2 — LSB Steganography",
        "hide_video_3": "Hide Video 3 — OCR + Áudio",
        "hide_video_4": "Hide Video 4 — Laboratório ASR Local",
    }.get(hide_mode, hide_mode)

    video_info = results.get("video_info", {})
    orig_summary = results.get("original", {}).get("summary", {})
    pert_summary = results.get("perturbed", {}).get("summary", {})
    orig_yolo = orig_summary.get("yolo", {})
    pert_yolo = pert_summary.get("yolo", {})

    output_size_mb = 0
    out = Path(output_path)
    if out.exists():
        output_size_mb = out.stat().st_size / (1024 * 1024)

    print()
    print("  " + "\u2550" * 50)
    print(f"  RESULTADO \u2014 {mode_label}")
    print("  " + "\u2550" * 50)

    # Video info
    total_frames = video_info.get("total_frames", 0)
    duration = video_info.get("duration_sec", 0)
    print(f"  Frames: {total_frames}  |  Duração: {duration:.1f}s")

    if hide_mode == "hide_video_1":
        # YOLO
        orig_det = orig_yolo.get("total_detections", 0)
        pert_det = pert_yolo.get("total_detections", 0)
        if orig_det > 0:
            suppression = (1 - pert_det / orig_det) * 100
            print()
            print(f"  YOLO Original:   {orig_det} detecções")
            print(f"  YOLO Processado: {pert_det} detecções")
            print(f"  Supressão:       {suppression:.1f}%")
        elif orig_det == 0:
            print()
            print("  YOLO: Nenhuma detecção no original")

        # YOLO classes
        orig_classes = orig_yolo.get("class_counts", {})
        pert_classes = pert_yolo.get("class_counts", {})
        if orig_classes:
            top_orig = sorted(orig_classes.items(), key=lambda x: -x[1])[:3]
            top_str = ", ".join(f"{cls}({n})" for cls, n in top_orig)
            print(f"  Classes orig:    {top_str}")
        if pert_classes:
            top_pert = sorted(pert_classes.items(), key=lambda x: -x[1])[:3]
            top_str = ", ".join(f"{cls}({n})" for cls, n in top_pert)
            print(f"  Classes pert:    {top_str}")

        # CLIP
        orig_clip = orig_summary.get("clip", {})
        pert_clip = pert_summary.get("clip", {})
        orig_label = orig_clip.get("most_common_label", "")
        pert_label = pert_clip.get("most_common_label", "")
        if orig_label or pert_label:
            print()
            print(f'  CLIP: "{orig_label}" \u2192 "{pert_label}"')

    if hide_mode == "hide_video_4":
        hv4 = results.get("hv4", {})
        print()
        print(f'  Texto B:          "{hv4.get("target_text", "")}"')
        print(f'  ASR original:     "{hv4.get("original_transcript", "")}"')
        print(f'  ASR processado:   "{hv4.get("adversarial_transcript", "")}"')
        matched = "sim" if hv4.get("target_matched") else "não"
        print(f"  Alvo local exato: {matched}")
        print(f'  SNR:              {hv4.get("snr_db", "-")} dB')
        print(f'  L∞:               {hv4.get("linf", "-")}')

    # Robustness metrics
    robustness = results.get("robustness_metrics", {})
    if robustness:
        print()
        print("  Robustez:")
        hash_m = robustness.get("hash", {})
        if hash_m:
            phash_pct = hash_m.get("phash_bits_changed_pct", 0)
            dhash_pct = hash_m.get("dhash_bits_changed_pct", 0)
            print(f"    pHash alterado:   {phash_pct:.0f}%")
            print(f"    dHash alterado:   {dhash_pct:.0f}%")
        emb_m = robustness.get("embedding", {})
        if emb_m:
            cos_dist = emb_m.get("avg_cosine_distance", 0)
            cos_sim = emb_m.get("avg_cosine_similarity", 0)
            print(f"    Dist. coseno:     {cos_dist:.3f}")
            print(f"    Sim. embedding:   {cos_sim:.1%}")

    # UAP mode
    if results.get("uap_mode"):
        print()
        print("  Modo: UAP (Universal Adversarial Perturbation)")

    print()
    print(f"  Output: {output_path} ({output_size_mb:.1f} MB)")
    print("  " + "\u2550" * 50)
    print()


def process_batch(input_dir, output_dir, config, quiet=False):
    """Process all supported videos in a directory."""
    _import_backend()
    input_dir = Path(input_dir).resolve()
    output_dir = Path(output_dir).resolve()

    if not input_dir.exists() or not input_dir.is_dir():
        print(f"ERRO: Diretório não encontrado: {input_dir}")
        return

    output_dir.mkdir(parents=True, exist_ok=True)

    # Find supported videos
    videos = []
    for ext in SUPPORTED_FORMATS:
        videos.extend(input_dir.glob(f"*{ext}"))
        videos.extend(input_dir.glob(f"*{ext.upper()}"))
    videos = sorted(set(videos))

    if not videos:
        print(f"Nenhum vídeo encontrado em {input_dir}")
        print(f"Formatos suportados: {', '.join(SUPPORTED_FORMATS)}")
        return

    print(f"\n  Batch: {len(videos)} vídeos em {input_dir}\n")

    batch_results = []
    for i, video_path in enumerate(videos, 1):
        output_path = output_dir / video_path.name

        if not quiet:
            print(f"  [{i}/{len(videos)}] {video_path.name}")

        start = time.time()
        results = process_single(video_path, output_path, config, quiet=quiet)
        elapsed = time.time() - start

        status = "OK" if results else "FALHOU"
        suppression = ""
        if results and results.get("hide_mode") == "hide_video_1":
            orig = results.get("original", {}).get("summary", {}).get("yolo", {})
            pert = results.get("perturbed", {}).get("summary", {}).get("yolo", {})
            orig_det = orig.get("total_detections", 0)
            pert_det = pert.get("total_detections", 0)
            if orig_det > 0:
                rate = (1 - pert_det / orig_det) * 100
                suppression = f" | Supressão: {rate:.0f}%"

        batch_results.append({
            "file": video_path.name,
            "status": status,
            "time": elapsed,
            "results": results,
        })

        if not quiet:
            print(
                f"  {'  '}{status} | {int(elapsed // 60)}:{int(elapsed % 60):02d}"
                f"{suppression}\n"
            )

    # Final summary
    if not quiet:
        ok = sum(1 for r in batch_results if r["status"] == "OK")
        total_time = sum(r["time"] for r in batch_results)
        print(f"\n  Batch completo: {ok}/{len(batch_results)} OK | "
              f"Tempo total: {int(total_time // 60)}:{int(total_time % 60):02d}")
        print()

    return batch_results


def main():
    args = parse_args()

    # Setup logging
    log_level = logging.DEBUG if args.verbose else (logging.WARNING if args.quiet else logging.INFO)
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s | %(name)s | %(levelname)s | %(message)s",
        datefmt="%H:%M:%S",
    )

    config = build_config(args)

    if not args.quiet:
        mode = {
            "hide_video_1": "Hide Video 1",
            "hide_video_2": "Hide Video 2",
            "hide_video_3": "Hide Video 3 (OCR + Áudio)",
            "hide_video_4": "Hide Video 4 (ASR Local)",
        }.get(args.hide_mode, args.hide_mode)
        features = []
        if args.compression_robust:
            features.append("compression-robust")
        if args.hash_attack:
            features.append("hash-attack")
        if args.embedding_diversity:
            features.append("embedding-diversity")
        if args.ensemble:
            features.append("ensemble")
        if args.audio_perturb:
            features.append("audio-perturb")
        if args.uap_mode:
            features.append("uap")

        print()
        print(f"  Hide Ads CLI | {mode} | eps={args.eps}/255 | quality={args.quality}")
        if features:
            print(f"  Features: {', '.join(features)}")
        print()

    if args.input_dir:
        batch_results = process_batch(
            args.input_dir, args.output_dir, config, quiet=args.quiet
        )

        if args.save_json and batch_results:
            json_data = []
            for br in batch_results:
                entry = {"file": br["file"], "status": br["status"], "time": br["time"]}
                if br["results"]:
                    entry["results"] = {
                        k: v
                        for k, v in br["results"].items()
                        if k != "output_video"
                    }
                json_data.append(entry)
            with open(args.save_json, "w") as f:
                json.dump(json_data, f, indent=2, default=str)
            if not args.quiet:
                print(f"  JSON salvo: {args.save_json}")
    else:
        results = process_single(
            args.input, args.output, config, quiet=args.quiet
        )
        print_summary(results, args.output, quiet=args.quiet)

        if args.save_json and results:
            json_data = {
                k: v for k, v in results.items() if k != "output_video"
            }
            with open(args.save_json, "w") as f:
                json.dump(json_data, f, indent=2, default=str)
            if not args.quiet:
                print(f"  JSON salvo: {args.save_json}")

        if not results:
            sys.exit(1)


if __name__ == "__main__":
    main()
