"""Correspondência de cores por amostras + tolerância (modelo do conta-gotas).

Um pixel é aceito se, para alguma amostra, a maior diferença entre canais
(R, G ou B) for <= tolerância (0-255). As amostras são guardadas como
"#rrggbb" na configuração.
"""
from __future__ import annotations

import base64

import cv2
import numpy as np


def hex_to_bgr(h: str) -> tuple[int, int, int]:
    h = str(h).strip().lstrip("#")
    if len(h) != 6:
        raise ValueError(f"cor inválida: {h!r} (use #rrggbb)")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return b, g, r


def bgr_to_hex(bgr) -> str:
    b, g, r = (int(v) for v in bgr[:3])
    return f"#{r:02x}{g:02x}{b:02x}"


def match_mask(bgr: np.ndarray, colors, tolerance: int) -> np.ndarray:
    """Máscara uint8 (0/255) dos pixels que correspondem a alguma amostra."""
    if bgr.size == 0 or not colors:
        return np.zeros(bgr.shape[:2], np.uint8)
    a = bgr.astype(np.int16)
    m = np.zeros(bgr.shape[:2], bool)
    tol = int(tolerance)
    for c in colors:
        s = np.array(hex_to_bgr(c), np.int16)
        m |= np.abs(a - s).max(axis=2) <= tol
    return m.astype(np.uint8) * 255


def mask_preview(bgr: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Imagem para a interface: pixels aceitos em cor original, demais escurecidos."""
    out = (bgr.astype(np.float32) * 0.15).astype(np.uint8)
    out[mask > 0] = bgr[mask > 0]
    edge = mask > 0
    out[edge, 1] = np.maximum(out[edge, 1], 80)
    return out


def fit_image(bgr: np.ndarray, max_w: int, max_h: int, upscale: bool = True) -> tuple[np.ndarray, float]:
    h, w = bgr.shape[:2]
    if h == 0 or w == 0:
        return bgr, 1.0
    s = min(max_w / w, max_h / h)
    if not upscale:
        s = min(1.0, s)
    interp = cv2.INTER_NEAREST if s > 1 else cv2.INTER_AREA
    out = cv2.resize(bgr, (max(1, int(w * s)), max(1, int(h * s))), interpolation=interp)
    return out, s


def png_base64(bgr: np.ndarray) -> str:
    ok, buf = cv2.imencode(".png", bgr)
    if not ok:
        raise ValueError("falha ao codificar PNG")
    return base64.b64encode(buf.tobytes()).decode("ascii")
