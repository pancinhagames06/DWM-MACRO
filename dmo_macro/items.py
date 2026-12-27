"""Uso automático de itens para recuperar HP e DS do Digimon.

Cada regra: barra (hp|ds), limite (% abaixo do qual usa), atalho (qualquer
um da barra do jogo: F1–F10, ALT+1…ALT+0, 1…0), recarga própria.
Proteções:
  - confirmação em N leituras seguidas (não reage a um quadro ruim);
  - leitura de baixa confiança nunca dispara item;
  - recarga por regra + intervalo mínimo global entre itens;
  - verificação de efeito: se a barra não subir após o uso por
    max_ineffective vezes seguidas, a regra é desativada (item acabou,
    atalho errado ou o jogo não recebeu a tecla) e isso vai para o log.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .logging_setup import get_logger
from .vision.bars import BarReader, BarReading

log = get_logger("items")

BAR_NAMES = {"hp": "HP", "ds": "DS"}


@dataclass
class RuleState:
    last_use: float = -1e9
    streak: int = 0
    ineffective: int = 0
    disabled: bool = False
    pending_since: float | None = None
    pending_before: float = 0.0
    uses: int = 0


@dataclass
class ItemManager:
    cfg: dict
    bars_cfg: dict
    inp: object
    wait_fn: object
    press_s: float = 0.05
    readers: dict = field(init=False)
    states: list = field(init=False)
    last_global: float = field(init=False, default=-1e9)
    last_readings: dict = field(init=False, default_factory=dict)
    # dungeon: o dano chega junto com a cura e a barra parece não subir — nunca desativa a regra por isso
    keep_trying: bool = field(init=False, default=False)
    # leitura confiável mais recente de cada barra (para descartar "picos" falsos)
    trusted: dict = field(init=False, default_factory=dict)
    spikes: dict = field(init=False, default_factory=dict)

    def __post_init__(self):
        self.readers = {"hp": BarReader(self.bars_cfg["digimon_hp"]), "ds": BarReader(self.bars_cfg["digimon_ds"])}
        self.states = [RuleState() for _ in self.cfg.get("rules", [])]

    @property
    def rules(self):
        return self.cfg.get("rules", [])

    def summary(self) -> dict:
        return {r.get("name", f"regra{i}"): {"usos": s.uses, "desativada": s.disabled}
                for i, (r, s) in enumerate(zip(self.rules, self.states))}

    def check(self, frame: np.ndarray, now: float) -> list[str]:
        if not self.cfg.get("enabled", True):
            return []
        active = [(r, s) for r, s in zip(self.rules, self.states) if r.get("enabled", True) and not s.disabled]
        if not active:
            return []
        needed = {r["bar"] for r, _ in active}
        readings: dict[str, BarReading] = {b: self._filter(b, self.readers[b].read(frame), now) for b in needed}
        self.last_readings = readings
        self._verify(readings, now)

        used: list[str] = []
        # barra "ocupada" enquanto um item dela é conferido — mas uma regra MAIS urgente (limite menor,
        # outro atalho) pode disparar mesmo assim: numa queda forte não dá para esperar a conferência
        busy: dict[str, float] = {}
        for r, s in zip(self.rules, self.states):
            if s.pending_since is not None:
                busy[r["bar"]] = min(busy.get(r["bar"], 1e9), float(r["below_pct"]))
        # mais urgente primeiro (menor limite)
        for r, s in sorted(active, key=lambda rs: float(rs[0]["below_pct"])):
            rd = readings[r["bar"]]
            if not rd.ok:
                # leitura ruim (barra piscando, efeito na frente): ignora, sem zerar a contagem
                continue
            s.streak = s.streak + 1 if rd.pct < float(r["below_pct"]) else 0
            if s.streak < int(self.cfg.get("confirm_readings", 2)):
                continue
            if now - s.last_use < float(r.get("cooldown_s", 5.0)):
                continue
            if r["bar"] in busy and float(r["below_pct"]) >= busy[r["bar"]]:
                continue
            if now - self.last_global < float(self.cfg.get("global_cooldown_s", 0.8)):
                continue
            self._use(r, s, rd, now)
            busy[r["bar"]] = min(busy.get(r["bar"], 1e9), float(r["below_pct"]))
            used.append(r.get("name", r["key"]))
        return used

    def _filter(self, bar: str, rd: BarReading, now: float) -> BarReading:
        """Descarta picos falsos: com HP baixo o jogo pisca o quadro do Digimon e a barra é lida quase cheia
        (ex.: 14% → 99% → 14%). Um salto grande para cima sem item usado há pouco só vale se repetir."""
        if not rd.ok:
            return rd
        last = self.trusted.get(bar)
        jump = float(self.cfg.get("spike_jump_pct", 35.0))
        recent_item = any(now - st.last_use < float(self.cfg.get("verify_after_s", 2.5)) + 2.0
                          for r, st in zip(self.rules, self.states) if r.get("bar") == bar)
        if last is not None and now - last[0] < 3.0 and rd.pct - last[1] > jump and not recent_item:
            n = self.spikes.get(bar, 0) + 1
            self.spikes[bar] = n
            if n < int(self.cfg.get("spike_confirm", 3)):
                return BarReading(rd.pct, rd.confidence, rd.pixel_pct, False, f"pico ignorado ({rd.pct:.0f}%)")
        self.spikes[bar] = 0
        self.trusted[bar] = (now, rd.pct)
        return rd

    def _use(self, r, s: RuleState, rd: BarReading, now: float) -> None:
        log.info("usando item '%s' (%s): %s do Digimon em %.0f%% < %.0f%%",
                 r.get("name"), r["key"], BAR_NAMES[r["bar"]], rd.pct, float(r["below_pct"]))
        self.inp.tap(r["key"], self.wait_fn, self.press_s)
        s.last_use = now
        s.uses += 1
        s.streak = 0
        s.pending_since = now
        s.pending_before = rd.pct
        self.last_global = now

    def _verify(self, readings: dict[str, BarReading], now: float) -> None:
        wait = float(self.cfg.get("verify_after_s", 2.5))
        for r, s in zip(self.rules, self.states):
            if s.pending_since is None or now - s.pending_since < wait:
                continue
            rd = readings.get(r["bar"])
            s.pending_since = None
            if rd is None or not rd.ok:
                continue
            gain = rd.pct - s.pending_before
            if gain >= float(self.cfg.get("min_gain_pct", 2.0)) or rd.pct >= 97.0:
                s.ineffective = 0
                log.info("item '%s' fez efeito: %s %.0f%% → %.0f%%", r.get("name"), BAR_NAMES[r["bar"]],
                         s.pending_before, rd.pct)
            else:
                s.ineffective += 1
                log.warning("item '%s' sem efeito visível (%s %.0f%% → %.0f%%) — %d/%d", r.get("name"),
                            BAR_NAMES[r["bar"]], s.pending_before, rd.pct, s.ineffective,
                            int(self.cfg.get("max_ineffective", 3)))
                if s.ineffective >= int(self.cfg.get("max_ineffective", 3)) and not self.keep_trying:
                    s.disabled = True
                    log.error("regra de item '%s' DESATIVADA: sem efeito %d vezes seguidas (item acabou, "
                              "atalho errado ou o jogo não recebeu a tecla)", r.get("name"), s.ineffective)
