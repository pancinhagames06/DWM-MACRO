"""Localiza um botão da interface (ex.: "Re-Enter" da dungeon) por uma imagem de referência.

A imagem é recortada pelo usuário na própria interface do macro. A busca é em
tons de cinza, em várias escalas (a interface muda de tamanho com a resolução):
primeiro em meia resolução, depois refinada em resolução cheia perto do melhor ponto.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np


@dataclass
class ButtonMatch:
    found: bool
    score: float
    center: tuple[int, int] | None = None
    box: tuple[int, int, int, int] | None = None   # x, y, w, h
    scale: float = 1.0
    detail: str = ""


def _gray(img: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img


class ButtonFinder:
    def __init__(self, template: np.ndarray | None, threshold: float = 0.8, scale_min: float = 0.8,
                 scale_max: float = 1.25):
        self.template = None if template is None else _gray(template)
        self.threshold = float(threshold)
        self.scale_min, self.scale_max = float(scale_min), float(scale_max)
        self.last: ButtonMatch | None = None     # onde o botão apareceu da última vez

    @classmethod
    def from_file(cls, path, threshold=0.8, scale_min=0.8, scale_max=1.25) -> "ButtonFinder":
        p = Path(path)
        tpl = cv2.imread(str(p), cv2.IMREAD_COLOR) if p.is_file() else None
        return cls(tpl, threshold, scale_min, scale_max)

    @property
    def ready(self) -> bool:
        return self.template is not None and self.template.size > 0

    def find_local(self, frame: np.ndarray, pad: int = 40) -> ButtonMatch | None:
        """Busca rápida (<1 ms) só em volta de onde o botão apareceu da última vez.
        None = ainda não há posição conhecida."""
        if not self.ready or self.last is None or self.last.box is None:
            return None
        g = _gray(frame)
        x, y, w, h = self.last.box
        xa, ya = max(0, x - pad), max(0, y - pad)
        xb, yb = min(g.shape[1], x + w + pad), min(g.shape[0], y + h + pad)
        roi = g[ya:yb, xa:xb]
        t = self.template if (w, h) == self.template.shape[1::-1] else \
            cv2.resize(self.template, (w, h), interpolation=cv2.INTER_AREA)
        if roi.shape[0] < h or roi.shape[1] < w:
            return ButtonMatch(False, 0.0, detail="fora da tela")
        r = cv2.matchTemplate(roi, t, cv2.TM_CCOEFF_NORMED)
        _, mx, _, loc = cv2.minMaxLoc(r)
        bx, by = xa + loc[0], ya + loc[1]
        found = mx >= self.threshold
        m = ButtonMatch(found, float(mx), (bx + w // 2, by + h // 2), (bx, by, w, h), self.last.scale,
                        f"semelhança {mx:.2f} (mínimo {self.threshold:.2f}), busca rápida")
        if found:
            self.last = m
        return m

    def find_fast(self, frame: np.ndarray) -> ButtonMatch:
        """Busca rápida no último lugar conhecido; se não achar lá, busca na tela toda."""
        m = self.find_local(frame)
        if m is not None and m.found:
            return m
        return self.find(frame)

    def find(self, frame: np.ndarray) -> ButtonMatch:
        if not self.ready:
            return ButtonMatch(False, 0.0, detail="imagem do botão não cadastrada")
        g = _gray(frame)
        th, tw = self.template.shape[:2]
        # 1) busca grossa em meia resolução
        half = cv2.resize(g, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        best = (-1.0, 1.0, (0, 0))
        for s in np.arange(self.scale_min, self.scale_max + 1e-6, 0.05):
            w, h = int(tw * s * 0.5), int(th * s * 0.5)
            if w < 6 or h < 4 or w >= half.shape[1] or h >= half.shape[0]:
                continue
            t = cv2.resize(self.template, (w, h), interpolation=cv2.INTER_AREA)
            r = cv2.matchTemplate(half, t, cv2.TM_CCOEFF_NORMED)
            _, mx, _, loc = cv2.minMaxLoc(r)
            if mx > best[0]:
                best = (mx, float(s), (loc[0] * 2, loc[1] * 2))
        if best[0] < 0:
            return ButtonMatch(False, 0.0, detail="imagem do botão maior que a tela")
        # 2) refino em resolução cheia perto do melhor ponto
        _, s0, (x0, y0) = best
        top = (best[0], s0, (x0, y0), (int(tw * s0), int(th * s0)))
        for s in np.arange(s0 - 0.04, s0 + 0.041, 0.01):
            w, h = int(tw * s), int(th * s)
            if w < 6 or h < 4:
                continue
            pad = 12
            xa, ya = max(0, x0 - pad), max(0, y0 - pad)
            xb, yb = min(g.shape[1], x0 + w + pad), min(g.shape[0], y0 + h + pad)
            roi = g[ya:yb, xa:xb]
            if roi.shape[0] < h or roi.shape[1] < w:
                continue
            t = cv2.resize(self.template, (w, h), interpolation=cv2.INTER_AREA)
            r = cv2.matchTemplate(roi, t, cv2.TM_CCOEFF_NORMED)
            _, mx, _, loc = cv2.minMaxLoc(r)
            if mx > top[0]:
                top = (mx, float(s), (xa + loc[0], ya + loc[1]), (w, h))
        score, s, (x, y), (w, h) = top
        found = score >= self.threshold
        m = ButtonMatch(found, float(score), (x + w // 2, y + h // 2), (x, y, w, h), s,
                        f"semelhança {score:.2f} (mínimo {self.threshold:.2f}), escala {s:.2f}")
        if found:
            self.last = m
        return m
