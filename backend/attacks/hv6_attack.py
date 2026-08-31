"""Independent composition boundary for Hide Video 6."""

from __future__ import annotations

from typing import Any, Callable, Dict, Iterable, Tuple

import cv2
import numpy as np

from backend.models.face_wrapper import detect_faces_cv


_STRENGTH_PRESETS = {
    "light": {"eps": 2 / 255, "alpha": 1 / 255, "steps": 2, "global_blend": 0.10, "fallback_blend": 0.12, "tracking_interval": 12},
    "balanced": {"eps": 4 / 255, "alpha": 1 / 255, "steps": 4, "global_blend": 0.18, "fallback_blend": 0.20, "tracking_interval": 8},
    "intense": {"eps": 6 / 255, "alpha": 1 / 255, "steps": 6, "global_blend": 0.28, "fallback_blend": 0.30, "tracking_interval": 4},
}


class FaceProtectionUnavailable(RuntimeError):
    """Raised when strict face coverage cannot confirm a usable region."""


class CPUVisualTransform:
    """Bounded visual transform implemented only with NumPy and OpenCV."""

    def __init__(self, *, eps: float, seed: int = 0):
        self.max_delta = max(1, int(round(float(eps) * 255)))
        self._rng = np.random.RandomState(int(seed))

    def perturb_frames(self, frames):
        protected = []
        for frame in frames:
            height, width = frame.shape[:2]
            noise = self._rng.randint(
                -self.max_delta,
                self.max_delta + 1,
                size=(height, width, 1),
                dtype=np.int16,
            )
            # A low-amplitude spatial pattern avoids depending exclusively on
            # random noise while remaining bounded and cheap on CPU.
            rows, cols = np.indices((height, width))
            pattern = (((rows + cols) & 1) * 2 - 1).astype(np.int16)[..., None]
            delta = np.clip(noise + pattern, -self.max_delta, self.max_delta)
            output = np.clip(frame.astype(np.int16) + delta, 0, 255).astype(frame.dtype)
            protected.append(output)
        return protected

    def close(self) -> None:
        return None


def build_hv6_attack_config(config: dict) -> Dict:
    """Resolve public outcomes into bounded server-owned attack parameters."""
    strength = str(config.get("hv6_strength", "balanced"))
    strategy = str(config.get("hv6_strategy", "hybrid"))
    if strength not in _STRENGTH_PRESETS:
        raise ValueError("Invalid HV6 strength")
    if strategy not in {"face_track", "full_frame", "hybrid"}:
        raise ValueError("Invalid HV6 strategy")
    face_policy = str(config.get("hv6_face_policy", "continuous"))
    if face_policy not in {"continuous", "strict"}:
        raise ValueError("Invalid HV6 face policy")
    targets = {
        "face": bool(config.get("hv6_face_enabled", True)),
        "ocr": bool(config.get("hv6_ocr_enabled", True)),
        "content": bool(config.get("hv6_content_enabled", True)),
        "hash": bool(config.get("hv6_hash_enabled", True)),
    }
    if not any(targets.values()):
        raise ValueError("HV6 requires at least one protection target")
    return {
        **_STRENGTH_PRESETS[strength],
        "strength": strength,
        "strategy": strategy,
        "face_policy": face_policy,
        "targets": targets,
    }


def _blend(source: np.ndarray, protected: np.ndarray, amount: float) -> np.ndarray:
    if amount >= 1:
        return protected.copy()
    return cv2.addWeighted(source, 1.0 - amount, protected, amount, 0)


class HV6Attack:
    """Compose a full-frame adversarial transform according to HV6 coverage."""

    def __init__(
        self,
        config: Dict,
        combined_attack: Any,
        *,
        face_detector: Callable[[np.ndarray], Iterable[Tuple[int, int, int, int]]] = detect_faces_cv,
    ):
        self.config = config
        self.combined_attack = combined_attack
        self.face_detector = face_detector
        self.fallback_used = False
        self._frame_index = 0
        self._tracked_boxes = []
        self._detector_failures = 0
        self._frames_without_face_region = 0
        self._tracked_region_reuses = 0
        self._last_detector_error = None

    def _strict_face_coverage(self) -> bool:
        targets = self.config.get("targets") or {}
        return (
            self.config.get("face_policy", "continuous") == "strict"
            and bool(targets.get("face", True))
            and self.config.get("strategy") != "full_frame"
        )

    def diagnostics(self) -> Dict:
        return {
            "device": "cpu",
            "engine": "opencv_numpy",
            "policy": self.config.get("face_policy", "continuous"),
            "detector_failures": self._detector_failures,
            "frames_without_face_region": self._frames_without_face_region,
            "tracked_region_reuses": self._tracked_region_reuses,
            "last_detector_error": self._last_detector_error,
        }

    def perturb_frame(self, frame: np.ndarray) -> np.ndarray:
        protected = self.combined_attack.perturb_frames([frame])[0]
        strategy = self.config["strategy"]
        if strategy == "full_frame":
            return protected

        interval = max(1, int(self.config.get("tracking_interval", 8)))
        if self._frame_index % interval == 0:
            previous_boxes = self._tracked_boxes
            try:
                detected_boxes = list(self.face_detector(frame))
            except Exception as exc:
                self._detector_failures += 1
                self._last_detector_error = str(exc)
                if previous_boxes:
                    self._tracked_region_reuses += 1
                else:
                    self._tracked_boxes = []
            else:
                self._tracked_boxes = detected_boxes
        boxes = self._tracked_boxes
        self._frame_index += 1
        if not boxes:
            self._frames_without_face_region += 1
            if self._strict_face_coverage():
                raise FaceProtectionUnavailable("face_protection_unavailable")
            self.fallback_used = True
            return _blend(frame, protected, self.config["fallback_blend"])

        if strategy == "hybrid":
            output = _blend(frame, protected, self.config["global_blend"])
        else:
            output = frame.copy()
        height, width = frame.shape[:2]
        for x1, y1, x2, y2 in boxes:
            x1, y1 = max(0, x1), max(0, y1)
            x2, y2 = min(width, x2), min(height, y2)
            if x2 > x1 and y2 > y1:
                output[y1:y2, x1:x2] = protected[y1:y2, x1:x2]
        return output

    def close(self) -> None:
        close = getattr(self.combined_attack, "close", None)
        if callable(close):
            close()


def create_hv6_attack(config: dict) -> HV6Attack:
    resolved = build_hv6_attack_config(config)
    combined = CPUVisualTransform(
        eps=resolved["eps"],
        seed=int(config.get("hv6_seed") or 0),
    )
    return HV6Attack(resolved, combined)
