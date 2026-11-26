"""Adaptadores locais estritos para os artefatos reais do Hide Image 2."""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np

os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")

import torch
import torch.nn.functional as F

FACE_INPUT_SIZE = 112
NSFW_INPUT_SIZE = 224
FACE_MEAN = torch.tensor([.5, .5, .5]).reshape(1, 3, 1, 1)
FACE_STD = FACE_MEAN.clone()
NSFW_MEAN = FACE_MEAN.clone()
NSFW_STD = FACE_MEAN.clone()
OCR_MEAN = torch.tensor([.485, .456, .406]).reshape(1, 3, 1, 1)
OCR_STD = torch.tensor([.229, .224, .225]).reshape(1, 3, 1, 1)


class ModelUnavailable(ValueError):
    pass


class FixedNormalization(torch.nn.Module):
    """BatchNorm de inferência expresso como afim, com gradiente no Apple GPU."""

    def __init__(self, layer):
        super().__init__()
        variance = layer.running_var.detach()
        weight = layer.weight.detach() if layer.affine else torch.ones_like(variance)
        bias = layer.bias.detach() if layer.affine else torch.zeros_like(variance)
        scale = weight / torch.sqrt(variance + layer.eps)
        self.register_buffer("scale", scale)
        self.register_buffer("shift", bias - layer.running_mean.detach() * scale)

    def forward(self, value):
        shape = (1, -1) + (1,) * (value.ndim - 2)
        return value * self.scale.reshape(shape) + self.shift.reshape(shape)


