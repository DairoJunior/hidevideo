"""Versioned local signature experiment, not a classifier-evasion guarantee.

Preserves the 2026-09-03 experiment: 8x8 luminance DCT coefficient (3,2),
parity QIM, fixed block permutation and optional spatial/Hamming redundancy.
The presets are server-owned; historical percentages are never job results.
"""
import math
import zlib
from dataclasses import asdict, dataclass

import cv2
import numpy as np


@dataclass(frozen=True)
class Profile:
    name: str
    payload: str
    quant_step: float
    seed: int
    replicas: int
    with_lsb: bool
    ecc: bool
    version: str = "2026-09-03-v1"
    encoder_preset: str = "medium"
    crf: int = 18
    sample_frames: int = 48


PROFILES = {
    "lsb_dct": Profile("lsb_dct", "HV2LSBD1", 40.0, 20260903, 1, True, False),
    "dct_qim_ecc": Profile("dct_qim_ecc", "HV2QIME1", 64.0, 20260904, 5, False, True),
}


def profile_config(name):
    if name not in PROFILES:
        raise ValueError("Perfil HV2 desconhecido")
    result = asdict(PROFILES[name])
    result.update(lsb_seed=22, lsb_mode="cloak", lsb_intensity=0.8, lsb_affect_bits=1)
    return result


def normalize_profile_config(config):
    name = config.get("hv2_robustness", "classic")
    if name == "classic":
        return config
    if config.get("hide_mode") != "hide_video_2":
        raise ValueError("Perfil de robustez disponível somente no HV2")
    config = dict(config)
    config["hv2_signature_profile"] = profile_config(name)
    # A profile must not silently acquire visual transforms from another card.
    config.update(lsb_mode="cloak", lsb_intensity=0.8, lsb_affect_bits=1,
                  face_attack=False, ocr_attack=False, visual_noise_enabled=False)
    return config


def bytes_to_bits(value):
    return [int(bit) for byte in value for bit in f"{byte:08b}"]


def bits_to_bytes(bits):
    return bytes(int("".join(str(int(b)) for b in bits[i:i+8]), 2)
                 for i in range(0, len(bits) - len(bits) % 8, 8))


def hamming74_encode(bits):
    bits = list(bits) + [0] * (-len(bits) % 4)
    result = []
    for i in range(0, len(bits), 4):
        a, b, c, d = bits[i:i+4]
        result.extend([a ^ b ^ d, a ^ c ^ d, a, b ^ c ^ d, b, c, d])
    return result


def hamming74_decode(bits):
    if len(bits) % 7:
        raise ValueError("Hamming(7,4) exige palavras completas")
    result, corrected = [], 0
    for i in range(0, len(bits), 7):
        code = list(bits[i:i+7])
        syndrome = (code[0] ^ code[2] ^ code[4] ^ code[6]) + 2 * (code[1] ^ code[2] ^ code[5] ^ code[6]) + 4 * (code[3] ^ code[4] ^ code[5] ^ code[6])
        if syndrome:
            code[syndrome - 1] ^= 1
            corrected += 1
        result.extend([code[2], code[4], code[5], code[6]])
    return result, corrected


def _basis():
    # Float32 basis and rounding deliberately match the original experiment.
    row = np.array([math.sqrt(2 / 8) * math.cos(math.pi * (2*x+1)*3/16) for x in range(8)], dtype=np.float32)
    col = np.array([math.sqrt(2 / 8) * math.cos(math.pi * (2*x+1)*2/16) for x in range(8)], dtype=np.float32)
    return np.outer(row, col)


PATTERN = _basis()


