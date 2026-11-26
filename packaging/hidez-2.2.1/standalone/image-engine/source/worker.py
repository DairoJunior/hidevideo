"""Internal HIDE-Z image worker. One bounded JSON request per process."""
from __future__ import annotations

import base64
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import socket
import sys
import tempfile

PROTOCOL = sys.stdout
MAX_BYTES = 20 * 1024 * 1024
# A 32 MiB canonical plan can expand when escaped inside the outer JSON request.
# Bound the worker request before decoding JSON.
MAX_REQUEST_BYTES = 70 * 1024 * 1024
REQUIRED = {
    "hide_image_1": ("yolo/yolov8n.pt", "clip/ViT-B-32.pt"),
    "hide_image_2": (
        "face/glintr100.onnx",
        "face/scrfd_10g_bnkps.onnx",
        "ocr/craft_mlt_25k.pth",
        "nsfw/model.safetensors",
        "nsfw/config.json",
        "nsfw/preprocessor_config.json",
    ),
}


class WorkerError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def send(kind, **fields):
    # ASCII JSON survives redirected Windows ANSI stdout; JSON decoding restores
    # Unicode filenames and Portuguese messages without a locale dependency.
    print(json.dumps({"type": kind, **fields}, ensure_ascii=True), file=PROTOCOL, flush=True)


