"""Estimativa de posição e patrulha dentro do ninho.

Unidades: 1 unidade ≈ distância percorrida em 1 s segurando uma tecla de
movimento (calibrável). A posição é estimada combinando:
  - histórico dos comandos enviados (dead reckoning);
  - deslocamento visual do cenário medido entre capturas (a câmera segue o
    personagem, então o cenário se move no sentido oposto);
  - detecção de bloqueio (comando enviado mas cenário quase parado → colisão);
  - reconhecimento da imagem da origem para zerar o erro acumulado.
A incerteza cresce a cada passo sem confirmação; acima do limite, os passos
ficam curtos e a patrulha volta gradualmente ao centro.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .logging_setup import get_logger

log = get_logger("nav")

DIRECTIONS = ("forward", "backward", "left", "right")


@dataclass
class StepPlan:
    direction: str
    duration: float
    reason: str


@dataclass
class StepResult:
    direction: str
    duration: float
    expected: tuple[float, float]
    applied: tuple[float, float]
    blocked: bool
    visual: bool


class PositionEstimator:
    def __init__(self, cfg):
        self.cfg = cfg
        self.x = 0.0
        self.y = 0.0
        self.uncertainty = 0.0
        self.total_commanded = 0.0

    def reset_origin(self) -> None:
        self.x = self.y = 0.0
        self.uncertainty = 0.0

    @property
    def distance(self) -> float:
        return math.hypot(self.x, self.y)

    def apply_step(self, direction: str, duration: float, visual_shift: tuple[float, float] | None) -> StepResult:
        """visual_shift: deslocamento do cenário (dx, dy) em px, ou None se não confiável."""
        c = self.cfg
        vx, vy = c.direction_vectors[direction]
        ex, ey = vx * duration, vy * duration
        self.total_commanded += duration
        blocked = False
        visual = False
        if visual_shift is not None and c.get("use_visual_motion", True):
            ppu = float(c.px_per_unit)
            # personagem → direita = cenário ← esquerda; personagem → frente = cenário ↓
            ox, oy = -visual_shift[0] / ppu, visual_shift[1] / ppu
            expected_len = math.hypot(ex, ey)
            observed_along = (ox * ex + oy * ey) / expected_len if expected_len > 0 else 0.0
            ratio = observed_along / expected_len if expected_len > 0 else 0.0
            visual = True
            if ratio < c.get("blocked_ratio", 0.25):
                blocked = True
                ax, ay = ex * max(0.0, ratio), ey * max(0.0, ratio)
                self.uncertainty += 0.05
            else:
                # confia na medida visual (limitada a 1.5x o esperado)
                scale = min(ratio, 1.5)
                ax, ay = ex * scale, ey * scale
                self.uncertainty += 0.02 * duration
        else:
            ax, ay = ex, ey
            self.uncertainty += c.get("uncertainty_per_unit", 0.15) * duration
        self.x += ax
        self.y += ay
        return StepResult(direction, duration, (ex, ey), (ax, ay), blocked, visual)

    def origin_recognized(self) -> None:
        """A captura atual corresponde à imagem da origem: zera o erro."""
        if self.distance > 0.01 or self.uncertainty > 0.01:
            log.info("origem reconhecida visualmente: posição (%.2f, %.2f) e incerteza %.2f zeradas",
                     self.x, self.y, self.uncertainty)
        self.x = self.y = 0.0
        self.uncertainty = 0.0


class PatrolPlanner:
    """Gera uma sequência de células da grade dentro do raio do ninho e
    escolhe passos curtos em direção à próxima célula, com memória das
    células visitadas e das direções bloqueadas."""

    def __init__(self, cfg, estimator: PositionEstimator):
        self.cfg = cfg
        self.est = estimator
        self.visited: dict[tuple[int, int], float] = {}
        self.blocked_dirs: dict[tuple[int, int], set[str]] = {}
        self.order = self._build_order()
        self.target_cell: tuple[int, int] | None = None
        self.returning = False

    # --------------------------------------------------------------- grade
    def _cell_of(self, x: float, y: float) -> tuple[int, int]:
        cs = self.cfg.cell_size
        return int(round(x / cs)), int(round(y / cs))

    def _center(self, cell) -> tuple[float, float]:
        cs = self.cfg.cell_size
        return cell[0] * cs, cell[1] * cs

    def _inside(self, cell) -> bool:
        cx, cy = self._center(cell)
        return math.hypot(cx, cy) <= self.cfg.nest_radius - self.cfg.get("boundary_margin", 0.0) + 1e-9

    def _build_order(self) -> list[tuple[int, int]]:
        r = int(math.ceil(self.cfg.nest_radius / self.cfg.cell_size))
        cells: list[tuple[int, int]] = []
        if self.cfg.pattern == "sweep":
            for j in range(-r, r + 1):
                row = list(range(-r, r + 1))
                if (j + r) % 2:
                    row.reverse()
                cells += [(i, j) for i in row]
        else:  # espiral quadrada a partir do centro
            x = y = 0
            cells.append((0, 0))
            step, d = 1, 0
            moves = [(1, 0), (0, 1), (-1, 0), (0, -1)]
            while max(abs(x), abs(y)) <= r:
                for _ in range(2):
                    dx, dy = moves[d % 4]
                    for _ in range(step):
                        x, y = x + dx, y + dy
                        cells.append((x, y))
                    d += 1
                step += 1
        return [c for c in cells if self._inside(c)]

    def mark_visited(self, now: float) -> None:
        self.visited[self._cell_of(self.est.x, self.est.y)] = now

    def _next_cell(self, now: float) -> tuple[int, int]:
        revisit = self.cfg.get("revisit_after_s", 60.0)
        for cell in self.order:
            t = self.visited.get(cell)
            if t is None or now - t >= revisit:
                if cell != self._cell_of(self.est.x, self.est.y):
                    return cell
        # tudo visitado recentemente: a mais antiga
        return min(self.order, key=lambda c: self.visited.get(c, -1e9))

    # --------------------------------------------------------------- passos
    def plan_step(self, now: float) -> StepPlan:
        c = self.cfg
        est = self.est
        self.mark_visited(now)
        uncertain = est.uncertainty > c.max_uncertainty
        near_edge = est.distance >= c.nest_radius - c.get("boundary_margin", 0.0)
        if uncertain or near_edge or est.distance > c.nest_radius:
            self.returning = True
        if self.returning and est.distance <= max(c.cell_size * 0.75, 0.5):
            self.returning = False
            self.target_cell = None

        if self.returning:
            tx, ty = 0.0, 0.0
            reason = ("incerteza alta (%.2f)" % est.uncertainty) if uncertain else \
                     ("limite do ninho (dist %.2f / raio %.2f)" % (est.distance, c.nest_radius))
            reason = "retornando ao centro: " + reason
        else:
            if self.target_cell is None or self._cell_of(est.x, est.y) == self.target_cell:
                self.target_cell = self._next_cell(now)
            tx, ty = self._center(self.target_cell)
            reason = f"patrulha → célula {self.target_cell}"

        dx, dy = tx - est.x, ty - est.y
        direction = self._choose_direction(dx, dy)
        dist = abs(dx) if direction in ("left", "right") else abs(dy)
        base = c.min_step_duration_s if uncertain else c.step_duration_s
        duration = max(c.min_step_duration_s, min(base, dist if dist > 0.05 else base))
        # nunca planejar um passo que, pelo estimado, saia do raio
        vx, vy = c.direction_vectors[direction]
        nx, ny = est.x + vx * duration, est.y + vy * duration
        if math.hypot(nx, ny) > c.nest_radius and not self.returning:
            direction = self._choose_direction(-est.x, -est.y)
            duration = c.min_step_duration_s
            reason += " (ajustado para não sair do raio)"
        return StepPlan(direction, duration, reason)

    def _choose_direction(self, dx: float, dy: float) -> str:
        c = self.cfg
        cell = self._cell_of(self.est.x, self.est.y)
        blocked = self.blocked_dirs.get(cell, set())
        scored = []
        for d in DIRECTIONS:
            vx, vy = c.direction_vectors[d]
            score = vx * dx + vy * dy
            if d in blocked:
                score -= 10.0
            scored.append((score, d))
        scored.sort(reverse=True)
        return scored[0][1]

    def register_result(self, res: StepResult) -> None:
        if res.blocked:
            cell = self._cell_of(self.est.x, self.est.y)
            self.blocked_dirs.setdefault(cell, set()).add(res.direction)
            log.info("movimento bloqueado (%s) na célula %s — obstáculo/colisão provável", res.direction, cell)
            # troca de célula-alvo para contornar
            if self.target_cell is not None and not self.returning:
                self.visited[self.target_cell] = 1e12  # adia esta célula
                self.target_cell = None
