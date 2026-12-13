"""Habilidades: rotação por prioridade, recarga, DS mínimo, área, só habilidades."""
import pytest

from dmo_macro.clock import SimClock
from dmo_macro.config import ConfigError, default_config, save_config
from dmo_macro.farm import FarmBot
from dmo_macro.input_backend import RecordingInput
from dmo_macro.sim.game import SimConfig, SimGame
from dmo_macro.skills import SkillManager

SK = {"F3": {"cooldown": 8.0, "ds_cost": 15.0, "aoe_radius": 1.2}, "F1": {"cooldown": 3.0, "ds_cost": 5.0}}


def mgr(**over):
    cfg = {"enabled": True, "only_skills": False, "gap_s": 0.6, "cooldown_margin_s": 0.3, "list": [
        {"name": "Area", "enabled": True, "key": "F3", "cooldown_s": 8.0, "area": True, "min_monsters": 3,
         "min_ds_pct": 15},
        {"name": "Unico", "enabled": True, "key": "F1", "cooldown_s": 3.0, "area": False, "min_monsters": 1,
         "min_ds_pct": 5},
        {"name": "Desligada", "enabled": False, "key": "F2", "cooldown_s": 1.0}]}
    cfg.update(over)
    return SkillManager(cfg, "1")


def test_priority_cooldown_gap_and_conditions():
    m = mgr()
    c = m.choose(0.0, ds_pct=80, near=4)
    assert c.key == "F3" and c.is_skill
    m.used(c, 0.0)
    assert m.choose(0.3, ds_pct=80, near=4).key == "1"            # intervalo entre habilidades
    c = m.choose(0.7, ds_pct=80, near=4)
    assert c.key == "F1"                                           # F3 em recarga → próxima
    m.used(c, 0.7)
    assert m.choose(1.5, 80, 4).key == "1"                         # ambas em recarga
    assert m.choose(8.2, 80, 4).key == "F1"                        # F3 ainda em recarga (8 s + folga 0,3)
    assert m.choose(8.4, 80, 4).key == "F3"
    assert m.choose(8.4, 80, 2).key == "F1"                        # poucos monstros: pula a de área
    assert m.choose(8.4, 10, 4).key == "F1"                        # DS 10% < 15%: pula a de área
    assert m.choose(8.4, 3, 4).key == "1"                          # DS baixo demais para as duas
    assert m.choose(8.4, None, None).key == "1"                    # sem leitura: não arrisca


def test_only_skills_and_basic_not_allowed():
    m = mgr(only_skills=True)
    m.used(m.choose(0, 80, 4), 0)
    assert m.choose(0.2, 80, 4) is None
    m2 = mgr()
    m2.used(m2.choose(0, 80, 4), 0)
    assert m2.choose(0.2, 80, 4, allow_basic=False) is None
    assert SkillManager({"enabled": False, "list": []}, "1").choose(0).key == "1"
    assert m.next_ready_in(0.2) == pytest.approx(0.4)


def run(mode, seconds=120):
    cfg = default_config()
    cfg.combat.mode, cfg.hp.on_low = "hitkill", "ignore"
    cfg["items"].rules[1].update(enabled=True, key="9", below_pct=30.0)
    sk = cfg.combat.skills
    if mode != "basico":
        sk.enabled, sk.only_skills = True, mode == "so"
        sk.list[2].update(enabled=True, name="Flower Vine", key="F3", cooldown_s=8.0, area=True, min_monsters=3,
                          min_ds_pct=15)
        sk.list[0].update(enabled=True, name="Golpe", key="F1", cooldown_s=3.0, min_ds_pct=5)
    clock = SimClock()
    g = SimGame(cfg, SimConfig(seed=4, n_monsters=14, monster_spawn_radius=2.2, npc_pos=None, normal_dps=0.3,
                               hitkill_anim_s=0.3, hit_delay_s=1.0, respawn_s=8.0, effects=False, skills=SK,
                               ds_regen_per_s=0.3), clock)
    inp = RecordingInput(sink=g.on_key)
    bot = FarmBot(cfg, g, inp, clock)
    bot.run(max_time=seconds)
    return g, bot, inp


def test_skills_increase_kills_and_respect_cooldowns():
    g0, _, _ = run("basico")
    g, bot, inp = run("com")
    assert g.kills >= 1.15 * g0.kills, (g0.kills, g.kills)
    assert [x for x in g.skill_ignored if x[2] in ("recarga", "sem alvo")] == []
    assert len(g.skill_uses) >= 30 and bot.stats["skills_used"] == len(g.skill_uses)
    assert any(k == "9" for _, k in g.items_used)  # DS reposto com item
    assert inp.held_keys == set() and g.held == set()


def test_only_skills_never_basic_attack():
    g, bot, inp = run("so")
    assert not [e for e in g.log_keys if e[1] == "1" and e[2]]
    assert len(g.skill_uses) >= 20 and g.kills >= 20
    assert [x for x in g.skill_ignored if x[2] == "recarga"] == []


def test_skill_config_validation(tmp_path):
    cfg = default_config()
    cfg.combat.skills.list[0]["key"] = "ALT+"
    with pytest.raises(ConfigError):
        save_config(cfg, tmp_path / "a.yaml")
    cfg = default_config()
    cfg.combat.skills.list[0].update(enabled=True, key="F12")  # igual ao atalho de parar
    with pytest.raises(ConfigError, match="atalho do macro"):
        save_config(cfg, tmp_path / "b.yaml")


def test_skill_that_did_not_fire_gets_its_cooldown_back():
    m = SkillManager({"enabled": True, "gap_s": 0.6, "cooldown_margin_s": 0.3,
                      "list": [{"name": "F2", "enabled": True, "key": "F2", "cooldown_s": 20.0, "min_ds_pct": 10},
                               {"name": "T5", "enabled": True, "key": "5", "cooldown_s": 120.0, "min_ds_pct": 0}]},
                     "1")
    c = m.choose(0, 90)
    assert c.key == "F2"
    m.used(c, 0, 90)
    m.verify(1.3, 90.5)                 # DS não caiu: o jogo ignorou a tecla
    assert m.next_ready_in(1.3) == 0 and m.not_fired == 1
    assert m.choose(1.3, 90).key == "F2"
    m.used(m.choose(1.3, 90), 1.3, 90)
    m.verify(2.6, 80.5)                 # agora saiu (gastou ~9,5%)
    assert m.choose(3.5, 80).key == "5"  # F2 em recarga de verdade
    m.used(m.choose(3.5, 80), 3.5, 80)  # habilidade sem DS mínimo não é conferida
    assert 1 not in m.pending
    # item de DS no meio da conferência: não cancela a recarga
    m2 = SkillManager(m.cfg, "1")
    m2.used(m2.choose(0, 50), 0, 50)
    m2.verify(1.3, 75, ds_item_recent=True)
    assert m2.choose(1.3, 75).key == "5"
