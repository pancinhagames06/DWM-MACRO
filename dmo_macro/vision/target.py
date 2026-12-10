"""Validação do alvo selecionado.

Depois do TAB, o jogo mostra o painel do alvo no topo com uma barra de HP.
- barra com as cores de monstro → alvo presente (vivo enquanto houver barra);
- cores 'inválidas' (ex.: barra de jogador/NPC, se for diferente) → inválido;
- perfis opcionais: se 'atacar somente perfis ativos' estiver ligado, uma
  região do painel (ex.: retrato ou nome) precisa corresponder a algum perfil.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .bars import BarReader
from .color import match_mask
from .roi import crop


@dataclass
class TargetState:
    present: bool
    valid: bool
    hp_fraction: float
    confidence: float
    reason: str
    profile: str = ""


@dataclass
class ProfileResult:
    name: str
    matched: bool
    pixel_pct: float
    detail: str


def check_profile(frame: np.ndarray, prof) -> tuple[ProfileResult, np.ndarray, np.ndarray]:
    region, _ = crop(frame, prof["roi"])
    mask = match_mask(region, prof.get("colors", []), prof.get("tolerance", 20))
    pct = float((mask > 0).mean() * 100.0) if mask.size else 0.0
    need = float(prof.get("min_pixels_pct", 1.0))
    ok = bool(prof.get("colors")) and pct >= need
    return ProfileResult(prof.get("name", "?"), ok, pct,
                         f"{pct:.2f}% de pixels coincidentes (mínimo {need:.2f}%)"), region, mask


class TargetValidator:
    def __init__(self, cfg, profiles_cfg=None):
        self.cfg = cfg
        self.profiles_cfg = profiles_cfg or {"only_matching": False, "profiles": []}
        self.bar = BarReader(cfg)

    def read(self, frame: np.ndarray) -> TargetState:
        c = self.cfg
        if c.get("invalid_colors"):
            region, _ = crop(frame, c["roi"])
            inv = match_mask(region, c["invalid_colors"], c.get("invalid_tolerance", 25))
            inv_pct = float((inv > 0).mean() * 100.0)
            if inv_pct >= c.get("min_pixels_pct", 5.0):
                return TargetState(True, False, 0.0, 1.0, f"alvo não-monstro (cor inválida {inv_pct:.1f}%)")
        r = self.bar.read(frame)
        if not r.ok:
            if r.pixel_pct < c.get("min_pixels_pct", 5.0):
                return TargetState(False, False, 0.0, 1.0 - r.pixel_pct / 100.0,
                                   f"sem painel de alvo / alvo sem HP ({r.pixel_pct:.1f}% da cor)")
            return TargetState(True, False, r.pct / 100.0, r.confidence, f"painel ambíguo: {r.detail}")

        pc = self.profiles_cfg
        if pc.get("only_matching"):
            active = [p for p in pc.get("profiles", []) if p.get("active", True)]
            if not active:
                return TargetState(True, False, r.pct / 100.0, r.confidence,
                                   "'atacar somente perfis' ligado, mas nenhum perfil ativo")
            results = [check_profile(frame, p)[0] for p in active]
            hit = next((x for x in results if x.matched), None)
            if hit is None:
                best = max(results, key=lambda x: x.pixel_pct)
                return TargetState(True, False, r.pct / 100.0, r.confidence,
                                   f"monstro fora dos perfis ativos (melhor: {best.name} {best.pixel_pct:.2f}%)")
            return TargetState(True, True, r.pct / 100.0, r.confidence, f"monstro do perfil '{hit.name}'", hit.name)
        return TargetState(True, True, r.pct / 100.0, r.confidence, "monstro selecionado")
