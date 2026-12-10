"""Diagnóstico de entrada em segundo plano.

Com o jogo FORA do primeiro plano, testa cada método de envio: captura o
painel do alvo, envia TAB pelo método, captura de novo e verifica se o
painel mudou. Para no primeiro método que funcionar. O resultado diz,
com evidência, se o jogo aceita comandos em segundo plano e como.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np

from .logging_setup import get_logger
from .vision.roi import crop

log = get_logger("diag")


@dataclass
class DiagResult:
    method: str
    label: str
    worked: bool | None  # None = teste inválido (jogo estava em foco / falha)
    detail: str


def panel_changed(validator, roi, f0: np.ndarray, f1: np.ndarray) -> tuple[bool, str]:
    s0, s1 = validator.read(f0), validator.read(f1)
    c0, _ = crop(f0, roi)
    c1, _ = crop(f1, roi)
    diff = float(np.abs(c0.astype(np.int16) - c1.astype(np.int16)).mean()) if c0.shape == c1.shape else 255.0
    changed = s1.present and (s0.present != s1.present or abs(s0.hp_fraction - s1.hp_fraction) > 0.05
                              or diff > 12.0)
    return changed, (f"antes: {s0.reason}; depois: {s1.reason}; diferença no painel {diff:.1f}")


def run_background_diagnosis(methods: list[tuple[str, str, Callable[[], None]]],
                             capture: Callable[[], np.ndarray], validator, panel_roi,
                             is_focused: Callable[[], bool], sleep: Callable[[float], None],
                             settle_s: float = 0.7, stop_at_first: bool = True) -> list[DiagResult]:
    results: list[DiagResult] = []
    for name, label, send_tab in methods:
        if is_focused():
            r = DiagResult(name, label, None, "o jogo estava em primeiro plano — teste inválido para segundo plano")
            results.append(r)
            log.warning("diagnóstico %s: %s", label, r.detail)
            continue
        try:
            f0 = capture()
            send_tab()
            sleep(settle_s)
            f1 = capture()
        except Exception as exc:
            r = DiagResult(name, label, None, f"falha durante o teste: {exc}")
            results.append(r)
            log.warning("diagnóstico %s: %s", label, r.detail)
            continue
        if is_focused():
            r = DiagResult(name, label, None, "o jogo veio para o primeiro plano durante o teste — teste inválido")
            results.append(r)
            continue
        changed, detail = panel_changed(validator, panel_roi, f0, f1)
        r = DiagResult(name, label, changed, detail)
        results.append(r)
        log.info("diagnóstico de segundo plano — %s: %s (%s)", label,
                 "FUNCIONOU" if changed else "sem efeito", detail)
        if changed and stop_at_first:
            break
        sleep(0.5)
    return results


def summarize(results: list[DiagResult]) -> str:
    ok = [r for r in results if r.worked]
    if ok:
        return (f"O jogo ACEITA comandos em segundo plano com: {ok[0].label}. "
                f"Use este método e confira também o movimento (aba Patrulha → Medir agora, com o jogo sem foco).")
    if all(r.worked is None for r in results):
        return "Teste inválido: o jogo estava em primeiro plano ou a captura falhou. Repita clicando em outra janela."
    return ("Nenhum método funcionou: este jogo só aceita comandos quando está em PRIMEIRO PLANO. "
            "Para farmar, deixe o DMO na frente. Ative 'Aguardar quando o jogo sair do primeiro plano' para o "
            "macro pausar sozinho quando você trocar de janela e retomar quando voltar.")