class SignatureTransform:
    def __init__(self, name):
        self.profile = PROFILES[name]
        p = self.profile
        payload = p.payload.encode("ascii")
        protected = payload + zlib.crc32(payload).to_bytes(4, "big") if p.ecc else payload
        self.encoded = hamming74_encode(bytes_to_bits(protected)) if p.ecc else bytes_to_bits(protected)
        self.bits = [bit for bit in self.encoded for _ in range(p.replicas)]
        self._shape = None
        self._positions = None
        self.lsb = None
        if p.with_lsb:
            from backend.attacks.lsb_attack import LSBAttack
            self.lsb = LSBAttack(mode="cloak", intensity=0.8, affect_bits=1, seed=22)

    def positions(self, frame):
        shape = frame.shape[:2]
        if shape != self._shape:
            rows, cols = shape[0] // 8, shape[1] // 8
            if rows * cols < len(self.bits):
                raise ValueError(f"Vídeo pequeno demais: perfil exige {len(self.bits)} blocos de 8×8 pixels")
            chosen = np.random.default_rng(self.profile.seed).permutation(rows * cols)[:len(self.bits)]
            self._positions = [(int(i // cols)*8, int(i % cols)*8) for i in chosen]
            self._shape = shape
        return self._positions

    def __call__(self, frame):
        positions = self.positions(frame)
        if self.lsb is not None:
            frame = self.lsb.perturb_frames([frame])[0]
        result = frame.astype(np.float32).copy()
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).astype(np.float32)
        q = self.profile.quant_step
        for (top, left), bit in zip(positions, self.bits):
            coefficient = float(np.sum(gray[top:top+8, left:left+8] * PATTERN))
            base = int(round(coefficient / q))
            if base % 2 != bit:
                base = min((base - 1, base + 1), key=lambda n: abs(n*q - coefficient))
            adjustment = (base*q - coefficient) * PATTERN
            result[top:top+8, left:left+8, :] += adjustment[:, :, None]
        return np.clip(np.rint(result), 0, 255).astype(np.uint8)

    def extract(self, frame):
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).astype(np.float32)
        return [int(round(float(np.sum(gray[t:t+8, l:l+8] * PATTERN)) / self.profile.quant_step)) % 2
                for t, l in self.positions(frame)]

    def evaluate_frames(self, frames):
        return self._evaluate_observations([self.extract(frame) for frame in frames])

    def _evaluate_observations(self, observations):
        observations = np.array(observations, dtype=np.uint8)
        if observations.size == 0:
            raise ValueError("Nenhum frame disponível para validar a assinatura")
        majority = (observations.sum(axis=0)*2 >= len(observations)).astype(np.uint8)
        replicas = self.profile.replicas
        extracted = (majority.reshape(-1, replicas).sum(axis=1)*2 >= replicas).astype(np.uint8).tolist()
        report = {
            "profile": self.profile.name,
            "parameters": profile_config(self.profile.name),
            "sample_count": len(observations),
            "encoded_bit_accuracy": round(float(np.mean(np.array(self.encoded) == extracted)), 6),
            "temporal_vote_consistency": round(float(np.mean(np.maximum(observations.mean(axis=0), 1-observations.mean(axis=0)))), 6),
            "spatial_replicas_per_bit": replicas,
            "scope": "delivered_file_signature_only",
        }
        decoded = extracted
        if self.profile.ecc:
            decoded, corrected = hamming74_decode(extracted)
            report["ecc_corrected_codewords"] = corrected
        raw = bits_to_bytes(decoded)
        payload = raw[:8]
        report.update(payload_recovered=payload.decode("ascii", errors="replace"),
                      payload_exact_match=payload == self.profile.payload.encode("ascii"))
        if self.profile.ecc:
            report["crc_valid"] = raw[8:12] == zlib.crc32(payload).to_bytes(4, "big")
        return report

    def evaluate_video(self, path, indices):
        # Accumulate bits, not 48 full-resolution frames, to bound peak RAM.
        cap = cv2.VideoCapture(str(path))
        wanted = set(indices)
        observations = []
        try:
            for index in range(max(wanted, default=-1) + 1):
                ok, frame = cap.read()
                if not ok:
                    break
                if index in wanted:
                    observations.append(self.extract(frame))
        finally:
            cap.release()
        if len(observations) != len(wanted) or not observations:
            raise ValueError("Não foi possível ler todos os frames de validação da assinatura")
        return self._evaluate_observations(observations)
