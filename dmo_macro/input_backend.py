"""Envio de teclas ao jogo (inclui combinações como ALT+1).

Todo backend registra o que está pressionado e oferece release_all(),
chamado em pausa, erro, parada e parada de emergência — nenhuma tecla
fica presa.
"""
from __future__ import annotations

import threading
from abc import ABC, abstractmethod

from . import win32
from .logging_setup import get_logger

log = get_logger("input")


class InputError(RuntimeError):
    pass


class InputBackend(ABC):
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._held: dict[str, tuple[list[str], str]] = {}
        self.sent_events = 0
        self.failed_events = 0

    @property
    def held_keys(self) -> set[str]:
        with self._lock:
            return set(self._held)

    @abstractmethod
    def _send(self, key: str, down: bool, alt_held: bool = False) -> bool: ...

    def key_down(self, combo: str) -> None:
        mods, key = win32.parse_combo(combo)
        name = win32.normalize_combo(combo)
        with self._lock:
            ok = True
            for m in mods:
                ok = self._send(m, True) and ok
            ok = self._send(key, True, alt_held="ALT" in mods) and ok
            self._account(ok, name, True)
            if ok:
                self._held[name] = (mods, key)
            else:
                self._release_parts(mods, key)

    def key_up(self, combo: str) -> None:
        mods, key = win32.parse_combo(combo)
        name = win32.normalize_combo(combo)
        with self._lock:
            ok = self._release_parts(mods, key)
            self._account(ok, name, False)
            self._held.pop(name, None)

    def _release_parts(self, mods: list[str], key: str) -> bool:
        ok = True
        try:
            ok = self._send(key, False, alt_held="ALT" in mods) and ok
        except Exception as exc:
            log.error("falha ao soltar %s: %s", key, exc)
            ok = False
        for m in reversed(mods):
            try:
                ok = self._send(m, False) and ok
            except Exception as exc:
                log.error("falha ao soltar %s: %s", m, exc)
                ok = False
        return ok

    def tap(self, combo: str, sleep_fn, duration: float = 0.05) -> None:
        self.key_down(combo)
        try:
            sleep_fn(duration)
        finally:
            self.key_up(combo)

    def release_all(self) -> list[str]:
        with self._lock:
            held = sorted(self._held.items())
            for _name, (mods, key) in held:
                self._release_parts(mods, key)
            self._held.clear()
        names = [n for n, _ in held]
        if names:
            log.info("teclas liberadas: %s", ", ".join(names))
        return names

    def click(self, x: int, y: int, mode: str = "mensagem") -> bool:
        """Clique esquerdo na posição (x, y) em pixels da área cliente do jogo.
        mode='mensagem': mensagens para a janela (não mexe no cursor);
        mode='cursor'  : move o cursor real, clica e devolve o cursor (só com o jogo em primeiro plano)."""
        raise InputError(f"{type(self).__name__} não envia cliques")

    def wheel(self, x: int, y: int, notches: int, mode: str = "mensagem") -> bool:
        """Rodinha do mouse sobre (x, y) da área cliente; notches < 0 afasta a câmera."""
        raise InputError(f"{type(self).__name__} não envia a rodinha do mouse")

    def right_drag(self, x: int, y: int, dx: int, dy: int, mode: str = "cursor") -> bool:
        """Arrasta com o botão direito a partir de (x, y) da área cliente (gira a câmera)."""
        raise InputError(f"{type(self).__name__} não arrasta o mouse")

    def game_has_focus(self) -> bool:
        return True

    def combo_modes(self) -> list[str]:
        """Jeitos de enviar um atalho com modificador (ALT+8…), do preferido ao último recurso."""
        return ["mensagem"]

    def tap_combo(self, combo: str, mode: str, sleep_fn, duration: float = 0.05) -> None:
        """Atalho com modificador por um jeito específico: 'mensagem' (padrão do backend),
        'estado' (mensagem + estado do teclado do jogo com Alt apertado) ou 'sistema' (teclado real)."""
        self.tap(combo, sleep_fn, duration)

    def _account(self, ok: bool, key: str, down: bool) -> None:
        if ok:
            self.sent_events += 1
            log.debug("tecla %s %s", key, "DOWN" if down else "UP")
        else:
            self.failed_events += 1
            log.warning("envio de tecla falhou: %s %s", key, "DOWN" if down else "UP")


