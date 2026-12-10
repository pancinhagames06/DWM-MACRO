"""Rastreamento de candidatos entre capturas consecutivas.

Associa detecções a trilhas pelo centro mais próximo (compensando o
deslocamento global da câmera), para não contar o mesmo monstro várias
vezes e para exigir algumas aparições antes de confirmar um candidato.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .monsters import Detection


@dataclass
class Track:
    track_id: int
    det: Detection
    cx: float
    cy: float
    hits: int = 1
    missed: int = 0
    confidence: float = 0.0
    history: list[float] = field(default_factory=list)


class CandidateTracker:
    def __init__(self, max_match_dist_frac: float = 0.08, min_hits: int = 2, max_missed: int = 3):
        self.max_match_dist_frac = max_match_dist_frac
        self.min_hits = min_hits
        self.max_missed = max_missed
        self.tracks: list[Track] = []
        self._next_id = 1

    def reset(self) -> None:
        self.tracks.clear()

    def update(self, dets: list[Detection], frame_shape, camera_shift: tuple[float, float] = (0.0, 0.0)) -> list[Track]:
        h, w = frame_shape[:2]
        max_d = self.max_match_dist_frac * float(np.hypot(w, h))
        sx, sy = camera_shift
        # previsão: o cenário (e os monstros parados) se desloca junto com a câmera
        for t in self.tracks:
            t.cx += sx
            t.cy += sy
        unmatched = list(range(len(dets)))
        pairs = []
        for ti, t in enumerate(self.tracks):
            for di in unmatched:
                cx, cy = dets[di].center
                d = float(np.hypot(cx - t.cx, cy - t.cy))
                if d <= max_d:
                    pairs.append((d, ti, di))
        pairs.sort()
        used_t, used_d = set(), set()
        for d, ti, di in pairs:
            if ti in used_t or di in used_d:
                continue
            used_t.add(ti)
            used_d.add(di)
            t = self.tracks[ti]
            det = dets[di]
            t.det = det
            t.cx, t.cy = det.center
            t.hits += 1
            t.missed = 0
            t.history = (t.history + [det.confidence])[-8:]
            t.confidence = float(np.mean(t.history))
        for ti, t in enumerate(self.tracks):
            if ti not in used_t:
                t.missed += 1
        self.tracks = [t for t in self.tracks if t.missed <= self.max_missed]
        for di, det in enumerate(dets):
            if di not in used_d:
                cx, cy = det.center
                self.tracks.append(Track(self._next_id, det, cx, cy, confidence=det.confidence,
                                         history=[det.confidence]))
                self._next_id += 1
        return self.confirmed()

    def confirmed(self) -> list[Track]:
        return [t for t in self.tracks if t.hits >= self.min_hits and t.missed == 0]
