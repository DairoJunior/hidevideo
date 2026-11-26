"""Ataque local do Hide Image 2 sobre os modelos validados do estudo."""
from __future__ import annotations

import os

import numpy as np

PROFILES = {
    "fast": {"steps": 8, "eps": 4 / 255, "alpha": 1 / 255},
    "strong": {"steps": 30, "eps": 8 / 255, "alpha": 1 / 255},
}
OCR_MAX_SIDE = 1600
TARGET_ORDER = ("face", "text", "object")


def visual_noise(rgb: np.ndarray, noise_type: str, intensity: float) -> np.ndarray:
    generator = np.random.default_rng()
    source = rgb.astype(np.float32)
    if noise_type == "gaussian":
        noisy = source + generator.normal(0.0, 1.0 + intensity * 19.0, rgb.shape)
    elif noise_type == "uniform":
        amplitude = 1.0 + intensity * 24.0
        noisy = source + generator.uniform(-amplitude, amplitude, rgb.shape)
    else:
        noisy = source.copy()
        probability = 0.0005 + intensity * 0.0295
        mask = generator.random(rgb.shape[:2])
        noisy[mask < probability / 2] = 0
        noisy[(mask >= probability / 2) & (mask < probability)] = 255
    return np.clip(noisy, 0, 255).astype(np.uint8)


def _resize(value, scale):
    import torch.nn.functional as F

    height, width = value.shape[-2:]
    size = (max(32, round(height * scale / 32) * 32), max(32, round(width * scale / 32) * 32))
    return F.interpolate(value, size=size, mode="bilinear", antialias=True, align_corners=False)


def _posted(value, step):
    import torch
    import torch.nn.functional as F

    small = _resize(value, 0.5 + 0.25 * (step % 3))
    if step % 2:
        kernel = torch.tensor([1.0, 2.0, 1.0], device=small.device)
        kernel = (kernel[:, None] * kernel[None, :]) / 16
        small = F.conv2d(F.pad(small, (1, 1, 1, 1), mode="replicate"), kernel.expand(3, 1, 3, 3), groups=3)
    return (small + torch.randn_like(small) * (2 / 255)).clamp(0, 1)


def _ocr_views(variable, step):
    full = _resize(variable, min(1.0, OCR_MAX_SIDE / max(variable.shape[-2:])))
    yield full
    yield _posted(full, step)


