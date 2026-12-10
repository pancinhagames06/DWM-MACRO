"""Captura da janela do jogo."""
from __future__ import annotations

from typing import Protocol

import numpy as np

from . import win32
from .logging_setup import get_logger

log = get_logger("capture")


class CaptureError(RuntimeError):
    pass


class FrameSource(Protocol):
    def grab(self) -> np.ndarray: ...


def validate_frame(frame: np.ndarray | None, black_threshold: float = 6.0,
                   min_size: tuple[int, int] = (64, 64)) -> np.ndarray:
    """Levanta CaptureError se o quadro for inválido (vazio, pequeno ou preto)."""
    if frame is None or not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.shape[2] != 3:
        raise CaptureError("quadro inválido ou vazio")
    h, w = frame.shape[:2]
    if w < min_size[0] or h < min_size[1]:
        raise CaptureError(f"quadro pequeno demais: {w}x{h}")
    mean = float(frame[::8, ::8].mean())
    if mean < black_threshold:
        raise CaptureError(f"quadro preto (brilho médio {mean:.1f}) — o jogo pode não permitir "
                           f"captura em segundo plano por este método")
    return frame


class WindowCapture:
    """Captura a área cliente de uma janela pelo título."""

    def __init__(self, title_contains: str, method: str = "printwindow",
                 black_threshold: float = 6.0, min_size: tuple[int, int] = (640, 480)):
        self.title_contains = title_contains
        self.method = method
        self.black_threshold = black_threshold
        self.min_size = min_size
        self.hwnd: int | None = None
        self.title: str = ""

    def locate(self) -> int:
        wins = win32.find_windows(self.title_contains)
        if not wins:
            raise CaptureError(f"janela contendo '{self.title_contains}' não encontrada")
        if len(wins) > 1:
            log.warning("mais de uma janela corresponde a '%s'; usando a primeira: %s",
                        self.title_contains, [t for _, t in wins])
        self.hwnd, self.title = wins[0]
        w, h = win32.client_size(self.hwnd)
        log.info("janela encontrada: '%s' hwnd=%s área cliente=%dx%d", self.title, self.hwnd, w, h)
        if w < self.min_size[0] or h < self.min_size[1]:
            raise CaptureError(f"área cliente {w}x{h} menor que o mínimo {self.min_size}")
        return self.hwnd

    def grab(self) -> np.ndarray:
        if self.hwnd is None or not win32.is_window(self.hwnd):
            self.locate()
        assert self.hwnd is not None
        if win32.is_minimized(self.hwnd):
            raise CaptureError("janela do jogo está minimizada — captura impossível")
        try:
            if self.method == "printwindow":
                frame = win32.capture_printwindow(self.hwnd)
            else:
                frame = win32.capture_screen_region(self.hwnd)
        except OSError as exc:
            raise CaptureError(f"falha de captura ({self.method}): {exc}") from exc
        return validate_frame(frame, self.black_threshold, (64, 64))
