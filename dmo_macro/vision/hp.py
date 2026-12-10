"""Acompanhamento do HP do Digimon (barra vermelha no canto superior esquerdo).

- lê a barra com BarReader (região + cores do conta-gotas);
- suaviza com média móvel exponencial;
- histórico para medir quedas numa janela de tempo;
- 'queda' e 'HP baixo' só após N leituras seguidas confirmarem.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import numpy as np

from .bars import BarReader


@dataclass
class HPReading:
    raw_pct: float
    smoothed_pct: float
    confidence: float
    ok: bool


@dataclass
class HPEvaluation:
    event: str  # "none" | "drop" | "low"
    smoothed_pct: float
    drop_pct: float
    detail: str


class HPMonitor:
    def __init__(self, rules_cfg, bar_cfg):
        self.cfg = rules_cfg
        self.reader = BarReader(bar_cfg)
        self.smoothed: float | None = None
        self.history: deque[tuple[float, float]] = deque(maxlen=200)
        self._drop_streak = 0
        self._low_streak = 0
        self._last_t = 0.0
        self.last: HPReading | None = None

    def reset_baseline(self) -> None:
        self.history.clear()
        if self.smoothed is not None:
            self.history.append((self._last_t, self.smoothed))
        self._drop_streak = 0

    def _low_limit(self) -> float:
        return self.cfg.min_hp_pct + self.cfg.get("safety_margin_pct", 0.0)

    def update(self, raw_pct: float, conf: float, ok: bool, t: float) -> HPReading:
        c = self.cfg
        if ok:
            a = c.get("ema_alpha", 0.4)
            self.smoothed = raw_pct if self.smoothed is None else a * raw_pct + (1 - a) * self.smoothed
            self.history.append((t, self.smoothed))
            self._last_t = t
            # confirmações contadas por leitura válida
            window = [v for (ts, v) in self.history if t - ts <= c.get("drop_window_s", 3.0)]
            drop = (max(window) if window else self.smoothed) - self.smoothed
            self._low_streak = self._low_streak + 1 if self.smoothed < self._low_limit() else 0
            self._drop_streak = self._drop_streak + 1 if drop >= c.drop_threshold_pct else 0
        self.last = HPReading(raw_pct, self.smoothed if self.smoothed is not None else raw_pct, conf, ok)
        return self.last

    def read(self, frame: np.ndarray, t: float) -> HPReading:
        r = self.reader.read(frame)
        if (not r.ok and r.pixel_pct < self.reader.cfg.get("min_pixels_pct", 5.0)
                and self.smoothed is not None and self.smoothed < self._low_limit() + 10.0):
            # a barra sumiu logo depois de leituras baixas: está quase vazia, não "ilegível"
            return self.update(r.pct, 0.5, True, t)
        return self.update(r.pct, r.confidence, r.ok, t)

    def evaluate(self, t: float) -> HPEvaluation:
        c = self.cfg
        if self.smoothed is None or self.last is None or not self.last.ok:
            return HPEvaluation("none", self.smoothed or 0.0, 0.0, "leitura de HP indisponível/baixa confiança")
        cur = self.smoothed
        window = [v for (ts, v) in self.history if t - ts <= c.get("drop_window_s", 3.0)]
        drop = (max(window) if window else cur) - cur
        n = c.confirm_frames
        if self._low_streak >= n:
            return HPEvaluation("low", cur, drop, f"HP {cur:.1f}% < limite {self._low_limit():.1f}% "
                                                    f"({self._low_streak} leituras)")
        if self._drop_streak >= n:
            return HPEvaluation("drop", cur, drop, f"queda de {drop:.1f} pontos em {c.get('drop_window_s', 3.0)}s "
                                                     f"({self._drop_streak} leituras)")
        return HPEvaluation("none", cur, drop, "estável")
