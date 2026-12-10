"""Atalhos globais (pausa/retomada, parada, emergência) por GetAsyncKeyState.

Roda na thread principal; o farm roda em outra thread. A parada de
emergência solta todas as teclas imediatamente, a partir desta thread,
sem esperar o farm terminar o passo atual.
"""
from __future__ import annotations

from . import win32
from .farm import ControlFlags
from .input_backend import InputBackend
from .logging_setup import get_logger

log = get_logger("control")


class HotkeyListener:
    def __init__(self, hotkeys, control: ControlFlags, inp: InputBackend):
        self.control = control
        self.inp = inp
        self.vk = {
            "pause_resume": win32.vk_code(hotkeys.pause_resume),
            "stop": win32.vk_code(hotkeys.stop),
            "emergency_stop": win32.vk_code(hotkeys.emergency_stop),
        }
        self.names = {k: str(hotkeys[k]).upper() for k in self.vk}
        self._was_down = {k: False for k in self.vk}

    def poll(self) -> None:
        for action, vk in self.vk.items():
            down = win32.key_is_down(vk)
            if down and not self._was_down[action]:
                self._fire(action)
            self._was_down[action] = down

    def _fire(self, action: str) -> None:
        if action == "pause_resume":
            paused = self.control.toggle_pause()
            if paused:
                self.inp.release_all()
            log.info("atalho %s: %s", self.names[action], "PAUSAR" if paused else "RETOMAR")
        elif action == "stop":
            log.info("atalho %s: PARAR", self.names[action])
            self.control.stop()
        elif action == "emergency_stop":
            log.warning("atalho %s: PARADA DE EMERGÊNCIA — soltando todas as teclas", self.names[action])
            self.control.stop()
            self.inp.release_all()
