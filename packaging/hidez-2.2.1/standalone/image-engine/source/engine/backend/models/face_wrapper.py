"""Face recognition wrapper with inference and gradient-enabled modes.

Uses an ArcFace-inspired architecture (ResNet50 backbone + ArcFace head)
for face embedding extraction, and a lightweight RetinaFace-inspired
detector for face localization in frames.
Fully differentiable for adversarial attacks against face recognition.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import List, Dict, Tuple, Optional

import cv2
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

from backend.config import MODELS_DIR
from backend.core.device import get_device
from backend.models.errors import ModelCapabilityUnavailable

logger = logging.getLogger(__name__)

FACE_INPUT_SIZE = 112  # Standard ArcFace input size
FACE_DETECT_SIZE = 640  # Detection resolution

# ArcFace normalization (standard for face recognition)
FACE_MEAN = torch.tensor([0.5, 0.5, 0.5]).view(1, 3, 1, 1)
FACE_STD = torch.tensor([0.5, 0.5, 0.5]).view(1, 3, 1, 1)


class ArcFaceModel(nn.Module):
    """Face recognition model inspired by ArcFace with ResNet50 backbone.

    Produces 512-dimensional L2-normalized face embeddings.
    Uses a modified ResNet50 where the final FC layer produces
    512-dim embeddings instead of 1000-class logits.

    Input: (B, 3, 112, 112) normalized face crops.
    Output: (B, 512) L2-normalized embeddings.
    """

    def __init__(self):
        super().__init__()
        import torchvision.models as models

        backbone = models.resnet50(weights=None)

        # Keep everything except the final FC
        self.features = nn.Sequential(
            backbone.conv1,
            backbone.bn1,
            backbone.relu,
            backbone.maxpool,
            backbone.layer1,
            backbone.layer2,
            backbone.layer3,
            backbone.layer4,
        )

        # Embedding head: 2048 → 512
        self.embedding = nn.Sequential(
            nn.AdaptiveAvgPool2d((1, 1)),
            nn.Flatten(),
            nn.Linear(2048, 512),
            nn.BatchNorm1d(512),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """Forward pass.

        Args:
            x: (B, 3, 112, 112) normalized face tensor.

        Returns:
            (B, 512) L2-normalized embedding.
        """
        features = self.features(x)
        emb = self.embedding(features)
        # L2 normalize
        emb = F.normalize(emb, p=2, dim=1)
        return emb


class InsightFaceGradientModel(nn.Module):
    """Differentiable adapter for the trained antelopev2 recognition ONNX."""

    def __init__(self, network: nn.Module):
        super().__init__()
        self.network = network

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        embedding = self.network(x)
        if isinstance(embedding, (tuple, list)):
            embedding = embedding[0]
        return F.normalize(embedding, p=2, dim=1)

    def extract_features(self, x: torch.Tensor) -> torch.Tensor:
        return self.forward(x)


def _load_insightface_gradient_model(
    weights_path: Path, device: torch.device,
) -> InsightFaceGradientModel:
    from onnx2torch import convert

    network = convert(str(weights_path))
    model = InsightFaceGradientModel(network)
    model.to(device)
    model.eval()
    return model


class CosFaceModel(nn.Module):
    """CosFace-style face recognition using ResNet34 backbone.

    Different architecture from ArcFace for ensemble diversity.
    Input: (B, 3, 112, 112) normalized face crops.
    Output: (B, 512) L2-normalized embeddings.
    """

    def __init__(self):
        super().__init__()
        import torchvision.models as models

        backbone = models.resnet34(weights=None)
        self.features = nn.Sequential(
            backbone.conv1,
            backbone.bn1,
            backbone.relu,
            backbone.maxpool,
            backbone.layer1,
            backbone.layer2,
            backbone.layer3,
            backbone.layer4,
        )
        self.embedding = nn.Sequential(
            nn.AdaptiveAvgPool2d((1, 1)),
            nn.Flatten(),
            nn.Linear(512, 512),
            nn.BatchNorm1d(512),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        features = self.features(x)
        emb = self.embedding(features)
        return F.normalize(emb, p=2, dim=1)


class AdaFaceModel(nn.Module):
    """AdaFace-style face recognition using MobileNetV3 backbone.

    Lightweight model for ensemble diversity. Uses quality-adaptive margin
    concept — here simplified to a different backbone architecture.
    Input: (B, 3, 112, 112) normalized face crops.
    Output: (B, 512) L2-normalized embeddings.
    """

    def __init__(self):
        super().__init__()
        import torchvision.models as models

        backbone = models.mobilenet_v3_large(weights=None)
        self.features = backbone.features
        self.pool = nn.AdaptiveAvgPool2d((1, 1))
        self.embedding = nn.Sequential(
            nn.Flatten(),
            nn.Linear(960, 512),
            nn.BatchNorm1d(512),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        features = self.features(x)
        pooled = self.pool(features)
        emb = self.embedding(pooled)
        return F.normalize(emb, p=2, dim=1)


class LightFaceDetector(nn.Module):
    """Lightweight face detector based on a simple CNN architecture.

    Uses MobileNetV2 features with a simple detection head to locate
    faces in frames. Returns bounding boxes and confidence scores.

    This is a simplified detector — for production use, replace with
    proper RetinaFace weights.
    """

    def __init__(self):
        super().__init__()
        import torchvision.models as models

        backbone = models.mobilenet_v2(weights=None)
        self.features = backbone.features

        # Simple detection head
        self.detect_head = nn.Sequential(
            nn.Conv2d(1280, 256, 3, padding=1),
            nn.ReLU(inplace=True),
            nn.Conv2d(256, 5, 1),  # 4 bbox coords + 1 confidence
        )

    def forward(self, x: torch.Tensor):
        """Forward pass.

        Args:
            x: (B, 3, H, W) normalized tensor.

        Returns:
            (B, 5, H/32, W/32) raw detection output.
        """
        features = self.features(x)
        return self.detect_head(features)


# Singletons
_face_model = None
_face_detector = None
_cosface_model = None
_adaface_model = None


def _first_existing(*paths: Path) -> Path | None:
    return next((path for path in paths if path.is_file()), None)


def get_cosface_model() -> CosFaceModel:
    """Get or load the CosFace model (singleton)."""
    global _cosface_model
    if _cosface_model is None:
        try:
            weights_path = _first_existing(
                MODELS_DIR / "face/cosface_r34.pt",
                MODELS_DIR / "cosface_r34.pt",
            )
            if weights_path is None:
                raise ModelCapabilityUnavailable(("face_ensemble_processor",))
            device = get_device()
            logger.info(f"Loading CosFace model (ResNet34) on {device}")
            model = CosFaceModel()
            state_dict = torch.load(weights_path, map_location=device, weights_only=True)
            model.load_state_dict(state_dict, strict=True)
            model.to(device)
            model.eval()
            logger.info(f"Loaded CosFace weights from {weights_path}")
        except ModelCapabilityUnavailable:
            raise
        except Exception:
            logger.exception("CosFace task model loading failed")
            raise ModelCapabilityUnavailable(("face_ensemble_processor",)) from None
        _cosface_model = model
    return _cosface_model


def get_adaface_model() -> AdaFaceModel:
    """Get or load the AdaFace model (singleton)."""
    global _adaface_model
    if _adaface_model is None:
        try:
            weights_path = _first_existing(
                MODELS_DIR / "face/adaface_mbv3.pt",
                MODELS_DIR / "adaface_mbv3.pt",
            )
            if weights_path is None:
                raise ModelCapabilityUnavailable(("face_ensemble_processor",))
            device = get_device()
            logger.info(f"Loading AdaFace model (MobileNetV3) on {device}")
            model = AdaFaceModel()
            state_dict = torch.load(weights_path, map_location=device, weights_only=True)
            model.load_state_dict(state_dict, strict=True)
            model.to(device)
            model.eval()
            logger.info(f"Loaded AdaFace weights from {weights_path}")
        except ModelCapabilityUnavailable:
            raise
        except Exception:
            logger.exception("AdaFace task model loading failed")
            raise ModelCapabilityUnavailable(("face_ensemble_processor",)) from None
        _adaface_model = model
    return _adaface_model


def get_face_model() -> InsightFaceGradientModel:
    """Get or load the face recognition model (singleton)."""
    global _face_model
    if _face_model is None:
        try:
            weights_path = _first_existing(
                MODELS_DIR / "insightface/antelopev2/glintr100.onnx",
            )
            if weights_path is None:
                raise ModelCapabilityUnavailable(("face_processor",))
            device = get_device()
            logger.info("Loading trained InsightFace antelopev2 model on %s", device)
            model = _load_insightface_gradient_model(weights_path, device)
        except ModelCapabilityUnavailable:
            raise
        except Exception:
            logger.exception("ArcFace task model loading failed")
            raise ModelCapabilityUnavailable(("face_processor",)) from None
        _face_model = model
        logger.info("ArcFace model loaded")

    return _face_model


def get_face_detector() -> LightFaceDetector:
    """Get or load the face detector (singleton)."""
    global _face_detector
    if _face_detector is None:
        try:
            weights_path = _first_existing(
                MODELS_DIR / "face/face_detector.pt",
                MODELS_DIR / "face_detector.pt",
            )
            if weights_path is None:
                raise ModelCapabilityUnavailable(("face_processor",))
            device = get_device()
            logger.info(f"Loading face detector (MobileNetV2-based) on {device}")
            model = LightFaceDetector()
            logger.info(f"Loading face detector weights from {weights_path}")
            state_dict = torch.load(
                weights_path, map_location=device, weights_only=True
            )
            model.load_state_dict(state_dict, strict=True)
            model.to(device)
            model.eval()
        except ModelCapabilityUnavailable:
            raise
        except Exception:
            logger.exception("Face detector task model loading failed")
            raise ModelCapabilityUnavailable(("face_processor",)) from None
        _face_detector = model
        logger.info("Face detector loaded")

    return _face_detector


def unload_face_models():
    """Free face model memory."""
    global _face_model, _face_detector, _cosface_model, _adaface_model
    _face_model = None
    _face_detector = None
    _cosface_model = None
    _adaface_model = None


def detect_faces_cv(frame_bgr: np.ndarray) -> List[Tuple[int, int, int, int]]:
    """Detect faces in a BGR frame using OpenCV DNN or Haar cascade.

    Returns list of (x1, y1, x2, y2) bounding boxes.
    Uses OpenCV's DNN face detector if available, falls back to Haar cascade.
    """
    h, w = frame_bgr.shape[:2]
    boxes = []

    # Try OpenCV DNN face detector first (more accurate)
    try:
        blob = cv2.dnn.blobFromImage(
            frame_bgr, 1.0, (300, 300), (104.0, 177.0, 123.0)
        )
        net = _get_cv_face_detector()
        if net is not None:
            net.setInput(blob)
            detections = net.forward()
            for i in range(detections.shape[2]):
                confidence = detections[0, 0, i, 2]
                if confidence > 0.5:
                    x1 = max(0, int(detections[0, 0, i, 3] * w))
                    y1 = max(0, int(detections[0, 0, i, 4] * h))
                    x2 = min(w, int(detections[0, 0, i, 5] * w))
                    y2 = min(h, int(detections[0, 0, i, 6] * h))
                    if x2 > x1 and y2 > y1:
                        boxes.append((x1, y1, x2, y2))
            if boxes:
                return boxes
    except Exception:
        pass

    # Fallback: Haar cascade. OpenCV 5 no longer exposes this API and mixed
    # OpenCV wheels can also leave the cv2 namespace partially initialized.
    # Detection is optional at this boundary, so report no regions instead of
    # aborting the whole video pipeline.
    cascade_factory = getattr(cv2, "CascadeClassifier", None)
    cv2_data = getattr(cv2, "data", None)
    haar_root = getattr(cv2_data, "haarcascades", None)
    if not callable(cascade_factory) or not haar_root:
        logger.warning("OpenCV Haar face detector is unavailable")
        return boxes
    try:
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        cascade = cascade_factory(
            haar_root + "haarcascade_frontalface_default.xml"
        )
        if cascade.empty():
            logger.warning("OpenCV Haar face detector could not be loaded")
            return boxes
        faces = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5)
        for (fx, fy, fw, fh) in faces:
            boxes.append((fx, fy, fx + fw, fy + fh))
    except Exception as exc:
        logger.warning("OpenCV Haar face detection failed: %s", exc)

    return boxes


# OpenCV DNN face detector singleton
_cv_face_net = None
_cv_face_net_tried = False


def _get_cv_face_detector():
    """Get OpenCV DNN face detector if available."""
    global _cv_face_net, _cv_face_net_tried
    if _cv_face_net_tried:
        return _cv_face_net

    _cv_face_net_tried = True
    try:
        prototxt = MODELS_DIR / "deploy.prototxt"
        caffemodel = MODELS_DIR / "res10_300x300_ssd_iter_140000.caffemodel"
        if prototxt.exists() and caffemodel.exists():
            _cv_face_net = cv2.dnn.readNetFromCaffe(str(prototxt), str(caffemodel))
            logger.info("OpenCV DNN face detector loaded")
        else:
            logger.info("OpenCV DNN face detector weights not found, using Haar cascade")
    except Exception as e:
        logger.warning(f"Failed to load OpenCV DNN face detector: {e}")

    return _cv_face_net


def face_forward_with_grad(img_tensor: torch.Tensor) -> torch.Tensor:
    """Forward pass through face recognition model preserving gradients.

    Args:
        img_tensor: (B, 3, 112, 112) normalized tensor with requires_grad=True.

    Returns:
        (B, 512) L2-normalized face embedding.
    """
    model = get_face_model()

    with torch.enable_grad():
        embedding = model(img_tensor)

    return embedding


def compute_face_identity_loss(
    perturbed_emb: torch.Tensor,
    original_emb: torch.Tensor,
) -> torch.Tensor:
    """Compute loss to disrupt face identity (maximize embedding distance).

    Maximizes cosine distance between perturbed and original face embeddings,
    making the face unrecognizable to identity-matching systems.

    Args:
        perturbed_emb: (B, 512) embedding from perturbed face crops.
        original_emb: (B, 512) embedding from original face crops.

    Returns:
        Scalar loss (minimize to INCREASE distance between embeddings).
    """
    # Cosine similarity — we want to DECREASE it (push apart)
    cos_sim = F.cosine_similarity(perturbed_emb, original_emb, dim=-1)
    return cos_sim.mean()


def compute_face_feature_loss(
    perturbed_features: torch.Tensor,
    original_features: torch.Tensor,
) -> torch.Tensor:
    """Feature-level face identity disruption loss.

    Pushes deep features apart to disrupt face-discriminative representations
    at multiple levels, improving transferability across face recognition models.

    Args:
        perturbed_features: (B, C) feature vectors from perturbed face images.
        original_features: (B, C) feature vectors from original face images.

    Returns:
        Scalar loss (minimize to push features apart).
    """
    cos_sim = F.cosine_similarity(perturbed_features, original_features, dim=-1)
    return cos_sim.mean()


def face_extract_features(img_tensor: torch.Tensor) -> torch.Tensor:
    """Extract deep features (before embedding head) from face model.

    Args:
        img_tensor: (B, 3, 112, 112) normalized tensor.

    Returns:
        (B, 512) trained InsightFace feature vectors.
    """
    model = get_face_model()

    with torch.enable_grad():
        return model.extract_features(img_tensor)


def face_ensemble_forward(img_tensor: torch.Tensor, models: List[str] = None) -> List[torch.Tensor]:
    """Forward pass through multiple face recognition models (ensemble).

    Returns list of embeddings from each model for ensemble loss.
    All models produce 512-dim L2-normalized embeddings.

    Args:
        img_tensor: (B, 3, 112, 112) normalized tensor.
        models: list of model names to use. Default: all three.

    Returns:
        List of (B, 512) embeddings, one per model.
    """
    if models is None:
        models = ["arcface", "cosface", "adaface"]

    embeddings = []
    with torch.enable_grad():
        for name in models:
            try:
                if name == "arcface":
                    m = get_face_model()
                elif name == "cosface":
                    m = get_cosface_model()
                elif name == "adaface":
                    m = get_adaface_model()
                else:
                    continue
                embeddings.append(m(img_tensor))
            except ModelCapabilityUnavailable:
                raise
            except Exception as e:
                logger.warning(f"Ensemble model '{name}' failed to load/forward: {e}")
                continue

    if not embeddings:
        # Fallback: at least use ArcFace (primary model)
        logger.warning("All ensemble models failed, falling back to ArcFace only")
        with torch.enable_grad():
            m = get_face_model()
            embeddings.append(m(img_tensor))

    return embeddings


def compute_ensemble_face_loss(
    perturbed_embs: List[torch.Tensor],
    original_embs: List[torch.Tensor],
    targeted: bool = False,
) -> torch.Tensor:
    """Compute ensemble face identity loss across multiple models.

    Averages cosine similarity loss across all models in the ensemble.
    This produces perturbations that transfer better across unknown models.

    Args:
        perturbed_embs: list of (B, 512) embeddings from perturbed faces.
        original_embs: list of (B, 512) embeddings from original/target faces.
        targeted: if True, maximize similarity (impersonation).

    Returns:
        Scalar loss.
    """
    n_models = min(len(perturbed_embs), len(original_embs))
    if n_models < len(perturbed_embs):
        logger.warning(
            f"Ensemble loss: mismatched lengths ({len(perturbed_embs)} perturbed "
            f"vs {len(original_embs)} original), using first {n_models}"
        )

    losses = []
    for p_emb, o_emb in zip(perturbed_embs, original_embs):
        cos_sim = F.cosine_similarity(p_emb, o_emb, dim=-1).mean()
        if targeted:
            losses.append(-cos_sim)
        else:
            losses.append(cos_sim)

    return torch.stack(losses).mean()


def compute_frequency_face_loss(
    perturbed_crop: torch.Tensor,
    original_crop: torch.Tensor,
) -> torch.Tensor:
    """Frequency-domain face perturbation loss using DCT-like analysis.

    Disrupts mid-to-high frequency components that face recognition models
    rely on (edges, textures, fine details) while preserving low frequencies
    (overall face shape, color) that humans primarily perceive.

    Uses FFT to decompose the signal and targets specific frequency bands.

    Args:
        perturbed_crop: (B, 3, 112, 112) perturbed face tensor.
        original_crop: (B, 3, 112, 112) original face tensor.

    Returns:
        Scalar loss (minimize to disrupt face-discriminative frequencies).
    """
    # Convert to grayscale for frequency analysis
    perturbed_gray = perturbed_crop.mean(dim=1, keepdim=True)
    original_gray = original_crop.mean(dim=1, keepdim=True)

    # 2D FFT
    perturbed_fft = torch.fft.fft2(perturbed_gray)
    original_fft = torch.fft.fft2(original_gray)

    # Shift zero frequency to center
    perturbed_fft = torch.fft.fftshift(perturbed_fft)
    original_fft = torch.fft.fftshift(original_fft)

    H, W = perturbed_gray.shape[-2:]
    cy, cx = H // 2, W // 2

    # Create band-pass mask for mid-high frequencies (face-discriminative)
    y = torch.arange(H, device=perturbed_crop.device).float() - cy
    x = torch.arange(W, device=perturbed_crop.device).float() - cx
    yy, xx = torch.meshgrid(y, x, indexing="ij")
    dist = torch.sqrt(xx ** 2 + yy ** 2)

    # Mid-high frequency band: 10%-70% of max radius
    max_radius = min(cy, cx)
    low_cutoff = 0.10 * max_radius
    high_cutoff = 0.70 * max_radius
    mask = ((dist >= low_cutoff) & (dist <= high_cutoff)).float()
    mask = mask.unsqueeze(0).unsqueeze(0)  # (1, 1, H, W)

    # Maximize difference in mid-high frequencies
    perturbed_mag = torch.abs(perturbed_fft) * mask
    original_mag = torch.abs(original_fft) * mask

    # Cosine similarity in frequency domain — minimize to disrupt
    freq_loss = F.cosine_similarity(
        perturbed_mag.view(perturbed_mag.size(0), -1),
        original_mag.view(original_mag.size(0), -1),
        dim=-1,
    )
    return freq_loss.mean()


def compute_adversarial_makeup_loss(
    perturbed_crop: torch.Tensor,
    original_crop: torch.Tensor,
    device: torch.device,
) -> torch.Tensor:
    """Adversarial makeup loss — applies subtle style perturbation to face regions.

    Generates a "makeup-like" perturbation that changes key facial feature areas
    (eyes, nose, mouth, jawline) more aggressively while keeping other areas
    subtle. This produces more natural-looking adversarial perturbations.

    Uses spatial attention masks derived from face geometry to focus perturbation
    on high-impact facial regions.

    Args:
        perturbed_crop: (B, 3, 112, 112) perturbed face tensor.
        original_crop: (B, 3, 112, 112) original face tensor.
        device: torch device.

    Returns:
        Scalar loss that encourages makeup-like perturbation patterns.
    """
    B, C, H, W = perturbed_crop.shape

    # Create facial region attention masks (approximate facial landmarks)
    # Eyes region: upper 25%-45% of face height, 15%-85% width
    # Nose region: 40%-65% height, 30%-70% width
    # Mouth region: 60%-85% height, 25%-75% width
    y = torch.linspace(0, 1, H, device=device)
    x = torch.linspace(0, 1, W, device=device)
    yy, xx = torch.meshgrid(y, x, indexing="ij")

    # Gaussian-weighted attention for key facial areas
    eye_mask = torch.exp(-((yy - 0.35) ** 2 / 0.01 + (xx - 0.5) ** 2 / 0.04))
    nose_mask = torch.exp(-((yy - 0.52) ** 2 / 0.015 + (xx - 0.5) ** 2 / 0.02))
    mouth_mask = torch.exp(-((yy - 0.72) ** 2 / 0.01 + (xx - 0.5) ** 2 / 0.03))
    jaw_mask = torch.exp(-((yy - 0.85) ** 2 / 0.015 + (xx - 0.5) ** 2 / 0.06))

    # Combined attention: key areas get 3x weight, rest gets 1x
    attention = 1.0 + 2.0 * (eye_mask + nose_mask + mouth_mask + jaw_mask)
    attention = attention / attention.max()
    attention = attention.unsqueeze(0).unsqueeze(0)  # (1, 1, H, W)

    # Compute perturbation delta
    delta = perturbed_crop - original_crop

    # Encourage perturbation to follow facial structure (not random noise)
    # Smoothness loss: perturbation should be spatially smooth (makeup-like)
    dx = delta[:, :, :, 1:] - delta[:, :, :, :-1]
    dy = delta[:, :, 1:, :] - delta[:, :, :-1, :]
    smoothness = (dx.abs().mean() + dy.abs().mean()) * 0.5

    # Channel consistency: perturbation in R,G,B channels should be correlated
    # (real makeup changes are correlated across channels, noise is not)
    if C >= 3:
        r_delta = delta[:, 0:1]
        g_delta = delta[:, 1:2]
        b_delta = delta[:, 2:3]
        rg_corr = F.cosine_similarity(r_delta.view(B, -1), g_delta.view(B, -1), dim=-1)
        rb_corr = F.cosine_similarity(r_delta.view(B, -1), b_delta.view(B, -1), dim=-1)
        channel_consistency = -(rg_corr.mean() + rb_corr.mean()) * 0.5  # maximize correlation
    else:
        channel_consistency = torch.tensor(0.0, device=device)

    # Weighted perturbation magnitude: encourage more perturbation in key areas
    weighted_delta = delta * attention
    magnitude_loss = -weighted_delta.abs().mean()  # maximize weighted perturbation

    total = smoothness + 0.3 * channel_consistency + 0.5 * magnitude_loss
    return torch.clamp(total, min=-2.0, max=2.0)


def extract_face_crops(
    images_01: torch.Tensor,
    frames_bgr: List[np.ndarray],
    device: torch.device,
) -> Tuple[Optional[torch.Tensor], Optional[List[Tuple[int, int, int, int]]]]:
    """Detect faces and extract normalized crops from frames.

    Args:
        images_01: (B, 3, H, W) tensor in [0, 1] range.
        frames_bgr: corresponding BGR numpy frames for face detection.
        device: torch device.

    Returns:
        Tuple of:
            - face_crops: (N, 3, 112, 112) normalized tensor or None if no faces
            - face_boxes: list of (x1, y1, x2, y2) in original resolution or None
    """
    mean = FACE_MEAN.to(device)
    std = FACE_STD.to(device)

    all_crops = []
    all_boxes = []

    for i, frame_bgr in enumerate(frames_bgr):
        boxes = detect_faces_cv(frame_bgr)
        if not boxes:
            continue

        h, w = frame_bgr.shape[:2]
        img = images_01[i:i + 1]  # (1, 3, H, W)

        for (x1, y1, x2, y2) in boxes:
            # Normalize coords to [0, 1]
            nx1 = max(0, x1 / w)
            ny1 = max(0, y1 / h)
            nx2 = min(1, x2 / w)
            ny2 = min(1, y2 / h)

            # Crop from tensor
            th, tw = img.shape[2], img.shape[3]
            cx1 = int(nx1 * tw)
            cy1 = int(ny1 * th)
            cx2 = int(nx2 * tw)
            cy2 = int(ny2 * th)

            if cx2 <= cx1 or cy2 <= cy1:
                continue

            crop = img[:, :, cy1:cy2, cx1:cx2]
            # Resize to 112x112
            crop = F.interpolate(
                crop, size=(FACE_INPUT_SIZE, FACE_INPUT_SIZE),
                mode="bilinear", align_corners=False,
            )
            # Normalize
            crop = (crop - mean) / std
            all_crops.append(crop)
            all_boxes.append((x1, y1, x2, y2))

    if not all_crops:
        return None, None

    return torch.cat(all_crops, dim=0), all_boxes


def compute_face_gradient_for_frame(
    images_01: torch.Tensor,
    frames_bgr: List[np.ndarray],
    original_face_features: Optional[torch.Tensor],
    device: torch.device,
    feature_weight: float = 0.5,
    targeted: bool = False,
    cached_boxes: Optional[List] = None,
    face_ensemble: bool = False,
    original_ensemble_embs: Optional[List[torch.Tensor]] = None,
    freq_attack: bool = False,
    makeup_attack: bool = False,
    original_crops_cache: Optional[torch.Tensor] = None,
) -> torch.Tensor:
    """Compute face identity disruption/impersonation gradient for full frames.

    Detects faces, computes identity loss on face crops, and maps the
    gradient back to the full frame resolution. Only the face regions
    contribute gradient — the rest of the frame is zero.

    Args:
        images_01: (B, 3, H, W) tensor in [0, 1] range.
        frames_bgr: corresponding BGR frames for face detection.
        original_face_features: cached face features (original or target reference).
        device: torch device.
        feature_weight: weight for feature-level vs embedding-level loss.
        targeted: if True, push toward the reference (impersonation) instead
                  of away from it (disruption).
        cached_boxes: pre-detected face boxes per frame (avoids re-detection
                      across PGD steps). List of lists of (x1,y1,x2,y2).
        face_ensemble: if True, use ensemble of face models (ArcFace+CosFace+AdaFace).
        original_ensemble_embs: pre-cached ensemble embeddings from original face.
        freq_attack: if True, add frequency-domain perturbation loss.
        makeup_attack: if True, add adversarial makeup loss.
        original_crops_cache: cached original crops for freq/makeup loss comparison.

    Returns:
        (B, 3, H, W) gradient tensor (zero outside face regions).
    """
    B, C, H, W = images_01.shape
    mean = FACE_MEAN.to(device)
    std = FACE_STD.to(device)

    # Accumulate gradient in full-frame space
    full_grad = torch.zeros_like(images_01)

    for i, frame_bgr in enumerate(frames_bgr):
        if cached_boxes is not None:
            boxes = cached_boxes[i]
        else:
            boxes = detect_faces_cv(frame_bgr)
        if not boxes:
            continue

        h_orig, w_orig = frame_bgr.shape[:2]

        for box_idx, (x1, y1, x2, y2) in enumerate(boxes):
            # Expand bbox by 25% margin for face context (hair, neck, ears)
            bw = x2 - x1
            bh = y2 - y1
            margin_x = int(bw * 0.25)
            margin_y = int(bh * 0.25)
            x1 = max(0, x1 - margin_x)
            y1 = max(0, y1 - margin_y)
            x2 = min(w_orig, x2 + margin_x)
            y2 = min(h_orig, y2 + margin_y)

            # Normalize coords
            nx1 = max(0, x1 / w_orig)
            ny1 = max(0, y1 / h_orig)
            nx2 = min(1, x2 / w_orig)
            ny2 = min(1, y2 / h_orig)

            # Tensor coords
            cx1 = int(nx1 * W)
            cy1 = int(ny1 * H)
            cx2 = int(nx2 * W)
            cy2 = int(ny2 * H)

            if cx2 <= cx1 or cy2 <= cy1:
                continue

            # Extract crop with gradient tracking
            crop = images_01[i:i + 1, :, cy1:cy2, cx1:cx2].detach().requires_grad_(True)
            crop_resized = F.interpolate(
                crop, size=(FACE_INPUT_SIZE, FACE_INPUT_SIZE),
                mode="bilinear", align_corners=False,
            )
            crop_norm = (crop_resized - mean) / std

            # Forward pass
            from backend.core.device import supports_amp
            use_amp = supports_amp() and device.type != "cpu"
            with torch.autocast(device_type=device.type, enabled=use_amp):
                # --- Ensemble face loss ---
                if face_ensemble and original_ensemble_embs is not None:
                    ensemble_embs = face_ensemble_forward(crop_norm)
                    ref_embs = []
                    for oe in original_ensemble_embs:
                        if box_idx < oe.size(0):
                            ref_embs.append(oe[box_idx:box_idx + 1])
                        else:
                            ref_embs.append(oe[0:1])
                    emb_loss = compute_ensemble_face_loss(
                        ensemble_embs, ref_embs, targeted=targeted,
                    )
                else:
                    # --- Single model loss (original path) ---
                    emb = face_forward_with_grad(crop_norm)
                    if original_face_features is not None and box_idx < original_face_features.size(0):
                        ref_emb = original_face_features[box_idx:box_idx + 1]
                        emb_loss = compute_face_identity_loss(emb, ref_emb)
                        if targeted:
                            emb_loss = -emb_loss
                    else:
                        emb_loss = -emb.norm(dim=-1).mean()

                total_loss = emb_loss

                # Feature-level loss (skip in targeted mode and ensemble mode)
                if feature_weight > 0 and not targeted and not face_ensemble:
                    perturbed_feat = face_extract_features(crop_norm)
                    # Extract original features (2048-dim) from original crop
                    if original_crops_cache is not None and box_idx < original_crops_cache.size(0):
                        orig_crop_for_feat = original_crops_cache[box_idx:box_idx + 1]
                        orig_crop_norm_feat = (orig_crop_for_feat - mean) / std
                        with torch.no_grad():
                            ref_feat = face_extract_features(orig_crop_norm_feat).detach()
                        feat_loss = compute_face_feature_loss(perturbed_feat, ref_feat)
                    else:
                        feat_loss = -perturbed_feat.norm(dim=-1).mean()

                    total_loss = (
                        (1 - feature_weight) * emb_loss
                        + feature_weight * feat_loss
                    )

                # --- Frequency-domain loss ---
                if freq_attack and original_crops_cache is not None:
                    orig_crop_norm = original_crops_cache[box_idx:box_idx + 1] if box_idx < original_crops_cache.size(0) else None
                    if orig_crop_norm is not None:
                        freq_loss = compute_frequency_face_loss(crop_resized, orig_crop_norm)
                        total_loss = total_loss + 0.3 * freq_loss

                # --- Adversarial makeup loss ---
                if makeup_attack and original_crops_cache is not None:
                    orig_crop_norm = original_crops_cache[box_idx:box_idx + 1] if box_idx < original_crops_cache.size(0) else None
                    if orig_crop_norm is not None:
                        makeup_loss = compute_adversarial_makeup_loss(crop_resized, orig_crop_norm, device)
                        total_loss = total_loss + 0.2 * makeup_loss

            total_loss.backward()

            if crop.grad is not None:
                # Map gradient back to full frame
                grad_upscaled = F.interpolate(
                    crop.grad.data, size=(cy2 - cy1, cx2 - cx1),
                    mode="bilinear", align_corners=False,
                ) if crop.grad.shape[2:] != (cy2 - cy1, cx2 - cx1) else crop.grad.data
                full_grad[i:i + 1, :, cy1:cy2, cx1:cx2] += grad_upscaled

    return full_grad
