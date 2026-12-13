"""Renovação automática de buffs (itens de buff na barra de atalhos, ex.: Alt+8, Alt+9, Alt+0).

Cada buff tem um atalho e um intervalo (ex.: buff de 2 h renovado a cada 90 min). Na hora:
  1. aperta o atalho do buff;
  2. se o jogo mostrar o aviso "Same Buff is already effected… Yes / No", confirma com Enter;
  3. confere que o aviso sumiu.

O Enter só é apertado DEPOIS de o aviso ser visto: no DMO, Enter sem aviso abre o chat, e as teclas
seguintes do macro (TAB, ataque, habilidades) seriam digitadas no chat.

O horário do último uso de cada buff fica salvo em disco (config/estado_buffs.json): fechar e
abrir o macro não faz renovar tudo de novo antes da hora.
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

from .vision.button import ButtonFinder

log = logging.getLogger("dmo.buffs")


class BuffManager:
    def __init__(self, cfg, inp, wait_fn, now_fn, grab_fn, press_s: float = 0.05, wall_fn=time.time):
        self.cfg = cfg or {}
        self.inp = inp
        self.wait = wait_fn
        self.now = now_fn
        self.grab = grab_fn
        self.press_s = press_s
        self.wall = wall_fn
        self.last: dict[str, float] = {}        # chave do buff -> instante (relógio do macro) do último uso
        self.used = 0
        self.confirmed = 0
        self.failed = 0
        self._finder: ButtonFinder | None = None
        self._finder_key = None
        self._load_state()

    # ------------------------------------------------------------ configuração
    @property
    def enabled(self) -> bool:
        return bool(self.cfg.get("enabled")) and bool(self.active())

    def active(self) -> list[dict]:
        return [b for b in self.cfg.get("list", []) if b.get("enabled") and str(b.get("key", "")).strip()]

    @staticmethod
    def ident(b: dict) -> str:
        return str(b.get("key", "")).upper()

    def finder(self) -> ButtonFinder:
        key = (str(self.cfg.get("confirm_template", "")), float(self.cfg.get("threshold", 0.7)))
        p = Path(key[0])
        mt = p.stat().st_mtime if p.is_file() else None
        if self._finder is None or self._finder_key != (key, mt):
            self._finder = ButtonFinder.from_file(key[0], key[1], 0.75, 1.35)
            self._finder_key = (key, mt)
        return self._finder

    # ------------------------------------------------------------ estado em disco
    def _state_path(self) -> Path | None:
        p = self.cfg.get("state_file")
        return Path(p) if p else None

    def _load_state(self) -> None:
        p = self._state_path()
        if p is None or not p.is_file():
            return
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        now, wall = self.now(), self.wall()
        for k, w in (data.get("ultimo_uso") or {}).items():
            try:
                self.last[k] = now - max(0.0, wall - float(w))
            except (TypeError, ValueError):
                pass

    def _save_state(self) -> None:
        p = self._state_path()
        if p is None:
            return
        now, wall = self.now(), self.wall()
        data = {"ultimo_uso": {k: wall - (now - t) for k, t in self.last.items()},
                "nota": "horário (epoch) do último uso de cada buff — usado para não renovar antes da hora"}
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        except OSError as exc:
            log.debug("não salvei o estado dos buffs: %s", exc)

    # ------------------------------------------------------------ agenda
    def due(self, now: float | None = None) -> list[dict]:
        if not self.cfg.get("enabled"):
            return []
        now = self.now() if now is None else now
        out = []
        for b in self.active():
            last = self.last.get(self.ident(b))
            if last is None or now - last >= float(b.get("interval_min", 90.0)) * 60.0:
                out.append(b)
        return out

    def next_in(self, b: dict, now: float | None = None) -> float | None:
        """Segundos até a próxima renovação (None = nunca usado: renova no próximo momento seguro)."""
        now = self.now() if now is None else now
        last = self.last.get(self.ident(b))
        if last is None:
            return None
        return max(0.0, float(b.get("interval_min", 90.0)) * 60.0 - (now - last))

    # ------------------------------------------------------------ uso
    def dialog_visible(self, frame) -> bool:
        f = self.finder()
        if not f.ready or frame is None:
            return False
        return f.find_fast(frame).found

    def renew(self, b: dict) -> str:
        """Usa um buff e confirma o aviso se aparecer. Retorna 'renovado', 'aplicado' ou 'falhou'."""
        name, key = b.get("name", b.get("key")), str(b.get("key"))
        confirm_key = str(self.cfg.get("confirm_key", "ENTER"))
        self.inp.release_all()
        self.inp.tap(key, self.wait, self.press_s)
        self.used += 1
        deadline = self.now() + float(self.cfg.get("dialog_wait_s", 1.2))
        seen = False
        while True:
            self.wait(0.15)
            if self.dialog_visible(self.grab()):
                seen = True
                break
            if self.now() >= deadline:
                break
        if not seen:
            # sem aviso: o buff não estava ativo e foi aplicado direto (ou a tecla não pegou)
            self.last[self.ident(b)] = self.now()
            self._save_state()
            log.info("buff '%s' (%s) usado — sem aviso de 'buff já ativo' (aplicado direto)", name, key)
            return "aplicado"
        for attempt in range(2):
            self.inp.tap(confirm_key, self.wait, self.press_s)
            self.wait(float(self.cfg.get("confirm_wait_s", 0.6)))
            if not self.dialog_visible(self.grab()):
                self.confirmed += 1
                self.last[self.ident(b)] = self.now()
                self._save_state()
                log.info("buff '%s' (%s) renovado — aviso confirmado com %s", name, key, confirm_key)
                return "renovado"
        self.failed += 1
        self.last[self.ident(b)] = self.now() - max(0.0, float(b.get("interval_min", 90.0)) * 60.0 - 120.0)
        log.warning("buff '%s' (%s): o aviso continuou na tela depois de %s — tento de novo em 2 min",
                    name, key, confirm_key)
        return "falhou"

    def run_due(self) -> int:
        n = 0
        for b in self.due():
            self.renew(b)
            n += 1
            self.wait(float(self.cfg.get("gap_s", 0.8)))
        return n

    def summary(self) -> str:
        parts = []
        now = self.now()
        for b in self.active():
            nxt = self.next_in(b, now)
            when = "agora" if nxt is None or nxt <= 0 else f"em {int(nxt // 60)} min"
            parts.append(f"{b.get('name', b.get('key'))} ({b.get('key')}): {when}")
        return "; ".join(parts)
