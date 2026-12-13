"""Leitura de uma barra (HP, DS, HP do alvo) por região + amostras de cor."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .color import match_mask
from .roi import bar_fill, crop


@dataclass
class BarReading:
    pct: float          # preenchimento estimado 0..100
    confidence: float   # 0..1
    pixel_pct: float    # % de pixels da região com a cor da barra
    ok: bool            # leitura utilizável
    detail: str


class BarReader:
    """cfg: roi, colors, tolerance, min_pixels_pct, [column_fill_ratio, gap_frac, min_confidence]."""

    def __init__(self, cfg):
        self.cfg = cfg

    def analyze(self, frame: np.ndarray):
        c = self.cfg
        region, _ = crop(frame, c["roi"])
        mask = match_mask(region, c.get("colors", []), c.get("tolerance", 30))
        pixel_pct = float((mask > 0).mean() * 100.0) if mask.size else 0.0
        text = None
        if region.size and region.ndim == 3:
            lo, hi = region.min(axis=2).astype(int), region.max(axis=2).astype(int)
            # texto branco/cinza claro (e o contorno escuro dele) sobre a barra
            text = (((lo > 140) & (hi - lo < 70)) | (hi < 25)) & (mask == 0)
        fill, conf = bar_fill(mask, c.get("column_fill_ratio", 0.3), c.get("gap_frac", 0.25), text)
        min_px = c.get("min_pixels_pct", 5.0)
        if not c.get("colors"):
            r = BarReading(0.0, 0.0, 0.0, False, "nenhuma cor configurada")
        elif pixel_pct < min_px:
            r = BarReading(fill * 100, conf, pixel_pct, False,
                           f"poucos pixels com a cor ({pixel_pct:.1f}% < {min_px:.1f}%): barra vazia, "
                           f"coberta ou região errada")
        elif conf < c.get("min_confidence", 0.5):
            r = BarReading(fill * 100, conf, pixel_pct, False, f"formato de barra pouco confiável (conf {conf:.2f})")
        else:
            r = BarReading(fill * 100, conf, pixel_pct, True, f"{fill * 100:.0f}% (conf {conf:.2f})")
        return r, region, mask

    def read(self, frame: np.ndarray) -> BarReading:
        return self.analyze(frame)[0]
