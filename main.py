"""Macro DMO — ponto de entrada.

    python main.py               abre a interface (configuração + controle do farm)
    python main.py --simulador   interface usando o jogo simulado (para conhecer sem o jogo)
    python main.py --console     executa o farm sem interface, com a configuração salva

Atalhos padrão (configuráveis na interface): F11 pausa/retoma · F12 para · Pause emergência.
"""
from __future__ import annotations

import argparse
import sys
import time


def run_console(cfg_path: str) -> int:
    from dmo_macro import win32
    from dmo_macro.config import ConfigError, load_config
    from dmo_macro.gui.services import FarmRunner, GameLink
    from dmo_macro.logging_setup import get_logger, setup_logging

    try:
        cfg = load_config(cfg_path)
    except ConfigError as exc:
        print(f"Erro na configuração: {exc}\nAbra a interface (python main.py) para corrigir.")
        return 2
    setup_logging(cfg.logging.level, cfg.logging.dir, to_file=False)   # a sessão começa no runner.start
    log = get_logger("main")
    if not win32.IS_WINDOWS:
        log.error("o modo console controla o jogo pela API do Windows; execute no Windows "
                  "(ou use python main.py --simulador)")
        return 2
    runner = FarmRunner(GameLink())
    try:
        runner.start(cfg_path)
    except Exception as exc:
        log.error("não foi possível iniciar: %s", exc)
        return 1
    import threading

    def read_commands():
        print("Comandos: 'retomar' (autoriza a retomada após um CAPTCHA fechado) · 'parar'")
        for line in sys.stdin:
            cmd = line.strip().lower()
            if cmd in ("retomar", "r"):
                runner.authorize_captcha()
            elif cmd in ("parar", "p", "sair"):
                runner.stop()
    threading.Thread(target=read_commands, daemon=True).start()
    warned = None
    try:
        while runner.running:
            runner.poll_hotkeys()
            info = runner.bot.captcha if runner.bot is not None else None
            if info is not None and info is not warned:
                warned = info
                print("\a\n*** CAPTCHA DETECTADO — farm parado. Responda no jogo e depois digite 'retomar'. ***")
                if info.images:
                    print("    recorte salvo em:", info.images[0])
            time.sleep(0.03)
    except KeyboardInterrupt:
        runner.stop()
    runner.join(5)
    return 0


def main() -> int:
    from dmo_macro.paths import ensure_cwd, is_frozen
    base = ensure_cwd()  # config/, templates/ e logs/ sempre relativos à pasta do projeto
    (base / "config").mkdir(exist_ok=True)
    ap = argparse.ArgumentParser(description="Macro DMO")
    ap.add_argument("--config", default="config/config.yaml")
    ap.add_argument("--simulador", action="store_true", help="usar o jogo simulado")
    ap.add_argument("--console", action="store_true", help="executar sem interface")
    args = ap.parse_args()
    if args.console:
        return run_console(args.config)
    try:
        from dmo_macro.gui.app import run
    except ImportError as exc:
        msg = (f"Interface indisponível ({exc}). Instale o Python do python.org (inclui tkinter) "
               f"ou use --console.")
        print(msg)
        if is_frozen():
            _error_box(msg)
        return 2
    try:
        run(args.config, simulate=args.simulador)
    except Exception as exc:  # no executável não há console: mostra o erro numa caixa e grava em logs/
        import traceback
        (base / "logs").mkdir(exist_ok=True)
        (base / "logs" / "erro_ao_abrir.txt").write_text(traceback.format_exc(), encoding="utf-8")
        if is_frozen():
            _error_box(f"O Macro DMO fechou com erro:\n{exc}\n\nDetalhes em logs\\erro_ao_abrir.txt")
        raise
    return 0


def _error_box(text: str) -> None:
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text, "Macro DMO", 0x10)
    except Exception:
        pass


if __name__ == "__main__":
    sys.exit(main())