class ProductionBranches:
    """Lazy access to the existing validated model branches."""

    def __init__(self):
        import torch
        self.device = torch.device(os.environ.get("ZHEUS_IMAGE_DEVICE") or ("mps" if torch.backends.mps.is_available() else "cpu"))

    def detect_faces(self, rgb):
        import cv2
        from image2_models import detect_faces_cv
        return detect_faces_cv(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))

    def face_reference(self, original, box):
        import torch.nn.functional as F
        from image2_models import FACE_INPUT_SIZE, FACE_MEAN, FACE_STD, face_forward_with_grad
        x1, y1, x2, y2 = box
        crop = original[:, :, y1:y2, x1:x2]
        if crop.shape[2] < 2 or crop.shape[3] < 2:
            return None
        resized = F.interpolate(crop, size=(FACE_INPUT_SIZE, FACE_INPUT_SIZE), mode="bilinear", antialias=True, align_corners=False)
        return face_forward_with_grad((resized - FACE_MEAN.to(self.device)) / FACE_STD.to(self.device)).detach()

    def face_loss(self, variable, box, reference, step):
        import torch.nn.functional as F
        from image2_models import FACE_INPUT_SIZE, FACE_MEAN, FACE_STD, compute_face_identity_loss, face_forward_with_grad
        x1, y1, x2, y2 = box
        crop = variable[:, :, y1:y2, x1:x2]
        if reference is None or crop.shape[2] < 2 or crop.shape[3] < 2:
            return variable.sum() * 0
        loss = variable.sum() * 0
        for view in (crop, _posted(crop, step)):
            resized = F.interpolate(view, size=(FACE_INPUT_SIZE, FACE_INPUT_SIZE), mode="bilinear", antialias=True, align_corners=False)
            loss = loss + compute_face_identity_loss(face_forward_with_grad((resized - FACE_MEAN.to(self.device)) / FACE_STD.to(self.device)), reference)
        return loss

    def ocr_loss(self, variable, step):
        from image2_models import OCR_MEAN, OCR_STD, compute_ocr_suppression_loss, ocr_forward_with_grad
        loss = variable.sum() * 0
        for view in _ocr_views(variable, step):
            loss = loss + compute_ocr_suppression_loss(ocr_forward_with_grad((view - OCR_MEAN.to(self.device)) / OCR_STD.to(self.device)))
        return loss

    def detect_objects(self, rgb):
        import cv2
        from backend.models.local_loading import _local_only
        _local_only.set(True)
        from backend.models.yolo_wrapper import yolo_classify
        result = yolo_classify([cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)])[0]
        return result["boxes"]

    def content_loss(self, variable, boxes):
        import torch.nn.functional as F
        from image2_models import NSFW_INPUT_SIZE, NSFW_MEAN, NSFW_STD, compute_nsfw_suppression_loss, nsfw_forward_with_grad
        loss = variable.sum() * 0
        for raw_box in boxes:
            x1, y1, x2, y2 = _bounded_box(raw_box, variable.shape[3], variable.shape[2])
            crop = variable[:, :, y1:y2, x1:x2]
            if crop.shape[2] >= 2 and crop.shape[3] >= 2:
                resized = F.interpolate(crop, size=(NSFW_INPUT_SIZE, NSFW_INPUT_SIZE), mode="bilinear", antialias=True, align_corners=False)
                loss = loss + compute_nsfw_suppression_loss(nsfw_forward_with_grad((resized - NSFW_MEAN.to(self.device)) / NSFW_STD.to(self.device)))
        return loss

    def hash_loss(self, variable, original, boxes):
        from backend.attacks.hash_attack import compute_hash_divergence_loss
        loss = variable.sum() * 0
        for raw_box in boxes:
            x1, y1, x2, y2 = _bounded_box(raw_box, variable.shape[3], variable.shape[2])
            if x2 - x1 >= 2 and y2 - y1 >= 2:
                loss = loss + compute_hash_divergence_loss(variable[:, :, y1:y2, x1:x2], original[:, :, y1:y2, x1:x2])
        return loss


def _bounded_box(box, width, height):
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return 0, 0, 0, 0
    x1, y1, x2, y2 = (int(round(float(value))) for value in box)
    left, right = max(0, min(x1, x2)), min(width, max(x1, x2))
    top, bottom = max(0, min(y1, y2)), min(height, max(y1, y2))
    return left, top, right, bottom


def _targets(values):
    if values is None:
        return list(TARGET_ORDER)
    if not isinstance(values, (list, tuple, set)) or not values:
        raise ValueError("Selecione ao menos um alvo para o nível Intenso.")
    selected = set(values)
    if selected - set(TARGET_ORDER):
        raise ValueError("O alvo do nível Intenso é inválido.")
    return [target for target in TARGET_ORDER if target in selected]


def _authorized_mask(value, shape):
    import torch
    if value is None:
        value = np.ones(shape, dtype=np.float32)
    if not isinstance(value, np.ndarray) or value.shape != shape:
        raise ValueError("A máscara autorizadora não corresponde ao frame.")
    mask = value.astype(np.float32, copy=False)
    if not np.isfinite(mask).all() or np.any(mask < 0) or np.any(mask > 1):
        raise ValueError("A máscara autorizadora é inválida.")
    return torch.from_numpy(mask.copy()).reshape(1, 1, *shape)


