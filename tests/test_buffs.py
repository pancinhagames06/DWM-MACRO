"""Renovação de buffs: usa o atalho, confirma o aviso 'Same Buff is already effected' com Enter."""
import json

import cv2

from dmo_macro.buffs import BuffManager
from dmo_macro.clock import SimClock
from dmo_macro.farm import FarmBot
from dmo_macro.input_backend import RecordingInput
from dmo_macro.sim.game import SimConfig, SimGame

BUFFS = {"ALT+8": 120.0, "ALT+9": 120.0, "ALT+0": 120.0}   # buff de "2 h" encolhido para 2 min


def dialog_template(cfg, tmp_path):
    g = SimGame(cfg, SimConfig(seed=1, npc_pos=None, effects=False, buffs=dict(BUFFS)))
    g.on_key("ALT", True); g.on_key("8", True); g.on_key("8", False)
    g.on_key("8", True); g.on_key("8", False); g.on_key("ALT", False)
    assert g.buff_dialog == "ALT+8"
    frame = g.grab()
    x, y, w, h = g.buff_dialog_box
    p = tmp_path / "aviso.png"
    cv2.imwrite(str(p), frame[y:y + h, x:x + w])
    return p


def env(cfg, tmp_path, template=True, n=3):
    cfg.hp.on_low = "ignore"
    b = cfg.buffs
    b.enabled = True
    b.confirm_template = str(dialog_template(cfg, tmp_path)) if template else str(tmp_path / "nao.png")
    b.state_file = str(tmp_path / "estado_buffs.json")
    b.check_every_s = 2.0
    for i in range(n):
        b.list[i].update(enabled=True, interval_min=1.5)   # renova a cada 90 s
    clock = SimClock()
    g = SimGame(cfg, SimConfig(seed=2, npc_pos=None, effects=False, buffs=dict(BUFFS), monster_spawn_radius=2.0),
                clock)
    inp = RecordingInput(sink=g.on_key)
    return clock, g, inp, FarmBot(cfg, g, inp, clock)


def test_buffs_are_applied_then_renewed_before_expiring_without_opening_chat(cfg, tmp_path):
    clock, g, inp, bot = env(cfg, tmp_path)
    gaps = []
    # depois de aplicado pela 1ª vez, um buff nunca pode vencer
    clock.add_listener(lambda t, dt: gaps.extend(k for k in BUFFS if k in g.buff_until and g.buff_until[k] < t))
    bot.run(max_time=400)
    kinds = [(k, what) for _, k, what in g.buff_log]
    for k in BUFFS:
        assert (k, "aplicado") in kinds                       # 1ª vez: sem aviso
        assert sum(1 for kk, w in kinds if kk == k and w == "renovado") >= 3   # depois: aviso + Enter
    assert not gaps                                           # nenhum buff venceu
    assert g.chat_typed == 0 and not g.chat_open              # Enter nunca abriu o chat
    assert g.buff_dialog is None
    assert g.kills > 0                                        # e o farm continuou
    assert json.loads((tmp_path / "estado_buffs.json").read_text())["ultimo_uso"]


def test_restart_does_not_renew_before_time(cfg, tmp_path):
    clock, g, inp, bot = env(cfg, tmp_path, n=1)
    bot.run(max_time=20)
    assert len(g.buff_log) == 1
    clock2 = SimClock()
    bm = BuffManager(cfg.buffs, RecordingInput(), clock2.sleep, clock2.now, lambda: None)
    assert bm.due() == []                                     # estado salvo: ainda faltam ~90 s
    assert 60 < bm.next_in(cfg.buffs.list[0]) <= 90


def test_without_dialog_image_buffs_stay_off(cfg, tmp_path, caplog):
    import logging
    clock, g, inp, bot = env(cfg, tmp_path, template=False)
    with caplog.at_level(logging.WARNING, logger="dmo"):
        bot.run(max_time=30)
    assert g.buff_log == [] and g.chat_typed == 0
    assert any("buffs desligados" in r.getMessage() for r in caplog.records)


def test_buff_key_validation(cfg):
    import pytest
    from dmo_macro.config import ConfigError, validate
    cfg.buffs.list[0].update(enabled=True, key="F11")     # atalho do macro
    with pytest.raises(ConfigError):
        validate(cfg)
