"""Estimativa de deslocamento do cenário entre capturas (correlação de fase)
e semelhança com a imagem de referência da origem do ninho."""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from .roi import crop


@dataclass
class Motion:
    dx: float  # deslocamento do cenário em px da captura original
    dy: float
    response: float  # 0..1 (qualidade da correlação)

    @property
    def magnitude(self) -> float:
        return float(np.hypot(self.dx, self.dy))


class MotionEstimator:
    def __init__(self, roi, downscale: float = 0.35, min_response: float = 0.08):
        self.roi = roi
        self.downscale = downscale
        self.min_response = min_response
        self._prev: np.ndarray | None = None
        self._win: np.ndarray | None = None

    def _prep(self, frame: np.ndarray) -> np.ndarray:
        region, _ = crop(frame, self.roi)
        g = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY)
        g = cv2.resize(g, None, fx=self.downscale, fy=self.downscale, interpolation=cv2.INTER_AREA)
        g = g.astype(np.float32)
        g -= g.mean()
        if self._win is None or self._win.shape != g.shape[::-1]:
            self._win = cv2.createHanningWindow(g.shape[::-1], cv2.CV_32F)
        return g

    def reset(self) -> None:
        self._prev = None

    def update(self, frame: np.ndarray) -> Motion | None:
        cur = self._prep(frame)
        prev, self._prev = self._prev, cur
        if prev is None or prev.shape != cur.shape:
            return None
        (dx, dy), resp = cv2.phaseCorrelate(prev, cur, self._win)
        s = 1.0 / self.downscale
        return Motion(float(dx * s), float(dy * s), float(resp))

    def reliable(self, m: Motion | None) -> bool:
        return m is not None and m.response >= self.min_response


def similarity(a: np.ndarray, b: np.ndarray, roi) -> float:
    """Semelhança 0..1 entre duas capturas (região central, escala reduzida)."""
    ra, _ = crop(a, roi)
    rb, _ = crop(b, roi)
    if ra.shape != rb.shape:
        rb = cv2.resize(rb, (ra.shape[1], ra.shape[0]))
    ga = cv2.resize(cv2.cvtColor(ra, cv2.COLOR_BGR2GRAY), None, fx=0.25, fy=0.25)
    gb = cv2.resize(cv2.cvtColor(rb, cv2.COLOR_BGR2GRAY), None, fx=0.25, fy=0.25)
    res = cv2.matchTemplate(ga, gb, cv2.TM_CCOEFF_NORMED)
    return float(max(0.0, res.max()))
