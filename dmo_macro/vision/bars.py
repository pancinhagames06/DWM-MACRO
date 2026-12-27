"""Leitura de uma barra (HP, DS, HP do alvo) por região + amostras de cor."""
from __future__ import annotations

from dataclasses import dataclass

import cv2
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
        mask = self._hue_guard(region, mask)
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
        elif pixel_pct < min_px and 0 < fill * 100 <= float(c.get("low_fill_max_pct", 30.0)) \
                and conf >= max(0.8, c.get("min_confidence", 0.5)):
            # barra BAIXA (ex.: DS 8%): pouca cor na região é justamente o que se quer detectar — vale se o
            # pedaço cheio começa na esquerda e é contínuo. Antes isso virava "barra vazia/coberta" e o item
            # de DS/HP nunca era usado na hora em que mais precisava.
            r = BarReading(fill * 100, conf, pixel_pct, True, f"{fill * 100:.0f}% (barra baixa, conf {conf:.2f})")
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

    def _hue_guard(self, region: np.ndarray, mask: np.ndarray) -> np.ndarray:
        """Só aceita pixels com o MATIZ das cores calibradas. A parte vazia da barra de HP do Digimon pulsa
        num vermelho-arroxeado escuro (ex.: BGR 47,29,106) que cabe na tolerância de cor do vermelho escuro
        calibrado (BGR 24,34,129) — sem isso a barra era lida cheia (99%) uma vez por segundo."""
        cols = self.cfg.get("colors") or []
        if not cols or region.size == 0 or region.ndim != 3 or not self.cfg.get("hue_guard", True):
            return mask
        hues, sats = [], []
        for h in cols:
            h = h.lstrip("#")
            if len(h) != 6:
                return mask
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
            hv = cv2.cvtColor(np.uint8([[[b, g, r]]]), cv2.COLOR_BGR2HSV)[0, 0]
            if hv[1] < 60:                     # cor quase cinza: matiz não diz nada
                return mask
            hues.append(int(hv[0]))
            sats.append(int(hv[1]))
        margin = int(self.cfg.get("hue_margin", 8))
        hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
        hh = hsv[..., 0].astype(np.int16)
        ok = np.zeros(hh.shape, bool)
        for hv in hues:
            d = np.abs(hh - hv)
            d = np.minimum(d, 180 - d)          # matiz é circular
            ok |= d <= margin
        ok &= hsv[..., 1] >= max(0, min(sats) - int(self.cfg.get("sat_margin", 55)))
        out = mask.copy()
        out[~ok] = 0
        return out
