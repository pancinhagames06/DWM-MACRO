"""Registros do macro, organizados por SESSÃO.

Uma sessão = um "Iniciar → Parar" do macro. Cada sessão tem:
    logs/farm_AAAAMMDD_HHMMSS.log         o registro de texto
    logs/frames/AAAAMMDD_HHMMSS/          capturas anotadas (se ligadas)
    logs/captcha/AAAAMMDD_HHMMSS/         recortes do CAPTCHA (se ligados)
    logs/desvios/AAAAMMDD_HHMMSS/         quadro de cada desvio do chefe (máx. 60 por sessão)
    logs/caixa_preta/AAAAMMDD_HHMMSS/     13 s de tela em volta de desvios/quedas de HP/morte (dungeon)

Ao começar uma sessão nova, só a sessão anterior é mantida (ficam sempre a última e a
penúltima); todo o resto — registros antigos, capturas soltas do formato antigo — é apagado.
Antes do primeiro "Iniciar", as mensagens ficam em memória e entram no começo do registro.
"""
from __future__ import annotations

import logging
import logging.handlers
import os
import re
import shutil
from collections import deque
from datetime import datetime
from pathlib import Path

FMT = "%(asctime)s.%(msecs)03d | %(levelname)-7s | %(name)-10s | %(message)s"
DATEFMT = "%Y-%m-%d %H:%M:%S"
KEEP_SESSIONS = 2
SESSION_RE = re.compile(r"^(?P<prefix>[a-z]+)_(?P<id>\d{8}_\d{6})\.log(\.\d+)?$")
STAMP_RE = re.compile(r"^(\d{8}_\d{6})")
SESSION_DIRS = ("frames", "captcha", "desvios", "caixa_preta")

_state: dict = {"dir": None, "id": None, "file_handler": None, "buffer": None}


class _BufferHandler(logging.Handler):
    """Guarda as últimas mensagens antes de existir um arquivo de sessão."""

    def __init__(self, capacity: int = 2000):
        super().__init__()
        self.records: deque[logging.LogRecord] = deque(maxlen=capacity)

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def setup_logging(level: str = "INFO", log_dir: str | Path = "logs", console: bool = True,
                  file_prefix: str = "farm", to_file: bool = True) -> Path | None:
    """Prepara o logger 'dmo'. Com to_file=True já abre uma sessão (modo console/simulação);
    com to_file=False (interface) o arquivo só nasce no primeiro start_session()."""
    root = logging.getLogger("dmo")
    root.setLevel(getattr(logging, str(level).upper(), logging.INFO))
    for h in list(root.handlers):
        root.removeHandler(h)
        h.close()
    root.propagate = False
    _state.update(dir=Path(log_dir), id=None, file_handler=None)
    if console:
        ch = logging.StreamHandler()
        ch.setFormatter(logging.Formatter(FMT, DATEFMT))
        root.addHandler(ch)
    buf = _BufferHandler()
    buf.setFormatter(logging.Formatter(FMT, DATEFMT))
    root.addHandler(buf)
    _state["buffer"] = buf
    if to_file:
        return start_session(log_dir, prefix=file_prefix)
    return None


def start_session(log_dir: str | Path | None = None, prefix: str = "farm",
                  keep: int = KEEP_SESSIONS) -> Path | None:
    """Começa uma sessão nova: apaga as sessões antigas (fica só a anterior) e abre o registro novo."""
    if os.environ.get("DMO_NO_SESSION"):
        return None
    log_dir = Path(log_dir or _state["dir"] or "logs")
    log_dir.mkdir(parents=True, exist_ok=True)
    sid = datetime.now().strftime("%Y%m%d_%H%M%S")
    t = datetime.now().timestamp()
    while (log_dir / f"{prefix}_{sid}.log").exists() or sid == _state.get("id"):  # duas no mesmo segundo
        t += 1
        sid = datetime.fromtimestamp(t).strftime("%Y%m%d_%H%M%S")
    removed, freed = prune_sessions(log_dir, keep=max(0, keep - 1), prefix=prefix)

    root = logging.getLogger("dmo")
    old = _state.get("file_handler")
    if old is not None:
        root.removeHandler(old)
        old.close()
    log_file = log_dir / f"{prefix}_{sid}.log"
    fh = logging.handlers.RotatingFileHandler(log_file, maxBytes=20_000_000, backupCount=1, encoding="utf-8")
    fh.setFormatter(logging.Formatter(FMT, DATEFMT))
    fh.setLevel(root.level)
    buf = _state.get("buffer")
    if buf is not None and old is None:
        for rec in buf.records:      # o que aconteceu antes do primeiro Iniciar
            fh.handle(rec)
    if buf is not None:
        root.removeHandler(buf)
        _state["buffer"] = None
    root.addHandler(fh)
    _state.update(dir=log_dir, id=sid, file_handler=fh)
    if removed:
        logging.getLogger("dmo.logs").info(
            "limpeza de registros: %d item(ns) de sessões antigas apagado(s), %.1f MB liberados "
            "(ficam só as 2 últimas sessões)", removed, freed / 1e6)
    return log_file


def session_dir(kind: str, log_dir: str | Path | None = None) -> Path:
    """Pasta da sessão atual para capturas ('frames') ou recortes do CAPTCHA ('captcha')."""
    base = Path(_state["dir"] or log_dir or "logs")
    sid = _state["id"]
    p = base / kind / sid if sid else base / kind
    p.mkdir(parents=True, exist_ok=True)
    return p


def _size(p: Path) -> int:
    try:
        if p.is_dir():
            return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
        return p.stat().st_size
    except OSError:
        return 0


def _delete(p: Path) -> int:
    size = _size(p)
    try:
        if p.is_dir():
            shutil.rmtree(p)
        else:
            p.unlink()
        return size
    except OSError:
        return -1   # em uso / sem permissão: tenta de novo na próxima sessão


def prune_sessions(log_dir: str | Path, keep: int = 1, prefix: str = "farm") -> tuple[int, int]:
    """Apaga tudo de sessões mais antigas que as `keep` mais recentes (com o mesmo prefixo).
    Retorna (itens apagados, bytes liberados)."""
    log_dir = Path(log_dir)
    if not log_dir.is_dir():
        return 0, 0
    ids: set[str] = set()
    other: set[str] = set()          # sessões de outro tipo (ex.: simulação) não são mexidas aqui
    for f in log_dir.iterdir():
        m = SESSION_RE.match(f.name)
        if f.is_file() and m:
            (ids if m.group("prefix") == prefix else other).add(m.group("id"))
    kept = sorted(ids)[-keep:] if keep > 0 else []
    oldest_kept = kept[0] if kept else None
    removed = freed = 0

    def drop(p: Path):
        nonlocal removed, freed
        n = _delete(p)
        if n >= 0:
            removed += 1
            freed += n

    for f in list(log_dir.iterdir()):
        m = SESSION_RE.match(f.name)
        if f.is_file() and m and m.group("prefix") == prefix and m.group("id") not in kept:
            drop(f)
    for kind in SESSION_DIRS:
        d = log_dir / kind
        if not d.is_dir():
            continue
        for item in list(d.iterdir()):
            m = STAMP_RE.match(item.name)
            if item.is_dir():
                # pasta de sessão: fica só se for de uma sessão mantida
                if m and (m.group(1) in kept or m.group(1) in other):
                    continue
                drop(item)
            elif item.is_file():
                # formato antigo (arquivos soltos): ficam só os do período das sessões mantidas
                if m and oldest_kept and m.group(1) >= oldest_kept:
                    continue
                drop(item)
    return removed, freed


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"dmo.{name}")