class PostMessageInput(InputBackend):
    """Teclas por mensagens direto para a janela do jogo (não precisa de foco
    no Windows, mas o JOGO pode ignorá-las quando não está ativo).

    fake_activation: antes de cada tecla, avisa a janela de que ela "foi
        ativada" (sem trocar a janela em primeiro plano). Funciona em jogos que
        guardam o estado ativo a partir dessas mensagens.
    sync: usa SendMessage (síncrono) em vez de PostMessage.
    Use o Diagnóstico de segundo plano da interface para saber qual funciona."""

    def __init__(self, hwnd_getter, send_char: bool = True, fake_activation: bool = False, sync: bool = False):
        super().__init__()
        self._hwnd_getter = hwnd_getter
        self.send_char = send_char
        self.fake_activation = fake_activation
        self.sync = sync

    def _send(self, key: str, down: bool, alt_held: bool = False) -> bool:
        hwnd = self._hwnd_getter()
        if not hwnd:
            raise InputError("janela do jogo não disponível para envio de teclas")
        if down and self.fake_activation:
            win32.fake_activate(hwnd, self.sync)
        return win32.post_key(hwnd, win32.vk_code(key), down,
                              send_char=self.send_char and win32.is_char_key(key), alt_held=alt_held,
                              sync=self.sync)

    def game_has_focus(self) -> bool:
        hwnd = self._hwnd_getter()
        return bool(hwnd) and win32.foreground_window() == hwnd

    def combo_modes(self) -> list[str]:
        modes = ["estado", "mensagem"]
        if self.game_has_focus():
            modes.append("sistema")
        return modes

    def tap_combo(self, combo: str, mode: str, sleep_fn, duration: float = 0.05) -> None:
        mods, key = win32.parse_combo(combo)
        if not mods or mode == "mensagem":
            return self.tap(combo, sleep_fn, duration)
        hwnd = self._hwnd_getter()
        if not hwnd:
            raise InputError("janela do jogo não disponível")
        with self._lock:
            if mode == "sistema":
                if win32.foreground_window() != hwnd:
                    raise InputError("teclado do sistema só com o jogo em primeiro plano")
                ok = win32.send_combo(mods, key, duration)
            else:
                if self.fake_activation:
                    win32.fake_activate(hwnd, self.sync)
                ok = win32.post_combo_with_state(hwnd, mods, key, duration)
            self._account(ok, win32.normalize_combo(combo), True)

    def click(self, x: int, y: int, mode: str = "mensagem") -> bool:
        hwnd = self._hwnd_getter()
        if not hwnd:
            raise InputError("janela do jogo não disponível para o clique")
        if mode == "cursor":
            if win32.foreground_window() != hwnd:
                raise InputError("clique com o cursor só com o jogo em primeiro plano")
            return win32.send_click(hwnd, x, y)
        if self.fake_activation:
            win32.fake_activate(hwnd, self.sync)
        return win32.post_click(hwnd, x, y, sync=self.sync)

    def wheel(self, x: int, y: int, notches: int, mode: str = "mensagem") -> bool:
        hwnd = self._hwnd_getter()
        if not hwnd:
            raise InputError("janela do jogo não disponível para a rodinha do mouse")
        if mode == "cursor":
            if win32.foreground_window() != hwnd:
                raise InputError("rodinha com o cursor só com o jogo em primeiro plano")
            return win32.send_wheel(hwnd, x, y, notches)
        if self.fake_activation:
            win32.fake_activate(hwnd, self.sync)
        return win32.post_wheel(hwnd, x, y, notches, sync=self.sync)

    def right_drag(self, x: int, y: int, dx: int, dy: int, mode: str = "cursor") -> bool:
        hwnd = self._hwnd_getter()
        if not hwnd:
            raise InputError("janela do jogo não disponível para arrastar")
        if mode == "cursor":
            if win32.foreground_window() != hwnd:
                raise InputError("arrastar com o cursor só com o jogo em primeiro plano")
            return win32.send_right_drag(hwnd, x, y, dx, dy)
        if self.fake_activation:
            win32.fake_activate(hwnd, self.sync)
        return win32.post_right_drag(hwnd, x, y, dx, dy, sync=self.sync)


BACKENDS = {
    "postmessage": "PostMessage simples",
    "postmessage_ativacao": "PostMessage + ativação simulada",
    "sendmessage_ativacao": "SendMessage + ativação simulada",
    "sendinput": "SendInput (só com o jogo em primeiro plano)",
}