def attack(rgb: np.ndarray, profile: str, progress, reference_rgb: np.ndarray | None = None, targets=None, authorized_mask=None, dependencies=None, *, analyzed_face_boxes=None):
    import torch
    static_full_frame = targets is None
    targets = _targets(targets)
    dependencies = dependencies or ProductionBranches()
    settings = PROFILES[profile]
    device = dependencies.device
    base = torch.from_numpy(rgb.copy()).permute(2, 0, 1).unsqueeze(0).float().to(device) / 255.0
    reference_rgb = rgb if reference_rgb is None else reference_rgb
    original = torch.from_numpy(reference_rgb.copy()).permute(2, 0, 1).unsqueeze(0).float().to(device) / 255.0
    mask = _authorized_mask(authorized_mask, rgb.shape[:2]).to(device)
    face_boxes = []
    if "face" in targets:
        face_boxes = dependencies.detect_faces(reference_rgb) if analyzed_face_boxes is None else analyzed_face_boxes
    if "object" not in targets:
        object_boxes = []
    elif static_full_frame:
        object_boxes = [[0, 0, rgb.shape[1], rgb.shape[0]]]
    else:
        object_boxes = dependencies.detect_objects(reference_rgb)
    progress(25, "Recursos locais validados. Aplicando o processamento…")
    references = [(box, dependencies.face_reference(original, _bounded_box(box, rgb.shape[1], rgb.shape[0]))) for box in face_boxes]

    eps, alpha, steps = settings["eps"], settings["alpha"], settings["steps"]
    delta = torch.zeros_like(base)
    for step in range(steps):
        variable = (base + delta).detach().requires_grad_(True)
        loss = variable.sum() * 0
        if "text" in targets:
            loss = loss + dependencies.ocr_loss(variable, step)
        if "object" in targets and object_boxes:
            loss = loss + dependencies.content_loss(variable, object_boxes) + dependencies.hash_loss(variable, original, object_boxes)
        if "face" in targets:
            for box, reference in references:
                loss = loss + dependencies.face_loss(variable, _bounded_box(box, rgb.shape[1], rgb.shape[0]), reference, step)
        loss.backward()
        gradient = variable.grad * mask
        delta = (delta - alpha * gradient.sign()).clamp(-eps, eps) * mask
        delta = ((base + delta).clamp(0, 1) - base) * mask
        progress(30 + int(55 * (step + 1) / steps), "Protegendo imagem…")

    result = (base + delta * mask).clamp(0, 1)
    processed = np.rint(result[0].permute(1, 2, 0).detach().cpu().numpy() * 255)
    limit = int(round(eps * 255))
    processed = np.clip(processed, rgb.astype(np.int16) - limit, rgb.astype(np.int16) + limit).clip(0, 255).astype(np.uint8)
    loaded, executed = [], []
    if "face" in targets:
        if analyzed_face_boxes is None:
            loaded.append("face_detector")
        if references:
            loaded.append("face")
            executed.append("face")
    if "text" in targets:
        loaded.append("text")
        executed.append("text")
    if "object" in targets:
        if not static_full_frame:
            loaded.append("yolo")
        if object_boxes:
            loaded.extend(("content", "hash"))
            executed.extend(("object", "content", "hash"))
        if not static_full_frame:
            executed.append("yolo")
    return processed, {
        "targets": targets,
        "requestedBranches": list(targets),
        "loadedBranches": loaded,
        "executedBranches": executed,
        "facesDetected": len(face_boxes),
        "objectsDetected": 0 if static_full_frame else len(object_boxes),
        "faceBranchApplied": bool(references),
        "staticFullFrameComposition": static_full_frame,
        "limit": limit,
    }


def process(rgb: np.ndarray, options, progress, targets=None, authorized_mask=None, dependencies=None, *, analyzed_face_boxes=None):
    reference = rgb
    base = rgb
    if options["visualNoiseEnabled"]:
        progress(8, "Aplicando ruído visual…")
        noisy = visual_noise(rgb, options["visualNoiseType"], options["visualNoiseIntensity"])
        mask = np.ones(rgb.shape[:2], dtype=bool) if authorized_mask is None else np.asarray(authorized_mask, dtype=bool)
        base = np.where(mask[..., None], noisy, rgb)
    progress(12, "Preparando os recursos locais do nível selecionado…")
    processed, branches = attack(base, options["profile"], progress, reference_rgb=reference, targets=targets, authorized_mask=authorized_mask, dependencies=dependencies, analyzed_face_boxes=analyzed_face_boxes)
    if authorized_mask is not None:
        processed = np.where(np.asarray(authorized_mask, dtype=bool)[..., None], processed, rgb).astype(np.uint8)
    delta = np.abs(processed.astype(np.int16) - rgb.astype(np.int16))
    if not np.count_nonzero(delta):
        raise RuntimeError("O processamento não confirmou alteração na imagem.")
    return processed, {"maxDelta": int(delta.max()), "meanDelta": float(delta.mean()), "visualNoise": options["visualNoiseEnabled"], **branches}
