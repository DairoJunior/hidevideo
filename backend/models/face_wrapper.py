"""Face recognition wrapper with inference and gradient-enabled modes.

Uses an ArcFace-inspired architecture (ResNet50 backbone + ArcFace head)
for face embedding extraction, and a lightweight RetinaFace-inspired
detector for face localization in frames.
Fully differentiable for adversarial attacks against face recognition.
"""

import logging
from typing import List, Dict, Tuple, Optional

import cv2
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

from backend.config import MODELS_DIR
from backend.core.device import get_device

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

        backbone = models.resnet50(weights=models.ResNet50_Weights.DEFAULT)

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

        backbone = models.mobilenet_v2(weights=models.MobileNet_V2_Weights.DEFAULT)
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


def get_face_model() -> ArcFaceModel:
    """Get or load the face recognition model (singleton)."""
    global _face_model
    if _face_model is None:
        device = get_device()
        logger.info(f"Loading ArcFace face recognition model (ResNet50) on {device}")

        _face_model = ArcFaceModel()

        # Check for pretrained ArcFace weights
        weights_path = MODELS_DIR / "arcface_r50.pt"
        if weights_path.exists():
            logger.info(f"Loading ArcFace weights from {weights_path}")
            state_dict = torch.load(
                weights_path, map_location=device, weights_only=True
            )
            _face_model.load_state_dict(state_dict)
        else:
            logger.info(
                "No ArcFace weights found — using ResNet50 ImageNet backbone "
                "with random embedding head. The attack will use feature-level "
                "loss to disrupt face-discriminative patterns."
            )

        _face_model.to(device)
        _face_model.eval()
        logger.info("ArcFace model loaded")

    return _face_model


def get_face_detector() -> LightFaceDetector:
    """Get or load the face detector (singleton)."""
    global _face_detector
    if _face_detector is None:
        device = get_device()
        logger.info(f"Loading face detector (MobileNetV2-based) on {device}")

        _face_detector = LightFaceDetector()

        weights_path = MODELS_DIR / "face_detector.pt"
        if weights_path.exists():
            logger.info(f"Loading face detector weights from {weights_path}")
            state_dict = torch.load(
                weights_path, map_location=device, weights_only=True
            )
            _face_detector.load_state_dict(state_dict)
        else:
            logger.info(
                "No face detector weights found — using MobileNetV2 backbone. "
                "Face detection will use OpenCV Haar cascade as fallback."
            )

        _face_detector.to(device)
        _face_detector.eval()
        logger.info("Face detector loaded")

    return _face_detector


def unload_face_models():
    """Free face model memory."""
    global _face_model, _face_detector
    _face_model = None
    _face_detector = None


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

    # Fallback: Haar cascade
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    cascade = cv2.CascadeClassifier(
        cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    )
    faces = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5)
    for (fx, fy, fw, fh) in faces:
        boxes.append((fx, fy, fx + fw, fy + fh))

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
        (B, 2048) feature vectors (ResNet50 last layer output).
    """
    model = get_face_model()

    with torch.enable_grad():
        features = model.features(img_tensor)
        pooled = F.adaptive_avg_pool2d(features, (1, 1))
        return pooled.view(pooled.size(0), -1)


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
                emb = face_forward_with_grad(crop_norm)

                # Embedding-level loss
                # Untargeted: cos_sim(perturbed, original) → minimize → push apart
                # Targeted:  -cos_sim(perturbed, target) → minimize → pull toward target
                if original_face_features is not None and box_idx < original_face_features.size(0):
                    ref_emb = original_face_features[box_idx:box_idx + 1]
                    emb_loss = compute_face_identity_loss(emb, ref_emb)
                    if targeted:
                        emb_loss = -emb_loss  # Negate: maximize similarity to target
                else:
                    # Without reference features, maximize embedding norm change
                    emb_loss = -emb.norm(dim=-1).mean()

                # Feature-level loss (skip in targeted mode — reference is 512-dim
                # embedding, not 2048-dim feature vector, so dimensions mismatch)
                if feature_weight > 0 and original_face_features is not None and not targeted:
                    perturbed_feat = face_extract_features(crop_norm)
                    if box_idx < original_face_features.size(0):
                        ref_feat = original_face_features[box_idx:box_idx + 1]
                        if ref_feat.shape[-1] != perturbed_feat.shape[-1]:
                            feat_loss = -perturbed_feat.norm(dim=-1).mean()
                        else:
                            feat_loss = compute_face_feature_loss(
                                perturbed_feat, ref_feat,
                            )
                    else:
                        feat_loss = -perturbed_feat.norm(dim=-1).mean()

                    total_loss = (
                        (1 - feature_weight) * emb_loss
                        + feature_weight * feat_loss
                    )
                else:
                    total_loss = emb_loss

            total_loss.backward()

            if crop.grad is not None:
                # Map gradient back to full frame
                grad_upscaled = F.interpolate(
                    crop.grad.data, size=(cy2 - cy1, cx2 - cx1),
                    mode="bilinear", align_corners=False,
                ) if crop.grad.shape[2:] != (cy2 - cy1, cx2 - cx1) else crop.grad.data
                full_grad[i:i + 1, :, cy1:cy2, cx1:cx2] += grad_upscaled

    return full_grad
