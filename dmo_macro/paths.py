"""Pasta base do programa (funciona rodando pelo Python ou pelo executável).

O executável fica em <projeto>/MacroDMO/MacroDMO.exe. A configuração, os
modelos (templates/) e os logs ficam na pasta do projeto, compartilhados
com a versão em Python — calibrar em um vale para o outro.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_base() -> Path:
    """Pasta do projeto: onde ficam config/, templates/ e logs/."""
    if is_frozen():
        exe_dir = Path(sys.executable).resolve().parent
        for cand in (exe_dir, exe_dir.parent):
            if (cand / "config").is_dir() or (cand / "templates").is_dir():
                return cand
        return exe_dir
    return Path(__file__).resolve().parents[1]


def bundled(rel: str) -> Path:
    """Arquivo empacotado junto do executável (cópia de segurança dos modelos e do ícone)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    return base / rel


def ensure_cwd() -> Path:
    """Muda o diretório de trabalho para a pasta do projeto (atalho, duplo clique, etc.)."""
    base = app_base()
    os.chdir(base)
    return base


def icon_path() -> Path | None:
    for p in (app_base() / "assets" / "icone.ico", bundled("assets/icone.ico")):
        if p.exists():
            return p
    return None
