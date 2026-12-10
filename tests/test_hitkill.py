"""Modo hitkill: troca de alvo assim que o golpe fatal acerta."""
from dmo_macro.clock import SimClock
from dmo_macro.farm import FarmBot
from dmo_macro.input_backend import RecordingInput
from dmo_macro.sim.game import SimConfig, SimGame


def run(cfg, mode, seconds=120, **sim):
    cfg.combat.mode = mode
    cfg.hp.on_low = "ignore"
    clock = SimClock()
    base = dict(seed=3, n_monsters=12, monster_spawn_radius=2.5, npc_pos=None, normal_dps=0.3,
                hitkill_anim_s=1.5, hit_delay_s=0.3, respawn_s=8.0, effects=False)
    base.update(sim)
    game = SimGame(cfg, SimConfig(**base), clock)
    inp = RecordingInput(sink=game.on_key)
    bot = FarmBot(cfg, game, inp, clock)
    bot.run(max_time=seconds)
    return game, bot, inp


def test_hitkill_is_much_faster_than_normal(cfg):
    import copy
    g_n, _, _ = run(copy.deepcopy(cfg), "normal")
    g_h, bot, inp = run(copy.deepcopy(cfg), "hitkill")
    assert g_h.kills >= 2.0 * g_n.kills, (g_n.kills, g_h.kills)
    assert bot.stats["hitkill_switches"] >= 50
    assert bot.stats["attacks"] <= bot.stats["hitkill_switches"] * 1.3  # ~1 ataque por abate
    assert g_h.attacks_without_target == 0 and inp.held_keys == set()


def test_switch_happens_during_animation_not_after(cfg):
    """A troca acontece bem antes de a animação de 1,5 s terminar."""
    game, bot, _ = run(cfg, "hitkill", seconds=40)
    tabs = [t for t, k, d in game.log_keys if k == "TAB" and d]
    attacks = [t for t, k, d in game.log_keys if k == "1" and d]
    gaps = []
    for a in attacks[:-1]:
        nxt = next((t for t in tabs if t > a), None)
        if nxt is not None:
            gaps.append(nxt - a)
    gaps.sort()
    median = gaps[len(gaps) // 2]
    assert median < 0.3 + 1.5 * 0.5, median  # golpe (0,3 s) + menos da metade da animação


def test_dying_target_is_skipped(cfg):
    game, bot, _ = run(cfg, "hitkill", seconds=60, monsters_at=[(0.5, 0.3), (-0.6, 0.4), (0.2, -0.7)],
                       respawn_s=1000)
    assert game.kills == 3
    assert bot.stats["dying_skipped"] >= 1


def test_resistant_monsters_are_not_abandoned(cfg):
    """Monstros que não morrem num golpe: barra cai um degrau e para — nada de troca precoce."""
    game, bot, _ = run(cfg, "hitkill", seconds=90, tanky_ids=tuple(range(12)))
    assert bot.stats["hitkill_switches"] == 0
    assert game.kills >= 20


def test_mixed_monsters(cfg):
    game, bot, _ = run(cfg, "hitkill", seconds=90, tanky_ids=tuple(range(0, 12, 2)))
    assert game.kills >= 40
    assert bot.stats["hitkill_switches"] >= 20


def test_out_of_reach_target_is_dropped(cfg):
    """O golpe nunca acerta (o jogo não executa o ataque): troca de alvo após N ataques sem efeito."""
    game, bot, _ = run(cfg, "hitkill", seconds=30, monsters_at=[(0.5, 0.3)], respawn_s=1000,
                       item_keys={"1": ("hp", 0.0)})  # no simulador, "1" vira um item inerte
    assert bot.stats["no_hit_switches"] >= 1
    assert game.kills == 0
