"""Uso de itens (HP/DS do Digimon) e combinações de teclas."""
import pytest

from conftest import make_env
from dmo_macro import win32
from dmo_macro.input_backend import RecordingInput


def enable(cfg, hp_key="8", ds_key="ALT+3", hp_below=60.0, ds_below=30.0):
    r = cfg["items"].rules
    r[0].update(enabled=True, key=hp_key, below_pct=hp_below)
    r[1].update(enabled=True, key=ds_key, below_pct=ds_below)


def test_parse_and_normalize_combos():
    assert win32.parse_combo("alt+1") == (["ALT"], "1")
    assert win32.normalize_combo("shift + alt + f3") == "ALT+SHIFT+F3"
    assert len(win32.GAME_SHORTCUTS) == 30
    assert "ALT+0" in win32.GAME_SHORTCUTS and "F10" in win32.GAME_SHORTCUTS and "0" in win32.GAME_SHORTCUTS
    for k in win32.GAME_SHORTCUTS:
        win32.parse_combo(k)
    with pytest.raises(ValueError):
        win32.parse_combo("WIN+1")
    with pytest.raises(ValueError):
        win32.parse_combo("ALT+")


def test_combo_press_order_and_release():
    inp = RecordingInput()
    inp.key_down("ALT+3")
    assert inp.held_keys == {"ALT+3"}
    inp.key_up("ALT+3")
    assert inp.events == [("ALT", True), ("3", True), ("3", False), ("ALT", False)]
    inp.key_down("ALT+5")
    inp.key_down("W")
    released = inp.release_all()
    assert set(released) == {"ALT+5", "W"} and inp.held_keys == set()
    assert inp.events[-3:] == [("5", False), ("ALT", False), ("W", False)] or ("W", False) in inp.events[-3:]


def test_hp_item_used_when_below_threshold(cfg):
    enable(cfg)
    clock, game, inp, bot = make_env(cfg, monsters_at=[(0.8, 0.4)], npc_pos=None, respawn_s=1000,
                                     normal_dps=6.0, damage_per_hit=0.02, regen_per_s=0.0)
    bot.run(max_time=40)
    hp_uses = [t for t, k in game.items_used if k == "8"]
    assert hp_uses, "item de HP não foi usado"
    gaps = [b - a for a, b in zip(hp_uses, hp_uses[1:])]
    assert all(g >= cfg["items"].rules[0].cooldown_s - 1e-6 for g in gaps)
    assert bot.stats["items_used"] == len(game.items_used)
    assert game.held == set()


def test_ds_item_with_alt_combo(cfg):
    enable(cfg)
    clock, game, inp, bot = make_env(cfg, monsters_at=[(0.8, 0.4)], npc_pos=None, respawn_s=1000,
                                     damage_per_hit=0.02, ds_per_attack=8.0, normal_dps=0.0)
    bot.run(max_time=40)
    assert any(k == "ALT+3" for _, k in game.items_used)
    assert game.ds > 0
    assert "ALT" not in game.held


def test_no_item_above_threshold(cfg):
    enable(cfg)
    clock, game, inp, bot = make_env(cfg, n_monsters=0, npc_pos=None)
    bot.run(max_time=30)
    assert game.items_used == []


def test_disabled_rules_and_master_switch(cfg):
    clock, game, inp, bot = make_env(cfg, monsters_at=[(0.8, 0.4)], npc_pos=None, respawn_s=1000,
                                     normal_dps=6.0, damage_per_hit=0.02, regen_per_s=0.0)
    bot.run(max_time=20)  # regras desligadas por padrão
    assert game.items_used == []
    enable(cfg)
    cfg["items"].enabled = False
    clock, game, inp, bot = make_env(cfg, monsters_at=[(0.8, 0.4)], npc_pos=None, respawn_s=1000,
                                     normal_dps=6.0, damage_per_hit=0.02, regen_per_s=0.0)
    bot.run(max_time=20)
    assert game.items_used == []


