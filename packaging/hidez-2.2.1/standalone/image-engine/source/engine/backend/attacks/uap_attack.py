"""Universal Adversarial Perturbation (UAP) attack.

Computes a single universal perturbation from a small sample of frames,
then applies it to all frames. Much faster and lighter than per-frame attacks.
"""

import logging
from typing import List

import cv2
import numpy as np
import torch
import torch.nn.functional as F

from backend.attacks.frame_utils import frames_to_resized_tensors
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


class UAPAttack:
    """Universal Adversarial Perturbation attack.

    Computes ONE perturbation from a sample of frames, applies to ALL frames.
    Supports targeting YOLO, CLIP, or both simultaneously.
    """

    def __init__(
        self,
        target_model: str = "both",
        target_text: str = "an empty room",
        original_text: str = None,
        yolo_mode: str = "suppress",
        yolo_target_class: int = None,
        eps: float = 4 / 255,
        alpha: float = 1 / 255,
        epochs: int = 5,
        lambda_yolo: float = 0.5,
        lambda_clip: float = 0.5,
        ensemble_models: List[str] = None,
        compression_robust: bool = False,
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
        device: torch.device = None,
    ):
        self.target_model = target_model
        self.eps = eps
        self.alpha = alpha
        self.epochs = epochs
        self.lambda_yolo = lambda_yolo
        self.lambda_clip = lambda_clip
        self.yolo_mode = yolo_mode
        self.yolo_target_class = yolo_target_class if yolo_target_class is not None else 0
        self.ensemble_models = ensemble_models
        self.compression_robust = compression_robust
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
        self._face_targeted = False
        self._cached_ref_embedding = None
        self._cached_ensemble_embs = None
        self._cached_original_crops = None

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
                        f"UAP targeted face: pre-loaded reference embedding "
                        f"from {emb_path} (shape={self._cached_ref_embedding.shape})"
                    )

        self.target_features = None
        self.original_features = None
        if target_model in ("clip", "both") and self.lambda_clip > 0:
            self.target_features = encode_target_text(target_text)
            if original_text:
                self.original_features = encode_target_text(original_text)

        self._delta = None  # (1, 3, H, W) tensor on device

    def _load_reference_face_crop(self, face_mean, face_std):
        """Load reference face image, detect face, and return normalized crop tensor."""
        try:
            from backend.storage.file_store import file_store
            from pathlib import Path
            ref_info = file_store.get_file(self.face_reference_id)
            if not ref_info:
                return None
            ref_path = ref_info["path"]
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

    def _yolo_gradient_direct(self, yolo_input: torch.Tensor) -> torch.Tensor:
        """Compute YOLO gradient directly at model resolution (no interpolation)."""
        yolo_input = yolo_input.detach().requires_grad_(True)

        use_amp = supports_amp() and self.device.type != "cpu"
        with torch.autocast(device_type=self.device.type, enabled=use_amp):
            raw_outputs = yolo_forward_with_grad(yolo_input)
            if self.yolo_mode == "suppress":
                loss = compute_yolo_suppression_loss(raw_outputs)
            else:
                loss = compute_yolo_misclass_loss(raw_outputs, self.yolo_target_class)

        loss.backward()
        return yolo_input.grad.data.clone()

    def _clip_gradient_direct(self, clip_raw: torch.Tensor) -> torch.Tensor:
        """Compute CLIP gradient directly at model resolution (no interpolation).

        Args:
            clip_raw: (B, 3, 224, 224) tensor in [0, 1] (NOT normalized).
        Returns:
            Gradient in pre-normalization space (same shape).
        """
        mean = self._clip_mean
        std = self._clip_std
        clip_input = ((clip_raw - mean) / std).contiguous()
        clip_input = clip_input.detach().requires_grad_(True)

        use_amp = supports_amp() and self.device.type != "cpu"
        with torch.autocast(device_type=self.device.type, enabled=use_amp):
            image_features = clip_forward_with_grad(clip_input)
            loss = compute_clip_targeted_loss(
                image_features, self.target_features, self.original_features
            )

        loss.backward()
        return clip_input.grad.data.clone() / std

    def _hash_gradient(
        self, perturbed: torch.Tensor, original: torch.Tensor,
    ) -> torch.Tensor:
        """Compute gradient for hash divergence loss."""
        from backend.attacks.hash_attack import compute_hash_divergence_loss

        perturbed_input = perturbed.detach().requires_grad_(True)
        loss = compute_hash_divergence_loss(perturbed_input, original)
        loss.backward()
        return perturbed_input.grad.data.clone()

    def _diversity_gradient(
        self, perturbed: torch.Tensor, original_features: torch.Tensor,
    ) -> torch.Tensor:
        """Compute gradient for embedding diversity loss."""
        from backend.attacks.embedding_diversity import compute_combined_diversity_loss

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

        return F.interpolate(
            grad, size=perturbed.shape[2:],
            mode="bilinear", align_corners=False,
        )

    def _nsfw_gradient(
        self, perturbed: torch.Tensor, original_nsfw_features: torch.Tensor = None,
    ) -> torch.Tensor:
        """Compute gradient for NSFW suppression loss."""
        nsfw_mean = self._nsfw_mean
        nsfw_std = self._nsfw_std

        nsfw_raw = F.interpolate(
            perturbed, size=(NSFW_INPUT_SIZE, NSFW_INPUT_SIZE),
            mode="bilinear", align_corners=False,
        )
        nsfw_input = ((nsfw_raw - nsfw_mean) / nsfw_std).detach().requires_grad_(True)

        use_amp = supports_amp() and self.device.type != "cpu"
        with torch.autocast(device_type=self.device.type, enabled=use_amp):
            logits = nsfw_forward_with_grad(nsfw_input)
            logit_loss = compute_nsfw_suppression_loss(logits)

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
        grad = nsfw_input.grad.data.clone() / nsfw_std

        return F.interpolate(
            grad, size=perturbed.shape[2:],
            mode="bilinear", align_corners=False,
        )

    def _ocr_gradient(
        self, perturbed: torch.Tensor, original_ocr_features: torch.Tensor = None,
    ) -> torch.Tensor:
        """Compute gradient for OCR text suppression loss."""
        ocr_mean = self._ocr_mean
        ocr_std = self._ocr_std

        ocr_raw = F.interpolate(
            perturbed, size=(OCR_INPUT_SIZE, OCR_INPUT_SIZE),
            mode="bilinear", align_corners=False,
        )
        ocr_input = ((ocr_raw - ocr_mean) / ocr_std).detach().requires_grad_(True)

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
        grad = ocr_input.grad.data.clone() / ocr_std

        return F.interpolate(
            grad, size=perturbed.shape[2:],
            mode="bilinear", align_corners=False,
        )

    def _face_gradient(
        self, perturbed: torch.Tensor, sample_frames_bgr: list,
        original_face_features: torch.Tensor = None,
        cached_boxes: list = None,
    ) -> torch.Tensor:
        """Compute gradient for face identity disruption/impersonation loss.

        Uses face detection to locate faces, then computes gradient
        only in face regions for efficiency.
        """
        grad = compute_face_gradient_for_frame(
            images_01=perturbed,
            frames_bgr=sample_frames_bgr,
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

    def _ensemble_gradient(self, images_01: torch.Tensor) -> torch.Tensor:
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
            keep_loaded=True,
            yolo_weight=self.lambda_yolo,
            clip_weight=self.lambda_clip,
        )

    def compute_universal_perturbation(
        self,
        sample_frames_bgr: List[np.ndarray],
        progress_callback=None,
        progress_base: float = 25.0,
        progress_range: float = 45.0,
    ) -> None:
        """Compute the universal adversarial perturbation from sample frames."""
        if not sample_frames_bgr:
            raise ValueError("No sample frames provided")

        h, w = sample_frames_bgr[0].shape[:2]
        n_samples = len(sample_frames_bgr)
        use_ensemble = self.ensemble_models and len(self.ensemble_models) > 0

        # Determine working resolution
        if self.target_model == "clip" and not use_ensemble:
            work_size = (CLIP_INPUT_SIZE, CLIP_INPUT_SIZE)
        else:  # "yolo" or "both" or ensemble — work at YOLO resolution
            work_size = (YOLO_INPUT_SIZE, YOLO_INPUT_SIZE)

        # Pre-resize samples
        work_samples = frames_to_resized_tensors(sample_frames_bgr, work_size, self.device)

        # Pre-resize for CLIP if targeting both (non-ensemble mode) and CLIP is active
        clip_samples = None
        if self.target_model == "both" and not use_ensemble and self.lambda_clip > 0:
            clip_size = (CLIP_INPUT_SIZE, CLIP_INPUT_SIZE)
            clip_samples = frames_to_resized_tensors(sample_frames_bgr, clip_size, self.device)

        delta = torch.zeros(1, 3, work_size[0], work_size[1], device=self.device)
        total_steps = self.epochs * n_samples
        step = 0

        # Cache original CLIP embeddings for diversity loss
        original_clip_features = None
        if self.embedding_diversity:
            with torch.no_grad():
                mean = self._clip_mean
                std = self._clip_std
                # Use first sample as reference for diversity
                ref = work_samples[0]
                clip_raw = F.interpolate(
                    ref, size=(CLIP_INPUT_SIZE, CLIP_INPUT_SIZE),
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
                ref = work_samples[0]
                nsfw_raw = F.interpolate(
                    ref, size=(NSFW_INPUT_SIZE, NSFW_INPUT_SIZE),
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
                ref = work_samples[0]
                ocr_raw = F.interpolate(
                    ref, size=(OCR_INPUT_SIZE, OCR_INPUT_SIZE),
                    mode="bilinear", align_corners=False,
                )
                ocr_input = (ocr_raw - ocr_mean) / ocr_std
                original_ocr_features = ocr_extract_features(ocr_input)
                original_ocr_features = original_ocr_features.detach()

        # Cache face features for identity disruption/impersonation
        original_face_features = None
        cached_face_boxes_per_sample = None
        if self.face_attack:
            # Use pre-loaded reference embedding (targeted mode)
            if self._cached_ref_embedding is not None:
                original_face_features = self._cached_ref_embedding
            elif self.face_mode == "impersonate" and self.face_reference_id:
                # Fallback: try loading from disk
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
                        detect_faces_cv, FACE_MEAN as FM, FACE_STD as FS,
                        face_forward_with_grad as face_fwd,
                    )
                    fm = FM.to(self.device)
                    fs = FS.to(self.device)
                    ref_frame = sample_frames_bgr[0]
                    boxes = detect_faces_cv(ref_frame)
                    if boxes:
                        ref_tensor = work_samples[0]
                        h_ref, w_ref = ref_frame.shape[:2]
                        face_embs = []
                        for (x1, y1, x2, y2) in boxes:
                            nx1, ny1 = max(0, x1 / w_ref), max(0, y1 / h_ref)
                            nx2, ny2 = min(1, x2 / w_ref), min(1, y2 / h_ref)
                            th, tw = ref_tensor.shape[2], ref_tensor.shape[3]
                            cx1, cy1 = int(nx1 * tw), int(ny1 * th)
                            cx2, cy2 = int(nx2 * tw), int(ny2 * th)
                            if cx2 > cx1 and cy2 > cy1:
                                crop = ref_tensor[:, :, cy1:cy2, cx1:cx2]
                                crop = F.interpolate(
                                    crop, size=(FACE_INPUT_SIZE, FACE_INPUT_SIZE),
                                    mode="bilinear", align_corners=False,
                                )
                                crop = (crop - fm) / fs
                                emb = face_fwd(crop)
                                face_embs.append(emb.detach())
                        if face_embs:
                            original_face_features = torch.cat(face_embs, dim=0)
                        logger.info(f"Cached {len(face_embs)} face embeddings for UAP")
                    else:
                        logger.info("No faces detected in reference frame for UAP")

            # Pre-detect face bboxes once for all sample frames (reused across epochs)
            from backend.models.face_wrapper import detect_faces_cv as _detect
            cached_face_boxes_per_sample = [_detect(f) for f in sample_frames_bgr]

            # Cache ensemble embeddings for face ensemble attack
            if self.face_ensemble and self._cached_ensemble_embs is None:
                with torch.no_grad():
                    from backend.models.face_wrapper import face_ensemble_forward
                    fm = FACE_MEAN.to(self.device)
                    fs = FACE_STD.to(self.device)
                    ref_frame = sample_frames_bgr[0]
                    boxes_tmp = _detect(ref_frame)
                    if boxes_tmp:
                        h_ref, w_ref = ref_frame.shape[:2]
                        x1t, y1t, x2t, y2t = boxes_tmp[0]
                        nx1t = max(0, x1t / w_ref)
                        ny1t = max(0, y1t / h_ref)
                        nx2t = min(1, x2t / w_ref)
                        ny2t = min(1, y2t / h_ref)
                        ref_tensor = work_samples[0]
                        th, tw = ref_tensor.shape[2], ref_tensor.shape[3]
                        cx1t = int(nx1t * tw)
                        cy1t = int(ny1t * th)
                        cx2t = int(nx2t * tw)
                        cy2t = int(ny2t * th)
                        if cx2t > cx1t and cy2t > cy1t:
                            crop_t = ref_tensor[:, :, cy1t:cy2t, cx1t:cx2t]
                            crop_t = F.interpolate(
                                crop_t, size=(FACE_INPUT_SIZE, FACE_INPUT_SIZE),
                                mode="bilinear", align_corners=False,
                            )
                            crop_norm_t = (crop_t - fm) / fs
                            if self._face_targeted and self.face_reference_id:
                                # Targeted ensemble: compute per-model embeddings from reference image
                                ref_crop = self._load_reference_face_crop(fm, fs)
                                if ref_crop is not None:
                                    self._cached_ensemble_embs = face_ensemble_forward(ref_crop)
                                    self._cached_ensemble_embs = [e.detach() for e in self._cached_ensemble_embs]
                                else:
                                    # Fallback: use video face as untargeted
                                    ensemble_embs_orig = face_ensemble_forward(crop_norm_t)
                                    self._cached_ensemble_embs = [e.detach() for e in ensemble_embs_orig]
                            else:
                                ensemble_embs_orig = face_ensemble_forward(crop_norm_t)
                                self._cached_ensemble_embs = [e.detach() for e in ensemble_embs_orig]
                            # Also cache original crop for freq/makeup
                            self._cached_original_crops = crop_t.detach()
                            logger.info(f"UAP: cached ensemble embeddings ({len(self._cached_ensemble_embs)} models)")

            # Cache original face crops for frequency/makeup attack
            if (self.face_freq_attack or self.face_makeup_attack) and self._cached_original_crops is None:
                fm = FACE_MEAN.to(self.device)
                fs = FACE_STD.to(self.device)
                ref_frame = sample_frames_bgr[0]
                boxes_tmp = _detect(ref_frame)
                if boxes_tmp:
                    h_ref, w_ref = ref_frame.shape[:2]
                    x1t, y1t, x2t, y2t = boxes_tmp[0]
                    nx1t = max(0, x1t / w_ref)
                    ny1t = max(0, y1t / h_ref)
                    nx2t = min(1, x2t / w_ref)
                    ny2t = min(1, y2t / h_ref)
                    ref_tensor = work_samples[0]
                    th, tw = ref_tensor.shape[2], ref_tensor.shape[3]
                    cx1t = int(nx1t * tw)
                    cy1t = int(ny1t * th)
                    cx2t = int(nx2t * tw)
                    cy2t = int(ny2t * th)
                    if cx2t > cx1t and cy2t > cy1t:
                        crop_t = ref_tensor[:, :, cy1t:cy2t, cx1t:cx2t]
                        crop_t = F.interpolate(
                            crop_t, size=(FACE_INPUT_SIZE, FACE_INPUT_SIZE),
                            mode="bilinear", align_corners=False,
                        )
                        self._cached_original_crops = crop_t.detach()
                        logger.info("UAP: cached original face crop for freq/makeup attack")

        mode_str = "ensemble" if use_ensemble else self.target_model
        logger.info(
            f"Computing UAP ({mode_str}): {self.epochs} epochs x {n_samples} samples = "
            f"{total_steps} steps (working at {work_size[0]}x{work_size[1]})"
        )

        for epoch in range(self.epochs):
            for i, sample in enumerate(work_samples):
                perturbed = torch.clamp(sample + delta, 0.0, 1.0).contiguous()

                # Apply compression simulation for EOT (if enabled)
                grad_input = perturbed
                if self.compression_robust:
                    from backend.attacks.compression_robust import apply_compression_transform
                    grad_input = apply_compression_transform(perturbed)

                if use_ensemble:
                    grad = self._ensemble_gradient(grad_input)
                elif self.target_model == "yolo":
                    grad = self._yolo_gradient_direct(grad_input)
                elif self.target_model == "clip":
                    grad = self._clip_gradient_direct(grad_input)
                else:  # "both"
                    # Skip zero-weight models (saves compute in OCR-only modes like HV3)
                    if self.lambda_yolo > 0:
                        yolo_grad = self._yolo_gradient_direct(grad_input)
                        yolo_norm = yolo_grad.norm(p=2) + 1e-8
                    else:
                        yolo_grad = torch.zeros_like(grad_input)
                        yolo_norm = 1.0

                    if self.lambda_clip > 0:
                        delta_clip = F.interpolate(
                            delta, size=(CLIP_INPUT_SIZE, CLIP_INPUT_SIZE),
                            mode="bilinear", align_corners=False,
                        )
                        clip_perturbed = torch.clamp(
                            clip_samples[i] + delta_clip, 0.0, 1.0
                        ).contiguous()
                        clip_grad_small = self._clip_gradient_direct(clip_perturbed)

                        clip_grad = F.interpolate(
                            clip_grad_small, size=work_size,
                            mode="bilinear", align_corners=False,
                        )
                        clip_norm = clip_grad.norm(p=2) + 1e-8
                    else:
                        clip_grad = torch.zeros_like(grad_input)
                        clip_norm = 1.0

                    grad = (self.lambda_yolo * yolo_grad / yolo_norm +
                            self.lambda_clip * clip_grad / clip_norm)

                # Add hash divergence gradient (if enabled)
                if self.hash_attack:
                    hash_grad = self._hash_gradient(perturbed, sample)
                    hash_grad = hash_grad / (hash_grad.norm(p=2) + 1e-8)
                    grad = grad + self.lambda_hash * hash_grad

                # Add embedding diversity gradient (if enabled)
                if self.embedding_diversity and original_clip_features is not None:
                    div_grad = self._diversity_gradient(perturbed, original_clip_features)
                    div_grad = div_grad / (div_grad.norm(p=2) + 1e-8)
                    grad = grad + self.lambda_diversity * div_grad

                # Add NSFW suppression gradient (if enabled)
                if self.nsfw_attack:
                    nsfw_grad = self._nsfw_gradient(perturbed, original_nsfw_features)
                    nsfw_grad = nsfw_grad / (nsfw_grad.norm(p=2) + 1e-8)
                    grad = grad + self.lambda_nsfw * nsfw_grad

                # Add OCR text suppression gradient (if enabled)
                if self.ocr_attack:
                    ocr_grad = self._ocr_gradient(perturbed, original_ocr_features)
                    ocr_grad = ocr_grad / (ocr_grad.norm(p=2) + 1e-8)
                    grad = grad + self.lambda_ocr * ocr_grad

                # Add face identity disruption gradient (if enabled)
                if self.face_attack:
                    _sample_boxes = [cached_face_boxes_per_sample[i]] if cached_face_boxes_per_sample else None
                    face_grad = self._face_gradient(
                        perturbed, [sample_frames_bgr[i]], original_face_features,
                        cached_boxes=_sample_boxes,
                    )
                    face_norm = face_grad.norm(p=2)
                    if face_norm > 1e-8:
                        face_grad = face_grad / face_norm
                        grad = grad + self.lambda_face * face_grad

                grad_mean = grad.mean(dim=0, keepdim=True)
                delta = delta + self.alpha * grad_mean.sign()
                delta = torch.clamp(delta, -self.eps, self.eps)

                step += 1
                if progress_callback and step % max(1, n_samples // 3) == 0:
                    pct = progress_base + progress_range * (step / total_steps)
                    progress_callback(
                        pct,
                        f"UAP epoch {epoch + 1}/{self.epochs}, "
                        f"sample {i + 1}/{n_samples}",
                    )

                if step % 5 == 0:
                    empty_cache()

        # Cleanup ensemble models
        if use_ensemble:
            from backend.models.ensemble_registry import unload_all_ensemble_models
            unload_all_ensemble_models()

        # Upscale final delta to original frame resolution
        if work_size[0] != h or work_size[1] != w:
            self._delta = F.interpolate(
                delta.detach(), size=(h, w),
                mode="bilinear", align_corners=False,
            )
        else:
            self._delta = delta.detach()

        logger.info(
            f"UAP computed: delta shape={self._delta.shape}, "
            f"max={self._delta.abs().max().item():.6f}, "
            f"mean={self._delta.abs().mean().item():.6f}"
        )

    def apply_perturbation(self, frame_bgr: np.ndarray) -> np.ndarray:
        """Apply the precomputed universal perturbation to a single frame."""
        if self._delta is None:
            raise RuntimeError("Must call compute_universal_perturbation first")

        h, w = frame_bgr.shape[:2]
        delta_h, delta_w = self._delta.shape[2], self._delta.shape[3]

        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        tensor = torch.from_numpy(rgb).permute(2, 0, 1).float() / 255.0
        tensor = tensor.unsqueeze(0).to(self.device)

        delta = self._delta
        if h != delta_h or w != delta_w:
            delta = F.interpolate(
                delta, size=(h, w), mode="bilinear", align_corners=False
            )

        perturbed = torch.clamp(tensor + delta, 0.0, 1.0)

        result = (perturbed[0].cpu().permute(1, 2, 0).numpy() * 255).astype(np.uint8)
        return cv2.cvtColor(result, cv2.COLOR_RGB2BGR)