class ImageModels:
    REQUIRED = (
        "face/glintr100.onnx",
        "face/scrfd_10g_bnkps.onnx",
        "ocr/craft_mlt_25k.pth",
        "nsfw/model.safetensors",
        "nsfw/config.json",
        "nsfw/preprocessor_config.json",
    )

    def __init__(self, root, device="cpu"):
        self.root = Path(root)
        self.device = torch.device(device)
        if not self.root.is_absolute() or not self.root.is_dir() or self.root.is_symlink():
            raise ModelUnavailable("O diretório local de modelos do Hide Image 2 está indisponível.")
        self.root = self.root.resolve(strict=True)
        self._face = self._content = self._ocr = self._detector = None

    def _require(self, *names):
        for name in names:
            candidate = self.root / name
            try:
                resolved = candidate.resolve(strict=True)
            except (FileNotFoundError, OSError):
                raise ModelUnavailable(f"O artefato local {name} está indisponível.") from None
            if candidate.is_symlink() or not resolved.is_file() or self.root not in resolved.parents:
                raise ModelUnavailable(f"O artefato local {name} está indisponível.")

    def _freeze(self, model):
        for parent in list(model.modules()):
            for name, child in list(parent.named_children()):
                if isinstance(child, torch.nn.modules.batchnorm._BatchNorm):
                    setattr(parent, name, FixedNormalization(child))
        return model.eval().requires_grad_(False).to(self.device)

    def face(self, image):
        if self._face is None:
            self._require("face/glintr100.onnx")
            import onnx
            from onnx2torch import convert

            self._face = self._freeze(convert(onnx.load(str(self.root / "face/glintr100.onnx"))))
        return self._face(image)

    def content(self, image):
        if self._content is None:
            self._require(
                "nsfw/model.safetensors",
                "nsfw/config.json",
                "nsfw/preprocessor_config.json",
            )
            from safetensors.torch import load_file
            from transformers import ViTConfig, ViTForImageClassification

            config = json.loads((self.root / "nsfw/config.json").read_text())
            processor = json.loads((self.root / "nsfw/preprocessor_config.json").read_text())
            if config.get("id2label") != {"0": "normal", "1": "nsfw"} or processor.get("image_mean") != [.5] * 3 or processor.get("image_std") != [.5] * 3:
                raise ModelUnavailable("O classificador fornecido não corresponde à configuração esperada.")
            model = ViTForImageClassification(ViTConfig.from_dict(config))
            model.load_state_dict(load_file(str(self.root / "nsfw/model.safetensors")), strict=True)
            self._content = self._freeze(model)
        return self._content(pixel_values=image).logits

    def ocr(self, image):
        if self._ocr is None:
            self._require("ocr/craft_mlt_25k.pth")
            from easyocr.craft import CRAFT

            weights = torch.load(self.root / "ocr/craft_mlt_25k.pth", map_location="cpu", weights_only=True)
            state = {key.removeprefix("module."): value for key, value in weights.items()}
            model = CRAFT(pretrained=False, freeze=False)
            model.load_state_dict(state, strict=True)
            self._ocr = self._freeze(model)
        return self._ocr(image)[0]

    def detect_faces(self, bgr):
        import cv2

        if self._detector is None:
            self._require("face/scrfd_10g_bnkps.onnx")
            import onnx

            encoded = (self.root / "face/scrfd_10g_bnkps.onnx").read_bytes()
            self._detector = cv2.dnn.readNetFromONNX(np.frombuffer(encoded, dtype=np.uint8))
            self._detector_names = [item.name for item in onnx.load_model_from_string(encoded).graph.output]
            if len(self._detector_names) != 9:
                raise ModelUnavailable("O detector facial fornecido tem uma estrutura incompatível.")
        height, width = bgr.shape[:2]
        scale = min(640 / height, 640 / width)
        resized = cv2.resize(bgr, (max(1, round(width * scale)), max(1, round(height * scale))))
        canvas = np.zeros((640, 640, 3), dtype=np.uint8)
        canvas[:resized.shape[0], :resized.shape[1]] = resized
        self._detector.setInput(cv2.dnn.blobFromImage(canvas, 1 / 128, (640, 640), (127.5,) * 3, swapRB=True))
        outputs = self._detector.forward(self._detector_names)
        boxes, scores = [], []
        for index, stride in enumerate((8, 16, 32)):
            score = outputs[index].reshape(-1)
            distances = outputs[index + 3].reshape(-1, 4) * stride
            side = 640 // stride
            centers = np.stack(np.mgrid[:side, :side][::-1], axis=-1).reshape(-1, 2) * stride
            centers = np.repeat(centers, 2, axis=0)
            if len(score) != len(centers) or len(distances) != len(centers):
                raise ModelUnavailable("O detector facial retornou dimensões incompatíveis.")
            for position in np.where(score >= .5)[0]:
                x, y = centers[position]
                left, top, right, bottom = distances[position]
                boxes.append([(x - left) / scale, (y - top) / scale, (x + right) / scale, (y + bottom) / scale])
                scores.append(float(score[position]))
        if not boxes:
            return []
        boxes = np.asarray(boxes)
        order = np.argsort(scores)[::-1]
        kept = []
        while order.size:
            index = int(order[0])
            kept.append(index)
            rest = order[1:]
            if not rest.size:
                break
            left = np.maximum(boxes[index, :2], boxes[rest, :2])
            right = np.minimum(boxes[index, 2:], boxes[rest, 2:])
            intersection = np.maximum(right - left, 0).prod(axis=1)
            area = np.maximum(boxes[:, 2:] - boxes[:, :2], 0).prod(axis=1)
            iou = intersection / np.maximum(area[index] + area[rest] - intersection, 1e-9)
            order = rest[iou <= .4]
        result = []
        for index in kept:
            x1, y1, x2, y2 = boxes[index]
            box = [max(0, int(x1)), max(0, int(y1)), min(width, int(np.ceil(x2))), min(height, int(np.ceil(y2)))]
            if box[2] - box[0] >= 2 and box[3] - box[1] >= 2:
                result.append(box)
        return result


_models = None


def _active():
    global _models
    if _models is None:
        device = os.environ.get("ZHEUS_IMAGE_DEVICE") or ("mps" if torch.backends.mps.is_available() else "cpu")
        _models = ImageModels(os.environ["ADVERSARIAL_VIDEO_MODEL_DIR"], device)
    return _models


def face_forward_with_grad(image):
    return _active().face(image)


def nsfw_forward_with_grad(image):
    return _active().content(image)


def ocr_forward_with_grad(image):
    return _active().ocr(image)


def detect_faces_cv(image):
    return _active().detect_faces(image)


def compute_face_identity_loss(embedding, reference):
    return F.cosine_similarity(embedding, reference, dim=1).mean()


def compute_nsfw_suppression_loss(logits):
    return logits.softmax(dim=1)[:, 1].mean()


def compute_ocr_suppression_loss(scores):
    return scores[..., 0].mean()
