"""Caixa-preta: guarda os últimos segundos de tela e salva em volta dos eventos importantes.

Enquanto o macro roda, cada captura (no máximo `fps` por segundo) vai para um buffer na memória, já reduzida
e em JPEG, junto com o que o macro "pensou" naquele instante (estado, HP, bolinha, ataques vistos, espera).
Quando acontece um evento (desvio, queda forte de HP, morte do Digimon), o macro continua gravando por
`after_s` segundos e então salva tudo numa pasta:

    logs/caixa_preta/<sessão>/<NNN>_<evento>_<HHMMSS>/
        0000.jpg, 0001.jpg, ...      quadros (sem marcações: dá para rodar a detecção de novo)
        quadros.jsonl                uma linha por quadro: tempo, estado, HP, alvo, bolinha, perigos...
        eventos.jsonl                teclas, cliques, itens, desvios (com o tempo de cada um)
        resumo.txt                   o que disparou e quando

A gravação em disco roda numa thread separada para não atrasar o farm. Nunca derruba o macro.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger("dmo.caixa_preta")

DEFAULTS = {
    "enabled": True,
    "only_dungeon": True,        # só grava com o modo dungeon ligado
    "fps": 6.0,
    "before_s": 10.0,
    "after_s": 3.0,
    "scale": 0.6,                # quadros reduzidos (1920 → 1152 px)
    "quality": 75,
    "max_events": 30,            # por sessão
    "min_gap_s": 6.0,            # eventos muito próximos entram na mesma gravação
    "on_dodge": True,
    "hp_drop_pct": 35.0,         # HP do Digimon caiu N pontos em até 3 s
    "death_hp_pct": 3.0,         # HP do Digimon abaixo disso = morreu
}


class BlackBox:
    def __init__(self, cfg: dict | None, now_fn, out_dir_fn):
        self.cfg = dict(DEFAULTS, **(cfg or {}))
        self.now = now_fn
        self.out_dir_fn = out_dir_fn
        n = int(self.cfg["fps"] * (self.cfg["before_s"] + self.cfg["after_s"])) + 10
        self.frames: deque = deque(maxlen=n)
        self.events: deque = deque(maxlen=2000)
        self.last_t = -1e9
        self.pending: dict | None = None
        self.saved = 0
        self.hp_hist: deque = deque(maxlen=200)
        self.dead = False
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.get("enabled", True))

    # ------------------------------------------------------------ gravação
    def add(self, frame: np.ndarray, meta: dict) -> None:
        if not self.enabled:
            return
        t = self.now()
        if t - self.last_t < 1.0 / max(0.5, float(self.cfg["fps"])):
            return
        self.last_t = t
        try:
            sc = float(self.cfg["scale"])
            small = cv2.resize(frame, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA) if sc != 1 else frame
            ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, int(self.cfg["quality"])])
            if not ok:
                return
            with self._lock:
                self.frames.append((t, buf.tobytes(), dict(meta, t=round(t, 3))))
        except Exception as exc:                 # nunca atrapalha o farm
            log.debug("caixa-preta: quadro não guardado (%s)", exc)
            return
        self._watch_hp(t, meta.get("hp"))
        if self.pending and t >= self.pending["until"]:
            self._flush()

    def note(self, kind: str, **data) -> None:
        """Ação do macro (tecla, clique, item, desvio...)."""
        if self.enabled:
            with self._lock:
                self.events.append(dict(t=round(self.now(), 3), tipo=kind, **data))

    def trigger(self, reason: str, detail: str = "") -> None:
        if not self.enabled or self.saved >= int(self.cfg["max_events"]):
            return
        t = self.now()
        if self.pending:
            # evento dentro da mesma janela: estende a gravação e anota
            self.pending["until"] = max(self.pending["until"], t + float(self.cfg["after_s"]))
            self.pending["reasons"].append((round(t, 3), reason, detail))
            return
        self.pending = {"t": t, "until": t + float(self.cfg["after_s"]), "reasons": [(round(t, 3), reason, detail)],
                        "wall": datetime.now().strftime("%H%M%S")}

    def _watch_hp(self, t: float, hp) -> None:
        if hp is None:
            return
        self.hp_hist.append((t, float(hp)))
        if hp <= float(self.cfg["death_hp_pct"]):
            if not self.dead:
                self.dead = True
                self.trigger("morte", f"HP do Digimon {hp:.0f}%")
            return
        self.dead = False
        recent = [h for tt, h in self.hp_hist if t - tt <= 3.0]
        if recent and max(recent) - hp >= float(self.cfg["hp_drop_pct"]):
            if not self.pending:
                self.trigger("queda_hp", f"HP {max(recent):.0f}% → {hp:.0f}% em 3 s")
            self.hp_hist.clear()

    # ------------------------------------------------------------ disco
    def _flush(self) -> None:
        p, self.pending = self.pending, None
        with self._lock:
            start = p["t"] - float(self.cfg["before_s"])
            frames = [f for f in self.frames if start <= f[0] <= p["until"]]
            events = [e for e in self.events if start <= e["t"] <= p["until"]]
        if not frames:
            return
        self.saved += 1
        idx, first = self.saved, p["reasons"][0][1]
        threading.Thread(target=self._write, args=(idx, first, p, frames, events), daemon=True,
                         name="caixa-preta").start()

    def flush_now(self) -> None:
        """Ao parar o macro: salva o que estiver pendente."""
        if self.pending:
            self._flush()

    def _write(self, idx, first, p, frames, events) -> None:
        try:
            d = Path(self.out_dir_fn()) / f"{idx:03d}_{first}_{p['wall']}"
            d.mkdir(parents=True, exist_ok=True)
            t0 = p["t"]
            with open(d / "quadros.jsonl", "w", encoding="utf-8") as fq:
                for i, (t, jpg, meta) in enumerate(frames):
                    (d / f"{i:04d}.jpg").write_bytes(jpg)
                    fq.write(json.dumps(dict(meta, quadro=i, rel=round(t - t0, 3)), ensure_ascii=False) + "\n")
            with open(d / "eventos.jsonl", "w", encoding="utf-8") as fe:
                for e in events:
                    fe.write(json.dumps(dict(e, rel=round(e["t"] - t0, 3)), ensure_ascii=False) + "\n")
            lines = [f"evento(s): " + "; ".join(f"{r} em {rt - t0:+.2f}s ({det})" for rt, r, det in p["reasons"]),
                     f"{len(frames)} quadros de {frames[0][0] - t0:+.1f}s a {frames[-1][0] - t0:+.1f}s, "
                     f"escala {self.cfg['scale']}"]
            (d / "resumo.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
            log.info("caixa-preta: %s salvo em %s (%d quadros)", first, d.name, len(frames))
        except Exception as exc:
            log.warning("caixa-preta: não consegui salvar (%s)", exc)


class RecordingProxy:
    """Envolve o backend de entrada: anota na caixa-preta cada tecla e clique enviados ao jogo."""

    def __init__(self, inner, box: BlackBox, now_fn=None):
        self._inner = inner
        self._box = box
        self._now = now_fn or time.monotonic
        self.last_press: dict[str, float] = {}      # tecla → último aperto (marca do buff VA etc.)

    def _mark(self, key):
        self.last_press[str(key).upper()] = self._now()

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def tap(self, key, *a, **k):
        self._mark(key)
        self._box.note("tecla", tecla=str(key))
        return self._inner.tap(key, *a, **k)

    def tap_combo(self, combo, *a, **k):
        self._mark(combo)
        self._box.note("tecla", tecla=str(combo))
        return self._inner.tap_combo(combo, *a, **k)

    def right_drag(self, x, y, dx, dy, *a, **k):
        self._box.note("arrasta", x=int(x), y=int(y), dx=int(dx), dy=int(dy))
        return self._inner.right_drag(x, y, dx, dy, *a, **k)

    def wheel(self, x, y, notches, *a, **k):
        self._box.note("rodinha", x=int(x), y=int(y), n=int(notches))
        return self._inner.wheel(x, y, notches, *a, **k)

    def key_down(self, key, *a, **k):
        self._box.note("segura", tecla=str(key))
        return self._inner.key_down(key, *a, **k)

    def key_up(self, key, *a, **k):
        self._box.note("solta", tecla=str(key))
        return self._inner.key_up(key, *a, **k)

    def click(self, x, y, *a, **k):
        self._box.note("clique", x=int(x), y=int(y))
        return self._inner.click(x, y, *a, **k)
