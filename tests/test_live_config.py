"""Configuração salva com o macro rodando é aplicada na hora (caso real do log de 11/12 10:17–10:25)."""
import copy
import logging

from dmo_macro.clock import SimClock
from dmo_macro.farm import FarmBot
from dmo_macro.input_backend import RecordingInput
from dmo_macro.sim.game import SimConfig, SimGame

SK = {"F4": {"cooldown": 8.0, "ds_cost": 26.0, "aoe_radius": 1.5}}


def env(cfg):
    cfg.combat.mode, cfg.hp.on_low = "hitkill", "ignore"
    cfg["items"].rules[1].update(enabled=True, key="9", below_pct=30.0, cooldown_s=8.0)
    sk = cfg.combat.skills
    sk.enabled, sk.only_skills = True, True
    sk.list[3].update(enabled=True, name="F4 PiedShin", key="F4", cooldown_s=8.0, area=True, min_monsters=1,
                      min_ds_pct=30)
    clock = SimClock()
    g = SimGame(cfg, SimConfig(seed=4, n_monsters=14, monster_spawn_radius=2.2, npc_pos=None, normal_dps=0.3,
                               hitkill_anim_s=0.3, hit_delay_s=1.0, respawn_s=8.0, effects=False, skills=SK), clock)
    inp = RecordingInput(sink=g.on_key)
    return clock, g, inp, FarmBot(cfg, g, inp, clock)


def test_item_rule_changed_while_running_is_applied(cfg, caplog):
    clock, g, inp, bot = env(cfg)
    new = copy.deepcopy(cfg)
    new["items"].rules[1].update(key="0", below_pct=50.0)
    clock.add_listener(lambda t, dt: bot.request_config(new) if 40.0 <= t < 40.05 else None)
    with caplog.at_level(logging.INFO, logger="dmo"):
        bot.run(max_time=120)
    before = [k for t, k in g.items_used if t < 40]
    after = [(t, k) for t, k in g.items_used if t > 40.2]
    assert before and set(before) == {"9"}
    assert after and {k for _, k in after} == {"0"}  # atalho novo
    assert any("configuração aplicada" in r.getMessage() and "0 abaixo de 50%" in r.getMessage()
               for r in caplog.records)


def test_threshold_change_takes_effect(cfg):
    """Com 30% o DS chegava a ~17%; com 50% aplicado ao vivo, o item é usado bem antes."""
    clock, g, inp, bot = env(cfg)
    lows = []
    clock.add_listener(lambda t, dt: lows.append((t, g.ds)))
    new = copy.deepcopy(cfg)
    new["items"].rules[1].update(below_pct=50.0)
    clock.add_listener(lambda t, dt: bot.request_config(new) if 40.0 <= t < 40.05 else None)
    bot.run(max_time=120)
    min_before = min(d for t, d in lows if 10 < t < 40)
    min_after = min(d for t, d in lows if t > 55)
    assert min_after > min_before + 10, (min_before, min_after)


def test_skill_cooldown_preserved_and_restart_warning(cfg, caplog):
    clock, g, inp, bot = env(cfg)
    new = copy.deepcopy(cfg)
    new.input.backend = "sendinput"
    clock.add_listener(lambda t, dt: bot.request_config(new) if 30.0 <= t < 30.05 else None)
    with caplog.at_level(logging.INFO, logger="dmo"):
        bot.run(max_time=60)
    assert [x for x in g.skill_ignored if x[2] == "recarga"] == []  # sem reapertar F4 antes da hora
    assert any("só valem depois de Parar e Iniciar" in r.getMessage() and "envio" in r.getMessage()
               for r in caplog.records)
    assert bot.stats["config_reloads"] == 1