def configure_local_runtime():
    work = Path(os.environ.get("HIDEZ_IMAGE_WORKROOT", str(Path.home() / "Library/Application Support/FrameLab/image-engine")))
    for variable, name in (("ADVERSARIAL_VIDEO_UPLOAD_DIR", "uploads"), ("ADVERSARIAL_VIDEO_JOBS_DIR", "jobs"), ("MPLCONFIGDIR", "mpl"), ("YOLO_CONFIG_DIR", "yolo"), ("XDG_CACHE_HOME", "cache")):
        directory = work / name
        directory.mkdir(parents=True, exist_ok=True)
        os.environ[variable] = str(directory)
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    models = Path(os.environ.get("HIDEZ_IMAGE_MODELS", str(root / "models")))
    os.environ.update(ADVERSARIAL_VIDEO_MODEL_DIR=str(models), MODEL_OFFLINE_REQUIRED="1", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", YOLO_OFFLINE="true", YOLO_AUTOINSTALL="false", PYTHONDONTWRITEBYTECODE="1", PYTORCH_ENABLE_MPS_FALLBACK="1")
    sys.dont_write_bytecode = True
    os.environ["TORCH_HOME"] = str(work / "torch")
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex

    def connect(instance, address):
        if instance.family in (socket.AF_INET, socket.AF_INET6):
            raise PermissionError("O motor de imagens funciona sem conexões de rede.")
        return original_connect(instance, address)

    def connect_ex(instance, address):
        if instance.family in (socket.AF_INET, socket.AF_INET6):
            return 13
        return original_connect_ex(instance, address)

    def deny_lookup(*args, **kwargs):
        raise PermissionError("O motor de imagens funciona sem conexões de rede.")

    socket.socket.connect, socket.socket.connect_ex = connect, connect_ex
    socket.getaddrinfo = socket.gethostbyname = socket.gethostbyname_ex = deny_lookup
    return models, work


def status(models):
    return {"modes": {mode: {"ready": not (missing := [name for name in names if not (models / name).is_file()]), "missing": missing} for mode, names in REQUIRED.items()}}


def validate_options(options):
    allowed = {"mode", "profile", "clipTargetText", "visualNoiseEnabled", "visualNoiseType", "visualNoiseIntensity"}
    if not isinstance(options, dict) or set(options) - allowed:
        raise WorkerError("INVALID_OPTIONS", "Configuração de imagens inválida.")
    mode, profile = options.get("mode", "hide_image_1"), options.get("profile", "strong")
    target = options.get("clipTargetText", "an empty room")
    noise_enabled = options.get("visualNoiseEnabled", False)
    noise_type = options.get("visualNoiseType", "gaussian")
    noise_intensity = options.get("visualNoiseIntensity", 0.5)
    if mode not in REQUIRED or profile not in ("fast", "strong") or not isinstance(target, str):
        raise WorkerError("INVALID_OPTIONS", "Escolha um motor e um perfil disponíveis.")
    target = target.strip()
    if not target or len(target) > 160 or any(ord(char) < 32 or ord(char) == 127 for char in target):
        raise WorkerError("INVALID_OPTIONS", "Descreva em até 160 caracteres o que a IA deve ver.")
    if not isinstance(noise_enabled, bool) or noise_type not in ("gaussian", "uniform", "salt_pepper") or isinstance(noise_intensity, bool) or not isinstance(noise_intensity, (int, float)) or not 0 <= noise_intensity <= 1:
        raise WorkerError("INVALID_OPTIONS", "Configuração de ruído visual inválida.")
    return {"mode": mode, "profile": profile, "clipTargetText": target, "visualNoiseEnabled": noise_enabled, "visualNoiseType": noise_type, "visualNoiseIntensity": float(noise_intensity)}


def inspect_image(value):
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None  # Header bounds below run before any pixel decoding.
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise WorkerError("INVALID_IMAGE", "Selecione uma imagem local.")
    file = Path(value)
    if not file.is_file() or file.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
        raise WorkerError("INVALID_IMAGE", "Use uma imagem JPG, PNG ou WebP.")
    stat = file.stat()
    if stat.st_size > MAX_BYTES:
        raise WorkerError("IMAGE_LIMIT", "A imagem excede o limite de 20 MB.")
    try:
        with Image.open(file) as image:
            width, height = image.size
            if width < 1 or height < 1 or max(width, height) > 8192 or width * height > 40000000:
                raise WorkerError("IMAGE_LIMIT", "A resolução da imagem excede o limite permitido.")
            if image.format not in ("JPEG", "PNG", "WEBP"):
                raise WorkerError("INVALID_IMAGE", "Use uma imagem JPG, PNG ou WebP.")
            if getattr(image, "n_frames", 1) != 1:
                raise WorkerError("ANIMATED_IMAGE", "Selecione uma imagem estática.")
            if image.getexif().get(274) in (5, 6, 7, 8):
                width, height = height, width
            return {"path": str(file), "name": file.name, "size": stat.st_size, "mtimeMs": stat.st_mtime * 1000, "width": width, "height": height, "alpha": "A" in image.getbands() or "transparency" in image.info}
    except WorkerError:
        raise
    except Exception as error:
        raise WorkerError("INVALID_IMAGE", "Não foi possível ler essa imagem.") from error


def probe(paths):
    from PIL import Image, ImageOps
    if not isinstance(paths, list) or not 1 <= len(paths) <= 30:
        raise WorkerError("IMAGE_LIMIT", "Selecione até 30 imagens.")
    rows = []
    for value in paths:
        row = inspect_image(value)
        with Image.open(value) as source:
            image = ImageOps.exif_transpose(source).convert("RGBA")
            image.thumbnail((160, 120))
            matte = Image.new("RGB", image.size, (17, 20, 24))
            matte.paste(image, mask=image.getchannel("A"))
            thumb = io.BytesIO()
            matte.save(thumb, format="JPEG", quality=75)
            row["thumbnailDataUrl"] = "data:image/jpeg;base64," + base64.b64encode(thumb.getvalue()).decode("ascii")
        rows.append(row)
    return rows


def process(request, models, work):
    options = validate_options(request.get("options", {}))
    if not status(models)["modes"][options["mode"]]["ready"]:
        raise WorkerError("MODELS_MISSING", "Os modelos necessários para esse motor ainda não estão disponíveis.")
    inspect_image(request.get("input"))
    value = request.get("output")
    if not isinstance(value, str) or not Path(value).is_absolute() or Path(value).suffix.lower() != ".png":
        raise WorkerError("INVALID_OUTPUT", "Destino de imagem inválido.")
    output = Path(value)
    if output.exists():
        raise WorkerError("OUTPUT_EXISTS", "O arquivo de destino já existe.")
    if not output.parent.is_dir():
        raise WorkerError("INVALID_OUTPUT", "Destino de imagem inválido.")
    resource = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    sys.path.insert(0, str(resource / "engine"))
    os.environ.setdefault("OMP_NUM_THREADS", "4")
    os.environ.setdefault("MKL_NUM_THREADS", "4")
    from PIL import Image, ImageOps
    with tempfile.TemporaryDirectory(prefix="image-", dir=str(work / "jobs")) as temporary:
        temporary = Path(temporary)
        snapshot = temporary / ("source" + Path(request["input"]).suffix.lower())
        with open(request["input"], "rb") as source, snapshot.open("xb") as destination:
            before = os.fstat(source.fileno())
            total = 0
            while chunk := source.read(1024 * 1024):
                total += len(chunk)
                if total > MAX_BYTES:
                    raise WorkerError("IMAGE_LIMIT", "A imagem excede o limite de 20 MB.")
                destination.write(chunk)
            after = os.fstat(source.fileno())
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise WorkerError("IMAGE_CHANGED", "A imagem mudou. Selecione o arquivo novamente.")
        inspect_image(str(snapshot))
        send("progress", progress=2, stage="Preparando imagem…")
        with Image.open(snapshot) as source:
            image = ImageOps.exif_transpose(source).convert("RGBA")
            alpha = image.getchannel("A") if "A" in source.getbands() or "transparency" in source.info else None
            rgb = image.convert("RGB")
            if source.info.get("icc_profile"):
                from PIL import ImageCms
                rgb = ImageCms.profileToProfile(ImageOps.exif_transpose(source), ImageCms.ImageCmsProfile(io.BytesIO(source.info["icc_profile"])), ImageCms.createProfile("sRGB"), outputMode="RGB")
            rgb.info.clear()
            canonical = temporary / "canonical.png"
            rgb.save(canonical, format="PNG")
        with contextlib.redirect_stdout(sys.stderr):
            import numpy as np
            staged = temporary / "processed.png"
            if options["mode"] == "hide_image_1":
                from types import SimpleNamespace
                from backend.models.local_loading import _local_only
                _local_only.set(True)
                from backend.pipeline.orchestrator import _run_image_pipeline, apply_public_image_profile
                config = apply_public_image_profile({"hide_mode": options["mode"], "image_profile": options["profile"]})
                config.update({
                    "clip_target_text": options["clipTargetText"],
                    "visual_noise_enabled": options["visualNoiseEnabled"],
                    "visual_noise_type": options["visualNoiseType"],
                    "visual_noise_intensity": options["visualNoiseIntensity"],
                })
                job = SimpleNamespace(config=config, job_id="hidez-image", output_image_path=staged)
                result = _run_image_pipeline(job, str(canonical), config, lambda percent, message: send("progress", progress=min(96, max(3, percent)), stage=message), manage_job_lifecycle=False)
            else:
                from image2_engine import process as process_image2

                config = {
                    "hide_mode": options["mode"],
                    "image_profile": options["profile"],
                    "clip_target_text": options["clipTargetText"],
                    "visual_noise_enabled": options["visualNoiseEnabled"],
                    "visual_noise_type": options["visualNoiseType"],
                    "visual_noise_intensity": options["visualNoiseIntensity"],
                }
                processed, metrics = process_image2(np.asarray(rgb), options, lambda percent, message: send("progress", progress=min(96, max(3, percent)), stage=message))
                Image.fromarray(processed, "RGB").save(staged, format="PNG")
                result = {"delivery_status": "completed", "original": {"summary": {}}, "perturbed": {"summary": {}}, "robustness_metrics": metrics}
        with Image.open(staged) as delivered:
            delivered.load()
            if delivered.size != rgb.size:
                raise WorkerError("INVALID_OUTPUT", "A resolução da imagem processada não corresponde à original.")
            final = delivered.convert("RGB")
        delta = np.abs(np.asarray(final, dtype=np.int16) - np.asarray(rgb, dtype=np.int16))
        changed = int(np.count_nonzero(delta))
        if not changed or result.get("delivery_status") != "completed":
            raise WorkerError("EFFECT_NOT_CONFIRMED", "O processamento não confirmou alteração na imagem.")
        if alpha is not None:
            final.putalpha(alpha)
        final.info.clear()
        complete = temporary / "complete.png"
        final.save(complete, format="PNG")
        # Exclusive creation prevents overwriting even if the destination appears late.
        created = False
        try:
            with complete.open("rb") as source, output.open("xb") as destination:
                created = True
                shutil.copyfileobj(source, destination)
        except Exception:
            if created:
                output.unlink(missing_ok=True)
            raise
        return {"output": str(output), "width": final.width, "height": final.height, "alpha": alpha is not None, "mode": options["mode"], "profile": options["profile"], "bytes": output.stat().st_size, "configuration": {"clipTargetText": config.get("clip_target_text"), "visualNoiseEnabled": bool(config.get("visual_noise_enabled", False)), "visualNoiseType": config.get("visual_noise_type", "gaussian"), "visualNoiseIntensity": float(config.get("visual_noise_intensity", 0.5))}, "delivery": {"changedChannels": changed, "maxDelta": int(delta.max()), "meanDelta": float(delta.mean())}, "verification": {"enabled": options["profile"] == "strong", "original": result["original"]["summary"], "processed": result["perturbed"]["summary"], "metrics": result.get("robustness_metrics", {})}}


def main():
    try:
        models, work = configure_local_runtime()
        raw = sys.stdin.buffer.readline(MAX_REQUEST_BYTES + 1)
        if len(raw) > MAX_REQUEST_BYTES:
            raise WorkerError("INVALID_REQUEST", "Solicitação de imagens inválida.")
        try:
            request = json.loads(raw)
        except Exception as error:
            raise WorkerError("INVALID_REQUEST", "Solicitação de imagens inválida.") from error
        if not isinstance(request, dict):
            raise WorkerError("INVALID_REQUEST", "Solicitação de imagens inválida.")
        operation = request.get("op")
        if operation == "status":
            result = status(models)
        elif operation == "probe":
            result = probe(request.get("paths"))
        elif operation == "process":
            result = process(request, models, work)
        elif operation in ("beauty_preview", "beauty_export"):
            from beauty import BeautyError, run
            try:
                result = run(request, lambda percent, stage: send("progress", progress=percent, stage=stage))
            except BeautyError as error:
                raise WorkerError("BEAUTY_FAILED", str(error)) from error
            except (OSError, ValueError, RuntimeError) as error:
                raise WorkerError("BEAUTY_FAILED", "Não foi possível concluir a maquiagem deste vídeo.") from error
        elif operation in ("analyze_video", "process_video"):
            raise WorkerError("FEATURE_ARCHIVED", "O CelebriFilter foi arquivado.")
        else:
            raise WorkerError("INVALID_REQUEST", "Operação de imagens inválida.")
        send("result", data=result)
    except Exception as error:
        if not isinstance(error, WorkerError):
            import traceback
            traceback.print_exc(file=sys.stderr)
        send("error", code=getattr(error, "code", "IMAGE_ERROR"), message=str(error) if isinstance(error, WorkerError) else "Não foi possível concluir o processamento da imagem.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
