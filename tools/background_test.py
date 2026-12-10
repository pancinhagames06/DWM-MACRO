"""Teste de execução em SEGUNDO PLANO no seu computador (Windows).

Comprova, em vez de presumir, o que funciona com o jogo sem foco:
  1. captura por PrintWindow e por cópia de tela, com o jogo em foco e sem foco;
  2. envio de TAB por PostMessage com o jogo SEM foco (verifica se o painel
     de alvo mudou);
  3. envio de movimento (W) por PostMessage sem foco (verifica se o cenário
     se moveu);
  4. (opcional, --sendinput) o mesmo com SendInput e o jogo EM foco.

Gera logs/relatorio_segundo_plano.txt. Coloque o personagem perto de
monstros, sem alvo selecionado, antes de começar.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from dmo_macro import win32  # noqa: E402
from dmo_macro.capture import CaptureError, validate_frame  # noqa: E402
from dmo_macro.config import load_config  # noqa: E402
from dmo_macro.input_backend import PostMessageInput, SendInputBackend  # noqa: E402
from dmo_macro.vision.motion import MotionEstimator  # noqa: E402
from dmo_macro.vision.target import TargetValidator  # noqa: E402

report: list[str] = []


def out(line=""):
    print(line)
    report.append(line)


def try_capture(hwnd, method):
    try:
        f = win32.capture_printwindow(hwnd) if method == "printwindow" else win32.capture_screen_region(hwnd)
        validate_frame(f)
        return f, "OK"
    except (OSError, CaptureError) as exc:
        return None, f"FALHOU ({exc})"


def countdown(msg, s=5):
    print(msg)
    for i in range(s, 0, -1):
        print(f"  {i}...", end="\r")
        time.sleep(1)
    print()


def tab_test(cfg, hwnd, inp, label):
    v = TargetValidator(cfg.target_panel)
    f0, _ = try_capture(hwnd, "printwindow")
    if f0 is None:
        f0, _ = try_capture(hwnd, "screen")
    if f0 is None:
        out(f"[{label}] TAB: impossível testar (sem captura)")
        return None
    before = v.read(f0)
    try:
        inp.key_down(cfg["keys"]["target"])
        time.sleep(0.05)
        inp.key_up(cfg["keys"]["target"])
    except Exception as exc:
        out(f"[{label}] TAB: envio falhou: {exc}")
        return False
    time.sleep(0.6)
    f1, _ = try_capture(hwnd, "printwindow")
    if f1 is None:
        f1, _ = try_capture(hwnd, "screen")
    after = v.read(f1)
    changed = (before.present != after.present or before.valid != after.valid
               or abs(before.hp_fraction - after.hp_fraction) > 0.05)
    out(f"[{label}] TAB: painel antes={before.present} depois={after.present} ({after.reason}) → "
        f"{'O JOGO RECEBEU' if changed else 'sem efeito visível'}")
    return changed


def move_test(cfg, hwnd, inp, label):
    me = MotionEstimator(cfg.motion.roi, 0.35, 0.0)
    f0, _ = try_capture(hwnd, "printwindow")
    if f0 is None:
        out(f"[{label}] movimento: sem captura por PrintWindow para medir")
        return None
    me.update(f0)
    key = cfg["keys"]["forward"]
    try:
        inp.key_down(key)
        time.sleep(0.6)
    finally:
        inp.release_all()
    time.sleep(0.3)
    f1, _ = try_capture(hwnd, "printwindow")
    m = me.update(f1) if f1 is not None else None
    moved = m is not None and m.magnitude > 8 and m.response > 0.05
    out(f"[{label}] movimento ({key} 0.6 s): deslocamento do cenário "
        f"{(m.magnitude if m else 0):.1f}px resp={(m.response if m else 0):.2f} → "
        f"{'O PERSONAGEM ANDOU' if moved else 'sem movimento detectado'}")
    return moved


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(ROOT / "config" / "config.yaml"))
    ap.add_argument("--sendinput", action="store_true", help="também testa SendInput com o jogo em foco")
    args = ap.parse_args()
    if not win32.IS_WINDOWS:
        sys.exit("execute no Windows, com o jogo aberto")
    cfg = load_config(args.config)
    win32.set_dpi_aware()
    wins = win32.find_windows(cfg.window.title_contains)
    if not wins:
        sys.exit(f"janela contendo '{cfg.window.title_contains}' não encontrada (ajuste window.title_contains)")
    hwnd, title = wins[0]
    out(f"Relatório de segundo plano — {time.strftime('%Y-%m-%d %H:%M:%S')}")
    out(f"Janela: '{title}'  área cliente {win32.client_size(hwnd)}")
    out()

    countdown("Passo 1: CLIQUE NO JOGO para deixá-lo em foco. Capturando em 5 s.")
    for m in ("printwindow", "screen"):
        out(f"Captura com foco    | {m:11s}: {try_capture(hwnd, m)[1]}")
    countdown("Passo 2: CLIQUE EM OUTRA JANELA (ex.: este console) e coloque-a POR CIMA de parte do jogo. "
              "Não minimize o jogo. Capturando em 5 s.")
    fg = win32.foreground_window()
    out(f"Jogo em foco agora? {'SIM' if fg == hwnd else 'NÃO'}")
    for m in ("printwindow", "screen"):
        out(f"Captura sem foco    | {m:11s}: {try_capture(hwnd, m)[1]}")
    out("  (OK com 'screen' sem foco só é válido se a janela não estiver coberta na região analisada)")
    out()

    pm = PostMessageInput(lambda: hwnd, cfg.input.get("postmessage_send_char", True))
    countdown("Passo 3: mantenha OUTRA janela em foco. Enviando TAB e W por PostMessage em 5 s.")
    out(f"Jogo em foco durante o teste? {'SIM (teste inválido para segundo plano)' if win32.foreground_window() == hwnd else 'NÃO'}")
    tab_bg = tab_test(cfg, hwnd, pm, "PostMessage/sem foco")
    move_bg = move_test(cfg, hwnd, pm, "PostMessage/sem foco")
    out()

    if args.sendinput:
        si = SendInputBackend(lambda: hwnd)
        countdown("Passo 4: CLIQUE NO JOGO (foco). Enviando TAB e W por SendInput em 5 s.")
        tab_test(cfg, hwnd, si, "SendInput/com foco")
        move_test(cfg, hwnd, si, "SendInput/com foco")
        out()

    out("CONCLUSÃO:")
    if tab_bg and move_bg:
        out("  Entrada em segundo plano por PostMessage FUNCIONA neste jogo/sistema. Use input.backend: postmessage.")
    elif tab_bg or move_bg:
        out("  PostMessage funcionou PARCIALMENTE (veja acima). Segundo plano não é confiável; prefira sendinput.")
    else:
        out("  O jogo NÃO aceitou PostMessage sem foco. Segundo plano NÃO é suportado por este método: use "
            "input.backend: sendinput e mantenha o jogo em primeiro plano (o macro aguarda, sem roubar o foco).")
    path = ROOT / "logs" / "relatorio_segundo_plano.txt"
    path.parent.mkdir(exist_ok=True)
    path.write_text("\n".join(report), encoding="utf-8")
    print(f"\nRelatório salvo em {path}")


if __name__ == "__main__":
    main()
