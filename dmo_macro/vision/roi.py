"""Utilitários de regiões relativas e de leitura de barras."""
from __future__ import annotations

import numpy as np


def roi_to_px(roi, shape) -> tuple[int, int, int, int]:
    h, w = shape[:2]
    x1, y1, x2, y2 = roi
    x1p, y1p = int(round(x1 * w)), int(round(y1 * h))
    x2p, y2p = int(round(x2 * w)), int(round(y2 * h))
    x2p = max(x2p, x1p + 1)
    y2p = max(y2p, y1p + 1)
    return max(0, x1p), max(0, y1p), min(x2p, w), min(y2p, h)


def px_to_roi(x1, y1, x2, y2, shape) -> list[float]:
    h, w = shape[:2]
    xa, xb = sorted((x1, x2))
    ya, yb = sorted((y1, y2))
    return [round(max(0.0, xa / w), 5), round(max(0.0, ya / h), 5),
            round(min(1.0, xb / w), 5), round(min(1.0, yb / h), 5)]


def crop(frame: np.ndarray, roi) -> tuple[np.ndarray, tuple[int, int]]:
    x1, y1, x2, y2 = roi_to_px(roi, frame.shape)
    return frame[y1:y2, x1:x2], (x1, y1)


def _close_gaps(cols: np.ndarray, max_gap: int) -> np.ndarray:
    """Preenche buracos curtos entre colunas preenchidas (ex.: números escritos sobre a barra)."""
    out = cols.copy()
    idx = np.nonzero(cols)[0]
    for a, b in zip(idx, idx[1:]):
        if 1 < b - a <= max_gap + 1:
            out[a:b] = True
    return out


def _drop_specks(cols: np.ndarray, edge: int = 4, min_gap: int = 3) -> np.ndarray:
    """Tira um pedacinho solto (1–2 colunas) colado na borda direita, separado do resto: a borda da barra
    brilhando fazia a barra parecer cheia (o buraco até ela era 'fechado' como se fosse texto)."""
    out = cols.copy()
    n = cols.size
    nz = np.nonzero(cols)[0]
    if nz.size == 0:
        return out
    j = int(nz.max()) + 1
    i = j
    while i > 0 and cols[i - 1]:
        i -= 1
    if j - i <= 2 and i >= n - edge:
        k = i
        while k > 0 and not cols[k - 1]:
            k -= 1
        if k > 0 and i - k >= min_gap:
            out[i:j] = False
    return out


def bar_fill(mask: np.ndarray, column_ratio: float = 0.3, gap_frac: float = 0.25,
             ignore: np.ndarray | None = None) -> tuple[float, float]:
    """Preenchimento (0..1) de uma barra horizontal que enche da esquerda
    para a direita, e a confiança da leitura (0..1).

    Colunas com fração de pixels aceitos >= column_ratio contam como
    preenchidas; buracos de até gap_frac da largura são tolerados (texto
    sobre a barra). Confiança alta = colunas contíguas a partir da esquerda.
    """
    if mask.size == 0:
        return 0.0, 0.0
    hit = (mask > 0)
    if ignore is not None and ignore.shape == mask.shape:
        # pixels do texto escrito sobre a barra não contam nem como cheios nem como vazios
        valid = (~ignore).sum(axis=0)
        frac = np.where(valid >= 2, hit.sum(axis=0) / np.maximum(valid, 1), 0.0)
        cols = (frac >= column_ratio) & (hit.sum(axis=0) >= 1)
    else:
        cols = hit.mean(axis=0) >= column_ratio
    n = cols.size
    if not cols.any():
        return 0.0, 0.0
    cols = _drop_specks(cols)
    if not cols.any():
        return 0.0, 0.0
    cols = _close_gaps(cols, max(2, int(gap_frac * n)))
    nz = np.nonzero(cols)[0]
    first, last = int(nz.min()), int(nz.max()) + 1
    fill = last / n
    contiguity = cols[:last].sum() / last
    left_anchor = 1.0 if first <= max(2, int(0.08 * n)) else 0.4
    return float(fill), float(np.clip(contiguity * left_anchor, 0.0, 1.0))
