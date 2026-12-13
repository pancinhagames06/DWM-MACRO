"""Sessões de registro: ficam sempre só a última e a penúltima (registro + capturas + CAPTCHA)."""
import logging
import os
import time
from pathlib import Path

import pytest

from dmo_macro import logging_setup as L


@pytest.fixture
def logs(tmp_path, monkeypatch):
    monkeypatch.delenv("DMO_NO_SESSION", raising=False)
    d = tmp_path / "logs"
    d.mkdir()
    # situação real da pasta do usuário: vários registros e milhares de capturas soltas (formato antigo)
    for sid in ("20261209_164124", "20261210_085345", "20261211_115033", "20261211_123613"):
        (d / f"farm_{sid}.log").write_text("x" * 100)
    (d / "farm_20261210_130451.log.1").write_text("y" * 100)        # backup do rotativo antigo
    (d / "simulacao_20261209_163658.log").write_text("")
    fr = d / "frames"
    fr.mkdir()
    for name in ("20261210_085550_INITIALIZING.png", "20261211_115820_SEARCHING_TARGET.png",
                 "20261211_124000_ATTACKING.png"):
        (fr / name).write_bytes(b"\0" * 1000)
    (d / "captcha").mkdir()
    (d / "captcha" / "20261210_090000_desafio.png").write_bytes(b"\0" * 10)
    (d / "erro_ao_abrir.txt").write_text("fica")
    yield d
    L.setup_logging("INFO", tmp_path / "outro", console=False, to_file=False)


def names(d: Path):
    return sorted(str(p.relative_to(d)).replace(os.sep, "/") for p in d.rglob("*") if p.is_file())


def test_first_start_keeps_only_previous_session_and_cleans_old_frames(logs):
    L.setup_logging("INFO", logs, console=False, to_file=False)
    logging.getLogger("dmo.gui").info("antes do Iniciar")
    f = L.start_session(logs)
    left = names(logs)
    logs_left = [n for n in left if n.startswith("farm_")]
    assert logs_left == ["farm_20261211_123613.log", f.name]            # penúltima + última
    assert "frames/20261211_124000_ATTACKING.png" in left               # da sessão mantida
    assert "frames/20261210_085550_INITIALIZING.png" not in left        # antigas apagadas
    assert "frames/20261211_115820_SEARCHING_TARGET.png" not in left
    assert not any(n.startswith("captcha/") for n in left)
    assert "simulacao_20261209_163658.log" in left and "erro_ao_abrir.txt" in left
    for h in logging.getLogger("dmo").handlers:
        h.flush()
    text = f.read_text(encoding="utf-8")
    assert "antes do Iniciar" in text and "limpeza de registros" in text


def test_each_new_start_drops_the_oldest(logs):
    L.setup_logging("INFO", logs, console=False, to_file=False)
    made = []
    for _ in range(3):
        made.append(L.start_session(logs))
        fd = L.session_dir("frames")
        (fd / "x.jpg").write_bytes(b"\0" * 10)
        logging.getLogger("dmo.farm").info("sessão %s", fd.name)
    left = names(logs)
    assert [n for n in left if n.startswith("farm_")] == [made[1].name, made[2].name]
    sess = {n.split("/")[1] for n in left if n.startswith("frames/") and n.count("/") == 2}
    assert sess == {made[1].stem.split("_", 1)[1], made[2].stem.split("_", 1)[1]}
    assert not [n for n in left if n.startswith("frames/") and n.count("/") == 1]   # nenhuma solta


def test_farm_saves_jpeg_frames_in_session_folder_with_limit(logs, cfg):
    from dmo_macro.clock import SimClock
    from dmo_macro.farm import FarmBot
    from dmo_macro.input_backend import RecordingInput
    from dmo_macro.sim.game import SimConfig, SimGame
    L.setup_logging("INFO", logs, console=False, to_file=False)
    L.start_session(logs)
    cfg.logging.dir = str(logs)
    cfg.logging.save_debug_frames = True
    cfg.logging.debug_frame_every_s = 1.0
    cfg.logging.max_debug_frames = 5
    clock = SimClock()
    g = SimGame(cfg, SimConfig(seed=1, npc_pos=None, effects=False), clock)
    FarmBot(cfg, g, RecordingInput(sink=g.on_key), clock).run(max_time=20)
    shots = list(L.session_dir("frames").glob("*"))
    assert len(shots) == 5 and all(p.suffix == ".jpg" for p in shots)


def test_no_session_env_is_respected(tmp_path, monkeypatch):
    monkeypatch.setenv("DMO_NO_SESSION", "1")
    assert L.start_session(tmp_path) is None
    assert not list(tmp_path.iterdir())
