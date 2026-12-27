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
        self.good_mode: str | None = None       # jeito de enviar Alt+N que o jogo aceitou
        self.fail_streak: dict[str, int] = {}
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
        if not data.get("conferido"):
            return   # estado de versões antigas (uso não conferido pelo jogo): renova de novo, conferindo
        now, wall = self.now(), self.wall()
        self.good_mode = data.get("modo_atalho") or None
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
                "modo_atalho": self.good_mode,
                "conferido": True,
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

    def _press(self, b: dict, mode: str) -> bool:
        """Aperta o atalho. False = este jeito de enviar não está disponível agora (ex.: teclado do
        sistema com o jogo sem foco) — nunca derruba o farm."""
        self.inp.release_all()
        try:
            self.inp.tap_combo(str(b.get("key")), mode, self.wait, self.press_s)
        except Exception as exc:
            log.info("buff '%s' (%s): não enviei por %s agora (%s)", b.get("name"), b.get("key"),
                     self.MODE_NAMES.get(mode, mode), exc)
            return False
        self.used += 1
        return True

    def _wait_dialog(self) -> bool:
        deadline = self.now() + float(self.cfg.get("dialog_wait_s", 1.2))
        while True:
            self.wait(0.15)
            if self.dialog_visible(self.grab()):
                return True
            if self.now() >= deadline:
                return False

    def _confirm(self) -> bool:
        confirm_key = str(self.cfg.get("confirm_key", "ENTER"))
        for _ in range(2):
            self.inp.tap(confirm_key, self.wait, self.press_s)
            self.wait(float(self.cfg.get("confirm_wait_s", 0.6)))
            if not self.dialog_visible(self.grab()):
                return True
        return False

    def _modes(self) -> list[str]:
        try:
            modes = list(self.inp.combo_modes())
        except Exception:
            modes = ["mensagem"]
        if self.good_mode in modes:
            modes.remove(self.good_mode)
            modes.insert(0, self.good_mode)
        return modes

    MODE_NAMES = {"estado": "mensagem com Alt marcado", "mensagem": "mensagem simples",
                  "sistema": "teclado do sistema (jogo em foco)"}

    def renew(self, b: dict) -> str:
        """Usa um buff e CONFERE pelo jogo que ele pegou:
        - aviso 'Same Buff is already effected' → confirma com Enter: renovado;
        - sem aviso → aperta de novo: se agora o aviso aparece, o 1º toque aplicou o buff (Enter renova,
          sem efeito colateral); se nem assim, a tecla não chegou ao jogo → tenta outro jeito de enviar.
        Retorna 'renovado', 'aplicado' ou 'falhou'."""
        name, key = b.get("name", b.get("key")), str(b.get("key"))
        ident = self.ident(b)
        if b.get("tipo", "aviso") == "simples":
            # habilidade/buff sem o aviso "Same Buff" (ex.: habilidade do Tamer): só aperta, sem conferir
            modes = self._modes()
            if not modes or not self._press(b, modes[0]):
                self._retry_soon(b, 30.0)
                log.info("buff '%s' (%s) adiado 30 s: o jeito de enviar que funciona (%s) precisa do jogo em "
                         "primeiro plano", name, key, self.MODE_NAMES.get(self.good_mode or "", "?"))
                return "falhou"
            self.last[ident] = self.now()
            self._save_state()
            log.info("buff '%s' (%s) usado (tipo simples, sem aviso para conferir)", name, key)
            return "aplicado"
        tried = []
        modes = self._modes()
        if self.good_mode:
            # já se sabe o jeito que o jogo aceita: não perde tempo testando os outros
            modes = [m for m in modes if m == self.good_mode]
            if not modes:
                self._retry_soon(b, 30.0)
                log.info("buff '%s' (%s) adiado 30 s: o jeito que funciona (%s) precisa do jogo em primeiro "
                         "plano", name, key, self.MODE_NAMES.get(self.good_mode, self.good_mode))
                return "falhou"
        for mode in modes:
            tried.append(self.MODE_NAMES.get(mode, mode))
            if not self._press(b, mode):
                continue
            if self._wait_dialog():
                result = "renovado"
            else:
                self.wait(0.4)
                if not self._press(b, mode) or not self._wait_dialog():
                    log.info("buff '%s' (%s): por %s o jogo não reagiu (nem aviso na 2ª vez) — tentando outro "
                             "jeito de enviar", name, key, self.MODE_NAMES.get(mode, mode))
                    continue
                result = "aplicado"
            if not self._confirm():
                self.failed += 1
                self._retry_soon(b, 120.0)
                log.warning("buff '%s' (%s): o aviso continuou na tela depois do Enter — tento de novo em 2 min",
                            name, key)
                return "falhou"
            if self.good_mode != mode:
                self.good_mode = mode
                log.info("buffs: o jogo aceita os atalhos com Alt por %s — fica como primeira opção",
                         self.MODE_NAMES.get(mode, mode))
            self.confirmed += 1
            self.fail_streak[ident] = 0
            self.last[ident] = self.now()
            self._save_state()
            log.info("buff '%s' (%s) %s e conferido pelo aviso do jogo", name, key,
                     "renovado" if result == "renovado" else "ativado")
            return result
        self.failed += 1
        streak = self.fail_streak.get(ident, 0) + 1
        self.fail_streak[ident] = streak
        if streak >= 2 and self.good_mode:
            # outros buffs com Alt funcionam por esse jeito, mas este nunca mostra o aviso: é uma habilidade
            # (ex.: do Tamer) cadastrada como 'aviso'. Passa a só apertar — sem travar o farm conferindo.
            b["tipo"] = "simples"
            self.fail_streak[ident] = 0
            self.last[ident] = self.now()
            self._save_state()
            log.warning("buff '%s' (%s): nunca mostra o aviso 'Same Buff' — passei para o tipo 'simples' (só "
                        "aperta). Salve a configuração para manter", name, key)
            return "aplicado"
        wait_min = 2 if streak == 1 else 10
        self._retry_soon(b, wait_min * 60.0)
        log.warning("buff '%s' (%s) NÃO ativou: o jogo não reagiu ao atalho por nenhum jeito (%s). Tento de novo "
                    "em %d min. Dicas: deixe o jogo em primeiro plano (o teclado do sistema costuma funcionar) "
                    "ou coloque o buff num atalho sem Alt; confira também a imagem do aviso na aba Buffs",
                    name, key, "; ".join(tried), wait_min)
        return "falhou"

    def _retry_soon(self, b: dict, seconds: float) -> None:
        interval = float(b.get("interval_min", 90.0)) * 60.0
        self.last[self.ident(b)] = self.now() - max(0.0, interval - seconds)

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
