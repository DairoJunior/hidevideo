"""Combined multi-objective adversarial attack (YOLO + CLIP + NSFW)."""

import logging
from typing import List, Optional, Tuple

import numpy as np
import torch
import torch.nn.functional as F

from backend.attacks.frame_utils import frames_to_tensor, tensor_to_frames
from backend.config import YOLO_INPUT_SIZE, CLIP_INPUT_SIZE
from backend.core.device import get_device, empty_cache, supports_amp
from backend.core.image_io import read_image
from backend.models.yolo_wrapper import (
    yolo_forward_with_grad,
    compute_yolo_suppression_loss,
    compute_yolo_misclass_loss,
)
from backend.models.clip_wrapper import (
    clip_forward_with_grad,
    compute_clip_targeted_loss,
    encode_target_text,
)
from backend.models.nsfw_wrapper import (
    NSFW_INPUT_SIZE,
    NSFW_MEAN,
    NSFW_STD,
    nsfw_forward_with_grad,
    compute_nsfw_suppression_loss,
    nsfw_extract_features,
    compute_nsfw_feature_loss,
)
from backend.models.ocr_wrapper import (
    OCR_INPUT_SIZE,
    OCR_MEAN,
    OCR_STD,
    ocr_forward_with_grad,
    compute_ocr_suppression_loss,
    ocr_extract_features,
    compute_ocr_feature_loss,
)
from backend.models.face_wrapper import (
    FACE_INPUT_SIZE,
    FACE_MEAN,
    FACE_STD,
    compute_face_gradient_for_frame,
    face_extract_features,
)

logger = logging.getLogger(__name__)

CLIP_MEAN = torch.tensor([0.48145466, 0.4578275, 0.40821073]).view(1, 3, 1, 1)
CLIP_STD = torch.tensor([0.26862954, 0.26130258, 0.27577711]).view(1, 3, 1, 1)


