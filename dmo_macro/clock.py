"""Relógio abstrato: o real usa time.monotonic/sleep; o simulado avança um
tempo virtual (permite testes rápidos e reproduzíveis)."""
from __future__ import annotations

import time
from typing import Callable


class RealClock:
    def now(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        if seconds > 0:
            time.sleep(seconds)


class SimClock:
    """Tempo virtual. Cada sleep avança o tempo e notifica os ouvintes
    (o jogo simulado usa isso para integrar movimento e combate)."""

    def __init__(self, start: float = 0.0, max_tick: float = 0.05):
        self._t = start
        self.max_tick = max_tick
        self._listeners: list[Callable[[float, float], None]] = []

    def add_listener(self, fn: Callable[[float, float], None]) -> None:
        self._listeners.append(fn)

    def now(self) -> float:
        return self._t

    def sleep(self, seconds: float) -> None:
        remaining = max(0.0, seconds)
        while remaining > 1e-9:
            dt = min(self.max_tick, remaining)
            self._t += dt
            remaining -= dt
            for fn in self._listeners:
                fn(self._t, dt)