def make_backend(name: str, hwnd_getter, send_char: bool = True) -> InputBackend:
    if name == "postmessage":
        return PostMessageInput(hwnd_getter, send_char)
    if name == "postmessage_ativacao":
        return PostMessageInput(hwnd_getter, send_char, fake_activation=True)
    if name == "sendmessage_ativacao":
        return PostMessageInput(hwnd_getter, send_char, fake_activation=True, sync=True)
    if name == "sendinput":
        return SendInputBackend(hwnd_getter)
    raise ValueError(f"método de envio desconhecido: {name}")


class SendInputBackend(InputBackend):
    """Teclado do sistema (SendInput). Só envia com o jogo em primeiro plano;
    caso contrário NÃO envia e NÃO rouba o foco — o macro aguarda."""

    def __init__(self, hwnd_getter):
        super().__init__()
        self._hwnd_getter = hwnd_getter
        self.blocked_no_focus = 0

    def game_has_focus(self) -> bool:
        hwnd = self._hwnd_getter()
        return bool(hwnd) and win32.foreground_window() == hwnd

    def _send(self, key: str, down: bool, alt_held: bool = False) -> bool:
        if down and not self.game_has_focus():
            self.blocked_no_focus += 1
            raise InputError("jogo não está em primeiro plano; tecla não enviada (backend sendinput)")
        return win32.send_key(win32.vk_code(key), down)

    def click(self, x: int, y: int, mode: str = "cursor") -> bool:
        if not self.game_has_focus():
            self.blocked_no_focus += 1
            raise InputError("jogo não está em primeiro plano; clique não enviado (backend sendinput)")
        return win32.send_click(self._hwnd_getter(), x, y)

    def wheel(self, x: int, y: int, notches: int, mode: str = "cursor") -> bool:
        if not self.game_has_focus():
            raise InputError("jogo não está em primeiro plano; rodinha não enviada (backend sendinput)")
        return win32.send_wheel(self._hwnd_getter(), x, y, notches)

    def right_drag(self, x: int, y: int, dx: int, dy: int, mode: str = "cursor") -> bool:
        if not self.game_has_focus():
            raise InputError("jogo não está em primeiro plano; arrasto não enviado (backend sendinput)")
        return win32.send_right_drag(self._hwnd_getter(), x, y, dx, dy)


class RecordingInput(InputBackend):
    """Backend de teste: registra eventos e repassa a um alvo opcional (simulador)."""

    def __init__(self, sink=None, fail_keys: set[str] | None = None, click_sink=None):
        super().__init__()
        self.sink = sink
        self.click_sink = click_sink
        self.clicks: list[tuple[int, int]] = []
        self.events: list[tuple[str, bool]] = []
        self.fail_keys = fail_keys or set()

    def _send(self, key: str, down: bool, alt_held: bool = False) -> bool:
        if key in self.fail_keys:
            return False
        self.events.append((key, down))
        if self.sink is not None:
            self.sink(key, down)
        return True

    focused = True
    combo_modes_list = ["estado", "mensagem", "sistema"]

    def game_has_focus(self) -> bool:
        return self.focused

    def combo_modes(self) -> list[str]:
        return [m for m in self.combo_modes_list if m != "sistema" or self.focused]

    def tap_combo(self, combo: str, mode: str, sleep_fn, duration: float = 0.05) -> None:
        self.combo_log = getattr(self, "combo_log", []) + [(combo, mode)]
        mods, key = win32.parse_combo(combo)
        ok_modes = getattr(self, "combo_mode_ok", None)
        if mods and ok_modes is not None and mode not in ok_modes:
            return   # teste: este jeito de enviar não chega ao jogo (como o Alt por mensagem no DMO)
        self.tap(combo, sleep_fn, duration)

    def click(self, x: int, y: int, mode: str = "mensagem") -> bool:
        self.clicks.append((int(x), int(y)))
        self.click_modes = getattr(self, "click_modes", []) + [mode]
        if self.click_sink is not None:
            self.click_sink(int(x), int(y), mode)
        return True

    def wheel(self, x: int, y: int, notches: int, mode: str = "mensagem") -> bool:
        self.wheels = getattr(self, "wheels", []) + [(int(x), int(y), int(notches), mode)]
        return True

    def right_drag(self, x: int, y: int, dx: int, dy: int, mode: str = "cursor") -> bool:
        self.drags = getattr(self, "drags", []) + [(int(x), int(y), int(dx), int(dy), mode)]
        if getattr(self, "drag_sink", None) is not None:
            self.drag_sink(int(x), int(y), int(dx), int(dy), mode)
        return True