class CombinedAttack:
    """Multi-objective PGD attack targeting YOLO, CLIP, and optionally NSFW."""

    def __init__(
        self,
        target_text: str,
        original_text: str = None,
        yolo_mode: str = "suppress",
        yolo_target_class: int = None,
        eps: float = 4 / 255,
        alpha: float = 1 / 255,
        steps: int = 10,
        lambda_yolo: float = 0.5,
        lambda_clip: float = 0.5,
        ensemble_models: List[str] = None,
        compression_robust: bool = False,
        compression_quality_range: Tuple[int, int] = (50, 95),
        hash_attack: bool = False,
        lambda_hash: float = 0.3,
        embedding_diversity: bool = False,
        lambda_diversity: float = 0.3,
        nsfw_attack: bool = False,
        lambda_nsfw: float = 0.4,
        nsfw_feature_weight: float = 0.5,
        ocr_attack: bool = False,
        lambda_ocr: float = 0.3,
        ocr_feature_weight: float = 0.5,
        face_attack: bool = False,
        lambda_face: float = 0.3,
        face_feature_weight: float = 0.5,
        face_mode: str = "disrupt",
        face_reference_id: str = None,
        face_ensemble: bool = False,
        face_freq_attack: bool = False,
        face_makeup_attack: bool = False,
        retain_ensemble_models: bool = False,
        device: torch.device = None,
    ):
        self.eps = eps
        self.alpha = alpha
        self.steps = steps
        self.lambda_yolo = lambda_yolo
        self.lambda_clip = lambda_clip
        self.yolo_mode = yolo_mode
        self.yolo_target_class = yolo_target_class if yolo_target_class is not None else 0
        self.ensemble_models = ensemble_models
        self.compression_robust = compression_robust
        self.compression_quality_range = compression_quality_range
        self.hash_attack = hash_attack
        self.lambda_hash = lambda_hash
        self.embedding_diversity = embedding_diversity
        self.lambda_diversity = lambda_diversity
        self.nsfw_attack = nsfw_attack
        self.lambda_nsfw = lambda_nsfw
        self.nsfw_feature_weight = nsfw_feature_weight
        self.ocr_attack = ocr_attack
        self.lambda_ocr = lambda_ocr
        self.ocr_feature_weight = ocr_feature_weight
        self.face_attack = face_attack
        self.lambda_face = lambda_face
        self.face_feature_weight = face_feature_weight
        self.face_mode = face_mode
        self.face_reference_id = face_reference_id
        self.face_ensemble = face_ensemble
        self.face_freq_attack = face_freq_attack
        self.face_makeup_attack = face_makeup_attack
        self.retain_ensemble_models = retain_ensemble_models
        self._face_targeted = False
        self._cached_ref_embedding = None  # Pre-loaded reference embedding
        self._cached_ensemble_embs = None  # Pre-loaded ensemble embeddings
        self._cached_original_crops = None  # Pre-loaded original face crops

        if device is None:
            device = get_device()
        self.device = device

        self._clip_mean = CLIP_MEAN.to(self.device)
        self._clip_std = CLIP_STD.to(self.device)
        self._nsfw_mean = NSFW_MEAN.to(self.device)
        self._nsfw_std = NSFW_STD.to(self.device)
        self._ocr_mean = OCR_MEAN.to(self.device)
        self._ocr_std = OCR_STD.to(self.device)
        self._face_mean = FACE_MEAN.to(self.device)
        self._face_std = FACE_STD.to(self.device)

        # Pre-load targeted face reference embedding once at init
        if self.face_attack and self.face_mode == "impersonate" and self.face_reference_id:
            from backend.storage.file_store import file_store
            from pathlib import Path
            ref_info = file_store.get_file(self.face_reference_id)
            if ref_info:
                emb_path = Path(ref_info["path"]).with_suffix(".pt")
                if emb_path.exists():
                    self._cached_ref_embedding = torch.load(
                        str(emb_path), map_location=self.device,
                        weights_only=True,
                    )
                    self._face_targeted = True
                    logger.info(
                        f"Targeted face attack: pre-loaded reference embedding "
                        f"from {emb_path} (shape={self._cached_ref_embedding.shape})"
                    )

        if self.lambda_clip > 0:
            self.target_features = encode_target_text(target_text)
            self.original_features = (
                encode_target_text(original_text) if original_text else None
            )
        else:
            self.target_features = None
            self.original_features = None

    def _load_reference_face_crop(self, face_mean, face_std):
        """Load reference face image, detect face, and return normalized crop tensor."""
        try:
            from backend.storage.file_store import file_store
            from pathlib import Path
            ref_info = file_store.get_file(self.face_reference_id)
            if not ref_info:
                return None
            ref_path = ref_info["path"]
            import cv2
            ref_img = read_image(ref_path)
            if ref_img is None:
                return None
            from backend.models.face_wrapper import detect_faces_cv
            boxes = detect_faces_cv(ref_img)
            if not boxes:
                logger.warning("No face detected in reference image for ensemble")
                return None
            x1, y1, x2, y2 = boxes[0]
            face_crop = ref_img[y1:y2, x1:x2]
            face_crop_rgb = cv2.cvtColor(face_crop, cv2.COLOR_BGR2RGB)
            tensor = torch.from_numpy(face_crop_rgb).permute(2, 0, 1).float() / 255.0
            tensor = tensor.unsqueeze(0).to(self.device)
            tensor = F.interpolate(
                tensor, size=(FACE_INPUT_SIZE, FACE_INPUT_SIZE),
                mode="bilinear", align_corners=False,
            )
            tensor = (tensor - face_mean) / face_std
            return tensor
        except Exception as e:
            logger.warning(f"Failed to load reference face crop for ensemble: {e}")
            return None

    def _compute_yolo_gradient(self, images_01: torch.Tensor) -> torch.Tensor:
        B, C, H, W = images_01.shape

        yolo_input = F.interpolate(
            images_01, size=(YOLO_INPUT_SIZE, YOLO_INPUT_SIZE),
            mode="bilinear", align_corners=False,
        )
        yolo_input = yolo_input.detach().requires_grad_(True)

        use_amp = supports_amp() and self.device.type != "cpu"
        with torch.autocast(device_type=self.device.type, enabled=use_amp):
            raw_outputs = yolo_forward_with_grad(yolo_input)
            if self.yolo_mode == "suppress":
                loss = compute_yolo_suppression_loss(raw_outputs)
            else:
                loss = compute_yolo_misclass_loss(raw_outputs, self.yolo_target_class)

        loss.backward()
        grad = yolo_input.grad.data.clone()

        return F.interpolate(grad, size=(H, W), mode="bilinear", align_corners=False)

    def _compute_clip_gradient(self, images_01: torch.Tensor) -> torch.Tensor:
        B, C, H, W = images_01.shape
        mean = self._clip_mean
        std = self._clip_std

        clip_raw = F.interpolate(
            images_01, size=(CLIP_INPUT_SIZE, CLIP_INPUT_SIZE),
            mode="bilinear", align_corners=False,
        )
        clip_input = ((clip_raw - mean) / std).detach().requires_grad_(True)

        use_amp = supports_amp() and self.device.type != "cpu"
        with torch.autocast(device_type=self.device.type, enabled=use_amp):
            image_features = clip_forward_with_grad(clip_input)
            loss = compute_clip_targeted_loss(
                image_features, self.target_features, self.original_features
            )

        loss.backward()
        grad = clip_input.grad.data.clone() / std

        return F.interpolate(grad, size=(H, W), mode="bilinear", align_corners=False)

    def _compute_ensemble_gradient(self, images_01: torch.Tensor) -> torch.Tensor:
        """Compute gradient using the ensemble of models."""
        from backend.attacks.ensemble_gradient import compute_ensemble_gradient

        return compute_ensemble_gradient(
            images_01=images_01,
            model_names=self.ensemble_models,
            device=self.device,
            yolo_mode=self.yolo_mode,
            yolo_target_class=self.yolo_target_class,
            clip_target_features=self.target_features,
            clip_original_features=self.original_features,
            keep_loaded=True,  # Keep loaded during PGD steps
            yolo_weight=self.lambda_yolo,
            clip_weight=self.lambda_clip,
        )

    def _compute_hash_gradient(
        self, perturbed: torch.Tensor, original: torch.Tensor,
    ) -> torch.Tensor:
        """Compute gradient for hash divergence loss."""
        from backend.attacks.hash_attack import compute_hash_divergence_loss

        perturbed_input = perturbed.detach().requires_grad_(True)
        loss = compute_hash_divergence_loss(perturbed_input, original)
        loss.backward()
        return perturbed_input.grad.data.clone()

    def _compute_nsfw_gradient(
        self, images_01: torch.Tensor, original_nsfw_features: torch.Tensor = None,
    ) -> torch.Tensor:
        """Compute gradient for NSFW suppression loss."""
        B, C, H, W = images_01.shape
        mean = self._nsfw_mean
        std = self._nsfw_std

        nsfw_raw = F.interpolate(
            images_01, size=(NSFW_INPUT_SIZE, NSFW_INPUT_SIZE),
            mode="bilinear", align_corners=False,
        )
        nsfw_input = ((nsfw_raw - mean) / std).detach().requires_grad_(True)

        use_amp = supports_amp() and self.device.type != "cpu"
        with torch.autocast(device_type=self.device.type, enabled=use_amp):
            # Logit-level suppression
            logits = nsfw_forward_with_grad(nsfw_input)
            logit_loss = compute_nsfw_suppression_loss(logits)

            # Feature-level divergence (if we have original features)
            if original_nsfw_features is not None and self.nsfw_feature_weight > 0:
                perturbed_features = nsfw_extract_features(nsfw_input)
                feature_loss = compute_nsfw_feature_loss(
                    perturbed_features, original_nsfw_features,
                )
                total_loss = (
                    (1 - self.nsfw_feature_weight) * logit_loss
                    + self.nsfw_feature_weight * feature_loss
                )
            else:
                total_loss = logit_loss

        total_loss.backward()
        grad = nsfw_input.grad.data.clone() / std

        return F.interpolate(grad, size=(H, W), mode="bilinear", align_corners=False)

    def _compute_diversity_gradient(
        self, perturbed: torch.Tensor, original_features: torch.Tensor,
    ) -> torch.Tensor:
        """Compute gradient for embedding diversity loss."""
        from backend.attacks.embedding_diversity import compute_combined_diversity_loss

        B, C, H, W = perturbed.shape
        mean = self._clip_mean
        std = self._clip_std

        clip_raw = F.interpolate(
            perturbed, size=(CLIP_INPUT_SIZE, CLIP_INPUT_SIZE),
            mode="bilinear", align_corners=False,
        )
        clip_input = ((clip_raw - mean) / std).detach().requires_grad_(True)

        use_amp = supports_amp() and self.device.type != "cpu"
        with torch.autocast(device_type=self.device.type, enabled=use_amp):
            perturbed_features = clip_forward_with_grad(clip_input)
            loss = compute_combined_diversity_loss(
                perturbed_features, original_features,
            )

        loss.backward()
        grad = clip_input.grad.data.clone() / std

        return F.interpolate(grad, size=(H, W), mode="bilinear", align_corners=False)

    def _compute_ocr_gradient(
        self, images_01: torch.Tensor, original_ocr_features: torch.Tensor = None,
    ) -> torch.Tensor:
        """Compute gradient for OCR text suppression loss."""
        B, C, H, W = images_01.shape
        mean = self._ocr_mean
        std = self._ocr_std

        ocr_raw = F.interpolate(
            images_01, size=(OCR_INPUT_SIZE, OCR_INPUT_SIZE),
            mode="bilinear", align_corners=False,
        )
        ocr_input = ((ocr_raw - mean) / std).detach().requires_grad_(True)

        use_amp = supports_amp() and self.device.type != "cpu"
        with torch.autocast(device_type=self.device.type, enabled=use_amp):
            prob_map = ocr_forward_with_grad(ocr_input)
            logit_loss = compute_ocr_suppression_loss(prob_map)

            if original_ocr_features is not None and self.ocr_feature_weight > 0:
                perturbed_features = ocr_extract_features(ocr_input)
                feature_loss = compute_ocr_feature_loss(
                    perturbed_features, original_ocr_features,
                )
                total_loss = (
                    (1 - self.ocr_feature_weight) * logit_loss
                    + self.ocr_feature_weight * feature_loss
                )
            else:
                total_loss = logit_loss

        total_loss.backward()
        grad = ocr_input.grad.data.clone() / std

        return F.interpolate(grad, size=(H, W), mode="bilinear", align_corners=False)

    def _compute_face_gradient(
        self, images_01: torch.Tensor, frames_bgr: List[np.ndarray],
        original_face_features: torch.Tensor = None,
        cached_boxes: list = None,
    ) -> torch.Tensor:
        """Compute gradient for face identity disruption/impersonation loss."""
        grad = compute_face_gradient_for_frame(
            images_01=images_01,
            frames_bgr=frames_bgr,
            original_face_features=original_face_features,
            device=self.device,
            feature_weight=self.face_feature_weight,
            targeted=self._face_targeted,
            cached_boxes=cached_boxes,
            face_ensemble=self.face_ensemble,
            original_ensemble_embs=self._cached_ensemble_embs,
            freq_attack=self.face_freq_attack,
            makeup_attack=self.face_makeup_attack,
            original_crops_cache=self._cached_original_crops,
        )
        return grad

    def perturb_frames(
        self,
        frames_bgr: List[np.ndarray],
        authorized_masks: Optional[List[np.ndarray]] = None,
    ) -> List[np.ndarray]:
        if not frames_bgr:
            return []

        original = frames_to_tensor(frames_bgr, self.device)

        if authorized_masks is None:
            mask_tensor = torch.ones(
                (len(frames_bgr), 1, original.shape[2], original.shape[3]),
                dtype=original.dtype,
                device=self.device,
            )
        else:
            if not isinstance(authorized_masks, (list, tuple)) or len(authorized_masks) != len(frames_bgr):
                raise ValueError("Authorized masks must match the frame batch")
            normalized_masks = []
            for frame, raw_mask in zip(frames_bgr, authorized_masks):
                mask = np.asarray(raw_mask)
                if mask.shape != frame.shape[:2] or not (
                    mask.dtype == np.bool_
                    or np.issubdtype(mask.dtype, np.integer)
                    or np.issubdtype(mask.dtype, np.floating)
                ):
                    raise ValueError("Authorized mask shape or dtype is invalid")
                if not np.isfinite(mask).all() or not np.all((mask == 0) | (mask == 1)) or not np.any(mask):
                    raise ValueError("Authorized mask values are invalid")
                normalized_masks.append(torch.from_numpy(mask.astype(np.float32, copy=True)))
            mask_tensor = torch.stack(normalized_masks).unsqueeze(1).to(self.device, dtype=original.dtype)

        # Initialize perturbation
        delta = torch.empty_like(original).uniform_(-self.eps, self.eps)
        delta = (torch.clamp(original + delta * mask_tensor, 0.0, 1.0) - original) * mask_tensor

        use_ensemble = self.ensemble_models and len(self.ensemble_models) > 0

        # Cache original CLIP embeddings for diversity loss
        original_clip_features = None
        if self.embedding_diversity:
            with torch.no_grad():
                mean = self._clip_mean
                std = self._clip_std
                clip_raw = F.interpolate(
                    original, size=(CLIP_INPUT_SIZE, CLIP_INPUT_SIZE),
                    mode="bilinear", align_corners=False,
                )
                clip_input = (clip_raw - mean) / std
                original_clip_features = clip_forward_with_grad(clip_input)
                original_clip_features = original_clip_features.detach()

        # Cache original NSFW features for feature-level attack
        original_nsfw_features = None
        if self.nsfw_attack:
            with torch.no_grad():
                nsfw_mean = self._nsfw_mean
                nsfw_std = self._nsfw_std
                nsfw_raw = F.interpolate(
                    original, size=(NSFW_INPUT_SIZE, NSFW_INPUT_SIZE),
                    mode="bilinear", align_corners=False,
                )
                nsfw_input = (nsfw_raw - nsfw_mean) / nsfw_std
                original_nsfw_features = nsfw_extract_features(nsfw_input)
                original_nsfw_features = original_nsfw_features.detach()

        # Cache original OCR features for feature-level attack
        original_ocr_features = None
        if self.ocr_attack:
            with torch.no_grad():
                ocr_mean = self._ocr_mean
                ocr_std = self._ocr_std
                ocr_raw = F.interpolate(
                    original, size=(OCR_INPUT_SIZE, OCR_INPUT_SIZE),
                    mode="bilinear", align_corners=False,
                )
                ocr_input = (ocr_raw - ocr_mean) / ocr_std
                original_ocr_features = ocr_extract_features(ocr_input)
                original_ocr_features = original_ocr_features.detach()

        # Cache face embeddings for identity attack
        original_face_features = None
        cached_face_boxes = None
        if self.face_attack:
            from backend.models.face_wrapper import detect_faces_cv

            # Use pre-loaded reference embedding (targeted mode)
            if self._cached_ref_embedding is not None:
                original_face_features = self._cached_ref_embedding
            elif self.face_mode == "impersonate" and self.face_reference_id:
                # Fallback: try loading from disk (shouldn't happen normally)
                from backend.storage.file_store import file_store
                from pathlib import Path
                ref_info = file_store.get_file(self.face_reference_id)
                if ref_info:
                    emb_path = Path(ref_info["path"]).with_suffix(".pt")
                    if emb_path.exists():
                        original_face_features = torch.load(
                            str(emb_path), map_location=self.device,
                            weights_only=True,
                        )
                        self._face_targeted = True

            # Untargeted mode (or fallback): extract from video's own face
            if original_face_features is None:
                self._face_targeted = False
                with torch.no_grad():
                    from backend.models.face_wrapper import (
                        face_forward_with_grad as face_fwd,
                    )
                    fm = self._face_mean
                    fs = self._face_std
                    face_embs = []
                    for fi, frame_bgr in enumerate(frames_bgr):
                        boxes = detect_faces_cv(frame_bgr)
                        if not boxes:
                            continue
                        h_orig, w_orig = frame_bgr.shape[:2]
                        for (x1, y1, x2, y2) in boxes:
                            nx1, ny1 = max(0, x1 / w_orig), max(0, y1 / h_orig)
                            nx2, ny2 = min(1, x2 / w_orig), min(1, y2 / h_orig)
                            B, C, H, W = original.shape
                            cx1, cy1 = int(nx1 * W), int(ny1 * H)
                            cx2, cy2 = int(nx2 * W), int(ny2 * H)
                            if cx2 > cx1 and cy2 > cy1:
                                crop = original[fi:fi + 1, :, cy1:cy2, cx1:cx2]
                                crop = F.interpolate(
                                    crop, size=(FACE_INPUT_SIZE, FACE_INPUT_SIZE),
                                    mode="bilinear", align_corners=False,
                                )
                                crop = (crop - fm) / fs
                                emb = face_fwd(crop)
                                face_embs.append(emb.detach())
                            break  # One face per frame for caching
                        break  # One frame for initial caching
                    if face_embs:
                        original_face_features = torch.cat(face_embs, dim=0)

            # Pre-detect face bboxes once for the whole batch (reused across PGD steps)
            cached_face_boxes = [detect_faces_cv(f) for f in frames_bgr]

            # Cache ensemble embeddings for face ensemble attack
            if self.face_ensemble and self._cached_ensemble_embs is None:
                with torch.no_grad():
                    from backend.models.face_wrapper import face_ensemble_forward
                    fm = self._face_mean
                    fs = self._face_std
                    # Use first face found in any frame
                    for fi_e, frame_bgr in enumerate(frames_bgr):
                        boxes_tmp = detect_faces_cv(frame_bgr)
                        if not boxes_tmp:
                            continue
                        h_orig, w_orig = frame_bgr.shape[:2]
                        x1t, y1t, x2t, y2t = boxes_tmp[0]
                        nx1t = max(0, x1t / w_orig)
                        ny1t = max(0, y1t / h_orig)
                        nx2t = min(1, x2t / w_orig)
                        ny2t = min(1, y2t / h_orig)
                        B_t, C_t, H_t, W_t = original.shape
                        cx1t = int(nx1t * W_t)
                        cy1t = int(ny1t * H_t)
                        cx2t = int(nx2t * W_t)
                        cy2t = int(ny2t * H_t)
                        if cx2t > cx1t and cy2t > cy1t:
                            crop_t = original[fi_e:fi_e + 1, :, cy1t:cy2t, cx1t:cx2t]
                            crop_t = F.interpolate(
                                crop_t, size=(FACE_INPUT_SIZE, FACE_INPUT_SIZE),
                                mode="bilinear", align_corners=False,
                            )
                            crop_norm_t = (crop_t - fm) / fs
                            if self._face_targeted and self.face_reference_id:
                                # Targeted ensemble: compute per-model embeddings from reference image
                                ref_crop = self._load_reference_face_crop(fm, fs)
                                if ref_crop is not None:
                                    ensemble_embs_ref = face_ensemble_forward(ref_crop)
                                    self._cached_ensemble_embs = [e.detach() for e in ensemble_embs_ref]
                                else:
                                    # Fallback: use video face as untargeted
                                    ensemble_embs_orig = face_ensemble_forward(crop_norm_t)
                                    self._cached_ensemble_embs = [e.detach() for e in ensemble_embs_orig]
                            else:
                                ensemble_embs_orig = face_ensemble_forward(crop_norm_t)
                                self._cached_ensemble_embs = [e.detach() for e in ensemble_embs_orig]
                            # Also cache original crop for freq/makeup
                            self._cached_original_crops = crop_t.detach()
                        break

            # Cache original face crops for frequency/makeup attack
            if (self.face_freq_attack or self.face_makeup_attack) and self._cached_original_crops is None:
                fm = self._face_mean
                fs = self._face_std
                for fi_c, frame_bgr in enumerate(frames_bgr):
                    boxes_tmp = detect_faces_cv(frame_bgr)
                    if not boxes_tmp:
                        continue
                    h_orig, w_orig = frame_bgr.shape[:2]
                    x1t, y1t, x2t, y2t = boxes_tmp[0]
                    nx1t = max(0, x1t / w_orig)
                    ny1t = max(0, y1t / h_orig)
                    nx2t = min(1, x2t / w_orig)
                    ny2t = min(1, y2t / h_orig)
                    B_t, C_t, H_t, W_t = original.shape
                    cx1t = int(nx1t * W_t)
                    cy1t = int(ny1t * H_t)
                    cx2t = int(nx2t * W_t)
                    cy2t = int(ny2t * H_t)
                    if cx2t > cx1t and cy2t > cy1t:
                        crop_t = original[fi_c:fi_c + 1, :, cy1t:cy2t, cx1t:cx2t]
                        crop_t = F.interpolate(
                            crop_t, size=(FACE_INPUT_SIZE, FACE_INPUT_SIZE),
                            mode="bilinear", align_corners=False,
                        )
                        self._cached_original_crops = crop_t.detach()
                    break

        for step in range(self.steps):
            perturbed = original + delta

            # Apply compression simulation for EOT (if enabled)
            grad_input = perturbed
            if self.compression_robust:
                from backend.attacks.compression_robust import apply_compression_transform
                grad_input = apply_compression_transform(
                    perturbed, quality_range=self.compression_quality_range
                )

            # Compute main gradients (model-based)
            if use_ensemble:
                combined_grad = self._compute_ensemble_gradient(grad_input)
            else:
                # Skip zero-weight models (saves compute in OCR/Face-only modes)
                if self.lambda_yolo > 0:
                    yolo_grad = self._compute_yolo_gradient(grad_input)
                    yolo_grad = yolo_grad / (yolo_grad.norm(p=2) + 1e-8)
                else:
                    yolo_grad = torch.zeros_like(grad_input)

                if self.lambda_clip > 0:
                    clip_grad = self._compute_clip_gradient(grad_input)
                    clip_grad = clip_grad / (clip_grad.norm(p=2) + 1e-8)
                else:
                    clip_grad = torch.zeros_like(grad_input)

                combined_grad = self.lambda_yolo * yolo_grad + self.lambda_clip * clip_grad

            # Add hash divergence gradient (if enabled)
            if self.hash_attack:
                hash_grad = self._compute_hash_gradient(perturbed, original)
                hash_grad = hash_grad / (hash_grad.norm(p=2) + 1e-8)
                combined_grad = combined_grad + self.lambda_hash * hash_grad

            # Add embedding diversity gradient (if enabled)
            if self.embedding_diversity and original_clip_features is not None:
                div_grad = self._compute_diversity_gradient(perturbed, original_clip_features)
                div_grad = div_grad / (div_grad.norm(p=2) + 1e-8)
                combined_grad = combined_grad + self.lambda_diversity * div_grad

            # Add NSFW suppression gradient (if enabled)
            if self.nsfw_attack:
                nsfw_grad = self._compute_nsfw_gradient(perturbed, original_nsfw_features)
                nsfw_grad = nsfw_grad / (nsfw_grad.norm(p=2) + 1e-8)
                combined_grad = combined_grad + self.lambda_nsfw * nsfw_grad

            # Add OCR text suppression gradient (if enabled)
            if self.ocr_attack:
                ocr_grad = self._compute_ocr_gradient(perturbed, original_ocr_features)
                ocr_grad = ocr_grad / (ocr_grad.norm(p=2) + 1e-8)
                combined_grad = combined_grad + self.lambda_ocr * ocr_grad

            # Add face identity disruption gradient (if enabled)
            if self.face_attack:
                face_grad = self._compute_face_gradient(
                    perturbed, frames_bgr, original_face_features,
                    cached_boxes=cached_face_boxes,
                )
                face_norm = face_grad.norm(p=2)
                if face_norm > 1e-8:
                    face_grad = face_grad / face_norm
                    combined_grad = combined_grad + self.lambda_face * face_grad

            combined_grad = combined_grad * mask_tensor
            delta = (delta + self.alpha * combined_grad.sign()) * mask_tensor
            delta = torch.clamp(delta, -self.eps, self.eps) * mask_tensor
            delta = (torch.clamp(original + delta, 0.0, 1.0) - original) * mask_tensor

        # Cleanup ensemble models after all steps
        if use_ensemble and not self.retain_ensemble_models:
            from backend.models.ensemble_registry import unload_all_ensemble_models
            unload_all_ensemble_models()

        result = tensor_to_frames(original + delta * mask_tensor)
        empty_cache()
        return result

    def close(self):
        """Release ensemble models retained across multiple frame calls."""
        if self.ensemble_models and self.retain_ensemble_models:
            from backend.models.ensemble_registry import unload_all_ensemble_models
            unload_all_ensemble_models()
            self.retain_ensemble_models = False
        empty_cache()