def test_ineffective_item_rule_gets_disabled(cfg):
    """Atalho errado/item acabou: barra não sobe → regra desativada após N tentativas."""
    enable(cfg, hp_key="7")  # no simulador "7" não é item
    cfg.hp.on_low = "ignore"
    clock, game, inp, bot = make_env(cfg, monsters_at=[(0.8, 0.4)], npc_pos=None, respawn_s=1000,
                                     normal_dps=1.5, damage_per_hit=0.0, regen_per_s=0.0)
    bot.run(max_time=90)
    sevens = [e for e in game.log_keys if e[1] == "7" and e[2]]
    assert len(sevens) == cfg["items"].max_ineffective
    assert bot.items.states[0].disabled


def test_unreadable_bar_never_triggers_item(cfg):
    enable(cfg)
    cfg.bars.digimon_hp.colors = ["#00ff00"]  # cor errada: leitura inválida
    clock, game, inp, bot = make_env(cfg, monsters_at=[(0.8, 0.4)], npc_pos=None, respawn_s=1000,
                                     normal_dps=6.0, damage_per_hit=0.02, regen_per_s=0.0)
    bot.run(max_time=25)
    assert not any(k == "8" for _, k in game.items_used)


def test_items_not_used_while_paused(cfg):
    enable(cfg)
    clock, game, inp, bot = make_env(cfg, monsters_at=[(0.8, 0.4)], npc_pos=None, respawn_s=1000,
                                     normal_dps=6.0, damage_per_hit=0.02, regen_per_s=0.0)
    clock.add_listener(lambda t, dt: bot.control.pause("teste") if t >= 2.0 and not bot.control.paused else None)
    bot.run(max_time=30)
    assert all(t < 2.2 for t, _ in game.items_used)


def test_more_urgent_hp_item_fires_while_first_is_being_checked(cfg):
    from dmo_macro.input_backend import RecordingInput
    from dmo_macro.items import ItemManager
    from dmo_macro.sim.game import SimConfig, SimGame
    cfg["items"].rules = [
        {"name": "Chocolate", "enabled": True, "bar": "hp", "below_pct": 80.0, "key": "0", "cooldown_s": 10.0},
        {"name": "Poção forte", "enabled": True, "bar": "hp", "below_pct": 45.0, "key": "8", "cooldown_s": 5.0},
    ]
    g = SimGame(cfg, SimConfig(seed=1, npc_pos=None, effects=False, item_keys={}))
    inp = RecordingInput()
    im = ItemManager(cfg["items"], cfg.bars, inp, lambda s: None)
    g.hp = 70
    im.check(g.grab(), 0.0)
    assert im.check(g.grab(), 0.1) == ["Chocolate"]
    g.hp = 30                     # golpe forte de chefe logo depois
    im.check(g.grab(), 1.0)
    assert im.check(g.grab(), 1.1) == ["Poção forte"]   # não espera a conferência do chocolate
    assert [k for k, d in inp.events if d] == ["0", "8"]


def test_low_bar_reading_is_valid_and_triggers_item():
    """DS 8%: a cor ocupa menos de 5% da região, mas o pedaço cheio começa na esquerda — é leitura boa
    (antes virava 'barra vazia/coberta' e o item de DS nunca era usado)."""
    import numpy as np
    from dmo_macro.vision.bars import BarReader
    cfg = {"roi": [0.0, 0.0, 1.0, 1.0], "colors": ["#01b4ff"], "tolerance": 30, "min_pixels_pct": 5.0,
           "min_confidence": 0.5}
    f = np.zeros((10, 200, 3), np.uint8)
    f[3:7, 0:16] = (255, 180, 1)                       # BGR do #01b4ff, 8% da largura, 40% da altura
    r = BarReader(cfg).read(f)
    assert r.ok and 6 <= r.pct <= 10, r.detail
    f2 = np.zeros((10, 200, 3), np.uint8)
    f2[3:7, 120:126] = (255, 180, 1)                  # mancha solta no meio: continua não confiável
    assert not BarReader(cfg).read(f2).ok
