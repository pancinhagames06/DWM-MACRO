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

    def plate_pct(self, frame: np.ndarray) -> float | None:
        """% de azul-marinho na faixa logo acima da barra (a placa com o nome do alvo).
        None = verificação desligada."""
        pc = self.cfg.get("name_plate") or {}
        if not pc.get("enabled", True):
            return None
        H, W = frame.shape[:2]
        x1, y1 = int(self.cfg["roi"][0] * W), int(self.cfg["roi"][1] * H)
        x2 = int(self.cfg["roi"][2] * W)
        a = max(0, y1 - int(float(pc.get("above_from", 0.019)) * H))
        b = max(a + 1, y1 - int(float(pc.get("above_to", 0.004)) * H))
        s = frame[a:b, x1:x2].astype(np.int16)
        if s.size == 0:
            return None
        B, G, R = s[..., 0], s[..., 1], s[..., 2]
        navy = (B > R + 15) & (B > G) & (s.max(axis=2) < 150)
        return float(navy.mean() * 100.0)

    def read(self, frame: np.ndarray) -> TargetState:
        c = self.cfg
        if c.get("invalid_colors"):
            region, _ = crop(frame, c["roi"])
            inv = match_mask(region, c["invalid_colors"], c.get("invalid_tolerance", 25))
            inv_pct = float((inv > 0).mean() * 100.0)
            if inv_pct >= c.get("min_pixels_pct", 5.0):
                return TargetState(True, False, 0.0, 1.0, f"alvo não-monstro (cor inválida {inv_pct:.1f}%)")
        r = self.bar.read(frame)
        if r.pixel_pct >= c.get("min_pixels_pct", 5.0):
            plate = self.plate_pct(frame)
            if plate is not None and plate < float(c.get("name_plate", {}).get("min_pct", 40.0)):
                # cor parecida com a da barra, mas sem a placa azul do nome em cima: é o cenário
                # (ex.: cristal vermelho da Holy Beast Dungeon atrás do painel), não um alvo
                return TargetState(False, False, 0.0, 1.0,
                                   f"sem painel de alvo (cor da barra no cenário; placa do nome {plate:.0f}%)")
        if not r.ok:
            if r.pixel_pct < c.get("min_pixels_pct", 5.0):
                # pouca cor de HP, mas a placa do nome está lá: alvo vivo com HP baixo (fim da luta com o
                # chefe). Sem isso o macro achava que o chefe tinha morrido com 4% e parava de bater.
                low = float((c.get("name_plate") or {}).get("low_hp_min_pixels_pct", 0.4))
                if r.pixel_pct >= low:
                    plate = self.plate_pct(frame)
                    if plate is not None and plate >= float(c.get("name_plate", {}).get("min_pct", 40.0)):
                        return TargetState(True, True, r.pixel_pct / 100.0, 0.6,
                                           f"alvo com pouco HP ({r.pixel_pct:.1f}% da cor; placa do nome {plate:.0f}%)")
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
