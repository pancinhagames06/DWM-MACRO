"""Detecção visual de monstros.

Dois modos (configuráveis na interface, aba Monstros):
  barra  — procura a barrinha de HP que o jogo desenha sob o nome de cada
           monstro (no DMO ela tem a mesma cor laranja para todos). Usa
           abertura morfológica horizontal para separar a barra do corpo do
           monstro e filtra por largura/altura em pixels. É o padrão.
  mancha — segmenta pela cor do corpo do monstro e filtra por área,
           proporção e solidez (útil se as barras não aparecerem).
Templates PNG opcionais (templates/monsters) somam-se aos dois modos.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from ..logging_setup import get_logger
from .color import match_mask
from .roi import crop, roi_to_px

log = get_logger("monsters")


@dataclass
class Detection:
    x: int
    y: int
    w: int
    h: int
    confidence: float
    source: str = "cor"
    label: str = ""

    @property
    def center(self) -> tuple[float, float]:
        return self.x + self.w / 2.0, self.y + self.h / 2.0

    def iou(self, other: "Detection") -> float:
        ax2, ay2 = self.x + self.w, self.y + self.h
        bx2, by2 = other.x + other.w, other.y + other.h
        ix = max(0, min(ax2, bx2) - max(self.x, other.x))
        iy = max(0, min(ay2, by2) - max(self.y, other.y))
        inter = ix * iy
        union = self.w * self.h + other.w * other.h - inter
        return inter / union if union > 0 else 0.0


class MonsterDetector:
    def __init__(self, cfg):
        self.cfg = cfg
        self.templates: list[tuple[str, np.ndarray]] = []
        tdir = cfg.get("templates_dir")
        if tdir and Path(tdir).is_dir():
            for p in sorted(Path(tdir).glob("*.png")):
                img = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
                if img is not None and img.size:
                    self.templates.append((p.stem, img))
            if self.templates:
                log.info("templates de monstros carregados: %d", len(self.templates))

    def color_mask(self, frame: np.ndarray) -> tuple[np.ndarray, tuple[int, int]]:
        """Máscara de cor dentro da ROI, já sem as regiões excluídas."""
        c = self.cfg
        region, (ox, oy) = crop(frame, c["roi"])
        mask = match_mask(region, c.get("colors", []), c.get("tolerance", 20))
        for ex in c.get("exclude_rois", []) or []:
            x1, y1, x2, y2 = roi_to_px(ex, frame.shape)
            x1, x2 = max(0, x1 - ox), max(0, x2 - ox)
            y1, y2 = max(0, y1 - oy), max(0, y2 - oy)
            mask[y1:y2, x1:x2] = 0
        return mask, (ox, oy)

    # ------------------------------------------------------------ modo barra
    def _bar_candidates(self, frame) -> tuple[list[Detection], np.ndarray]:
        b = self.cfg.get("bar", {})
        mask, (ox, oy) = self.color_mask(frame)
        k = max(3, int(b.get("open_len_px", 21)))
        clean = cv2.morphologyEx(mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (k, 1)))
        n, _lab, st, _cen = cv2.connectedComponentsWithStats(clean)
        out: list[Detection] = []
        min_w, max_w = b.get("min_w_px", 25), b.get("max_w_px", 90)
        min_h, max_h = b.get("min_h_px", 2), b.get("max_h_px", 10)
        for i in range(1, n):
            x, y, w, h, area = (int(v) for v in st[i])
            if not (min_w <= w <= max_w and min_h <= h <= max_h):
                continue
            fill = area / float(w * h)
            mid_h = (min_h + max_h) / 2.0
            h_score = 1.0 - min(1.0, abs(h - mid_h) / max(1.0, (max_h - min_h)))
            conf = float(np.clip(0.6 * fill + 0.4 * (0.5 + 0.5 * h_score), 0.0, 1.0))
            out.append(Detection(x + ox, y + oy, w, h, conf, "barra", "barra de nome"))
        return out, clean

    # ------------------------------------------------------------ modo mancha
    def _blob_candidates(self, frame) -> tuple[list[Detection], np.ndarray]:
        bc = self.cfg.get("blob", {})
        mask, (ox, oy) = self.color_mask(frame)
        k = int(bc.get("morph_kernel", 5))
        if k > 1:
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
            mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
            mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
        frame_area = frame.shape[0] * frame.shape[1]
        lo_a, hi_a = bc.get("min_area_frac", 0.0008), bc.get("max_area_frac", 0.05)
        lo_r, hi_r = bc.get("min_aspect", 0.35), bc.get("max_aspect", 2.8)
        min_sol = bc.get("min_solidity", 0.55)
        out: list[Detection] = []
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for cnt in contours:
            area = cv2.contourArea(cnt)
            frac = area / frame_area
            if frac < lo_a or frac > hi_a:
                continue
            x, y, w, h = cv2.boundingRect(cnt)
            aspect = w / float(h)
            if aspect < lo_r or aspect > hi_r:
                continue
            solidity = area / (cv2.contourArea(cv2.convexHull(cnt)) or 1.0)
            if solidity < min_sol:
                continue
            fill = area / float(w * h)
            mid = (np.log(lo_a) + np.log(hi_a)) / 2
            area_score = 1.0 - min(1.0, abs(np.log(frac) - mid) / ((np.log(hi_a) - np.log(lo_a)) / 2 + 1e-9)) * 0.6
            solid_score = (solidity - min_sol) / (1.0 - min_sol + 1e-9)
            conf = float(np.clip(0.35 * area_score + 0.35 * solid_score + 0.30 * min(1.0, fill / 0.75), 0, 1))
            out.append(Detection(x + ox, y + oy, w, h, conf, "mancha", "cor do corpo"))
        return out, mask

    # ------------------------------------------------------------ templates
    def _template_candidates(self, frame: np.ndarray) -> list[Detection]:
        if not self.templates:
            return []
        c = self.cfg
        region, (ox, oy) = crop(frame, c["roi"])
        gray = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY)
        out: list[Detection] = []
        for name, tpl in self.templates:
            for s in c.get("template_scales", [1.0]):
                t = cv2.resize(tpl, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
                if t.shape[0] >= gray.shape[0] or t.shape[1] >= gray.shape[1]:
                    continue
                res = cv2.matchTemplate(gray, t, cv2.TM_CCOEFF_NORMED)
                ys, xs = np.where(res >= c.get("template_threshold", 0.72))
                for x, y in zip(xs, ys):
                    out.append(Detection(int(x + ox), int(y + oy), t.shape[1], t.shape[0],
                                         float(res[y, x]), "template", name))
        return out

    # ------------------------------------------------------------ público
    def analyze(self, frame: np.ndarray) -> tuple[list[Detection], np.ndarray]:
        """Detecções finais + máscara usada (para a pré-visualização da interface)."""
        if self.cfg.get("mode", "barra") == "mancha":
            cands, mask = self._blob_candidates(frame)
        else:
            cands, mask = self._bar_candidates(frame)
        cands += self._template_candidates(frame)
        merged = self._nms(cands, 0.3)
        kept = [d for d in merged if d.confidence >= self.cfg.get("min_confidence", 0.55)]
        log.debug("detecção (%s): %d brutos, %d após NMS, %d aceitos", self.cfg.get("mode", "barra"),
                  len(cands), len(merged), len(kept))
        return kept, mask

    def detect(self, frame: np.ndarray) -> list[Detection]:
        return self.analyze(frame)[0]

    @staticmethod
    def _nms(dets: list[Detection], iou_thr: float) -> list[Detection]:
        dets = sorted(dets, key=lambda d: d.confidence, reverse=True)
        keep: list[Detection] = []
        for d in dets:
            dup = next((k for k in keep if k.iou(d) > iou_thr), None)
            if dup is None:
                keep.append(d)
            elif dup.source != d.source:
                dup.confidence = float(min(1.0, dup.confidence + 0.15))
                dup.source = f"{dup.source}+{d.source}"
        return keep
