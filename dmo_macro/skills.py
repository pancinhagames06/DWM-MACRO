"""Rotação de habilidades do Digimon.

Cada habilidade: atalho, recarga, se é em área (só usa com N monstros
perto do personagem) e DS mínimo. A cada oportunidade de ataque o macro
usa a PRIMEIRA habilidade pronta, na ordem da lista (prioridade), que
cumpra as condições. Sem habilidade pronta: ataque básico — ou nada, no
modo "só habilidades". Recargas são controladas por tempo (recarga
informada + folga); se o jogo ignorar a tecla, a próxima tentativa só vem
depois da recarga, nunca em repetição rápida.
"""
from __future__ import annotations

from dataclasses import dataclass

from .logging_setup import get_logger

log = get_logger("skills")


@dataclass
class SkillChoice:
    key: str
    name: str
    is_skill: bool
    reason: str


class SkillManager:
    def __init__(self, cfg, basic_attack_key: str):
        self.cfg = cfg or {}
        self.basic = basic_attack_key
        self.ready_at: dict[int, float] = {}
        self.last_skill_t = -1e9
        self.uses: dict[int, int] = {}
        self.blocked_ds = 0
        self.blocked_area = 0

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.get("enabled")) and any(s.get("enabled") for s in self.skills)

    @property
    def only_skills(self) -> bool:
        return self.enabled and bool(self.cfg.get("only_skills"))

    @property
    def skills(self):
        return self.cfg.get("list", []) or []

    def needs_ds(self) -> bool:
        return any(s.get("enabled") and float(s.get("min_ds_pct", 0)) > 0 for s in self.skills)

    def needs_count(self) -> bool:
        return any(s.get("enabled") and (s.get("area") and int(s.get("min_monsters", 1)) > 1) for s in self.skills)

    def next_ready_in(self, now: float) -> float:
        """Segundos até alguma habilidade ativa ficar pronta (0 = já há uma)."""
        waits = [max(0.0, self.ready_at.get(i, -1e9) - now) for i, s in enumerate(self.skills) if s.get("enabled")]
        gap = max(0.0, self.last_skill_t + float(self.cfg.get("gap_s", 0.6)) - now)
        return max(gap, min(waits)) if waits else float("inf")

    def choose(self, now: float, ds_pct: float | None = None, near: int | None = None,
               allow_basic: bool = True) -> SkillChoice | None:
        """Escolhe o que apertar agora. None = nada (nenhuma habilidade pronta e o ataque básico
        não está liberado agora, ou modo só habilidades)."""
        if not self.enabled:
            return SkillChoice(self.basic, "ataque básico", False, "habilidades desligadas") if allow_basic else None
        if now - self.last_skill_t >= float(self.cfg.get("gap_s", 0.6)):
            for i, s in enumerate(self.skills):
                if not s.get("enabled") or now < self.ready_at.get(i, -1e9):
                    continue
                need_ds = float(s.get("min_ds_pct", 0.0))
                if need_ds > 0 and (ds_pct is None or ds_pct < need_ds):
                    self.blocked_ds += 1
                    continue
                if s.get("area") and int(s.get("min_monsters", 1)) > 1:
                    if near is None or near < int(s["min_monsters"]):
                        self.blocked_area += 1
                        continue
                return SkillChoice(str(s["key"]), s.get("name", s["key"]), True,
                                   f"pronta{'' if near is None else f', {near} monstro(s) perto'}"
                                   f"{'' if ds_pct is None else f', DS {ds_pct:.0f}%'}")
        if self.only_skills or not allow_basic:
            return None
        return SkillChoice(self.basic, "ataque básico", False, "nenhuma habilidade pronta")

    def used(self, choice: SkillChoice, now: float) -> None:
        if not choice.is_skill:
            return
        for i, s in enumerate(self.skills):
            if s.get("enabled") and str(s["key"]) == choice.key:
                self.ready_at[i] = now + float(s.get("cooldown_s", 5.0)) + float(self.cfg.get("cooldown_margin_s", 0.3))
                self.uses[i] = self.uses.get(i, 0) + 1
                break
        self.last_skill_t = now

    def summary(self) -> dict:
        return {s.get("name", s.get("key")): self.uses.get(i, 0) for i, s in enumerate(self.skills) if s.get("enabled")}
