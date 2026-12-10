"""Testes de ponta a ponta da máquina de estados contra o jogo simulado."""
import math

import pytest

from conftest import holds, make_env
from dmo_macro.farm import State
from dmo_macro.input_backend import InputError


def attack_presses(game):
    return [t for t, k, d in game.log_keys if k == "1" and d]


def test_normal_farm_kills_monsters_and_attacks_only_validated(cfg):
    clock, game, inp, bot = make_env(cfg, seed=1, n_monsters=5)
    bot.run(max_time=180)
    assert game.kills >= 10
    assert game.attacks_without_target == 0
    assert bot.stats["attack_without_target_blocked"] == 0
    assert inp.held_keys == set() and game.held == set()


def test_attack_never_sent_without_validated_target(cfg):
    """Se o estado ATTACKING for alcançado sem validação, o ataque é bloqueado."""
    clock, game, inp, bot = make_env(cfg, n_monsters=0, npc_pos=None)
    bot.state = State.ATTACKING
    bot.target_validated = False
    bot.step()
    assert attack_presses(game) == []
    assert bot.state == State.SELECTING_TARGET
    assert bot.stats["attack_without_target_blocked"] == 1


def test_every_attack_preceded_by_valid_selection(cfg):
    """Cada sequência de ataques começa depois de um TAB que validou um monstro."""
    clock, game, inp, bot = make_env(cfg, seed=2, n_monsters=4)
    seen = []

    def listener(old, new, reason):
        seen.append((clock.now(), old, new, reason))
    bot.state_listeners.append(listener)
    bot.run(max_time=90)
    for t, old, new, reason in seen:
        if new == State.ATTACKING and old == State.SELECTING_TARGET:
            assert "alvo validado" in reason
    assert bot.stats["tab_invalid"] >= 1  # o NPC foi rejeitado em algum momento


def test_tab_is_rate_limited_and_bounded(cfg):
    clock, game, inp, bot = make_env(cfg, n_monsters=0, npc_pos=None)
    bot.run(max_time=60)
    tabs = [t for t, k, d in game.log_keys if k == "TAB" and d]
    gaps = [b - a for a, b in zip(tabs, tabs[1:])]
    assert min(gaps) >= cfg.timing.tab_interval_s - 1e-6
    # sem monstros: no máximo max_tab_attempts_after_step por passo (+ ciclos de seleção iniciais)
    assert len(tabs) <= bot.stats["patrol_steps"] * cfg.targeting.max_tab_attempts_after_step + cfg.targeting.max_tab_attempts


def test_hp_drop_triggers_target_switch(cfg):
    """Monstro 'forte' tira muito HP: o macro interrompe e faz TAB antes de voltar a atacar."""
    cfg.hp.on_low = "ignore"
    clock, game, inp, bot = make_env(cfg, monsters_at=[(0.8, 0.4), (-1.2, 0.8)], npc_pos=None,
                                     n_strong=0, respawn_s=1000)
    game.monsters[0].strong = True
    switch_t = []

    def listener(old, new, reason):
        if "trocando de alvo" in reason:
            switch_t.append(clock.now())
    bot.state_listeners.append(listener)
    bot.run(max_time=25)
    assert bot.stats["target_switches_hp"] >= 1
    t0 = switch_t[0]
    after = [(t, k) for t, k, d in game.log_keys if d and t >= t0 and k in ("TAB", "1")]
    assert after[0][1] == "TAB"  # validação de novo alvo antes de atacar


def test_low_hp_pauses_and_releases_keys(cfg):
    cfg.hp.on_drop = "ignore"
    clock, game, inp, bot = make_env(cfg, monsters_at=[(0.8, 0.4)], npc_pos=None, respawn_s=1000)
    game.monsters[0].strong = True
    game.monsters[0].hp = 50.0  # não morre
    bot.run(max_time=30)
    assert bot.control.paused and "HP baixo" in bot.control.pause_reason
    assert game.held == set()


def test_no_monsters_patrols_and_never_attacks(cfg):
    clock, game, inp, bot = make_env(cfg, n_monsters=0, npc_pos=None)
    bot.run(max_time=60)
    assert attack_presses(game) == []
    assert bot.stats["patrol_steps"] >= 10
    assert bot.stats["combats"] == 0


def test_patrol_uses_short_steps(cfg):
    clock, game, inp, bot = make_env(cfg, n_monsters=0, npc_pos=None)
    bot.run(max_time=60)
    hs = holds(game)
    assert hs, "nenhum movimento"
    assert max(d for _, _, d in hs) <= cfg.navigation.step_duration_s + 0.06
    assert len({k for k, _, _ in hs}) >= 3  # alterna direções


def test_patrol_stays_inside_nest_radius(cfg):
    cfg.navigation.nest_radius = 2.5
    clock, game, inp, bot = make_env(cfg, n_monsters=0, npc_pos=None, nest_radius=2.5)
    bot.run(max_time=240)
    assert game.max_player_dist <= 2.5 + 0.6
    assert game.max_player_dist >= 1.0  # cobriu a área de fato
    assert bot.stats["boundary_returns"] >= 1


def test_patrol_finds_monster_and_stops_moving(cfg):
    """Monstro fora do alcance do TAB inicial: a patrulha anda, encontra e para para combater."""
    clock, game, inp, bot = make_env(cfg, monsters_at=[(-2.5, 3.0)], npc_pos=None, respawn_s=1000)
    bot.run(max_time=120, until=lambda b: game.kills >= 1)
    assert game.kills == 1
    hs = holds(game)
    first_attack = attack_presses(game)[0]
    assert all(s + d <= first_attack + 1e-6 or s > first_attack for _, s, d in hs)  # sem andar enquanto ataca


def test_obstacle_collision_detected_and_bot_not_stuck(cfg):
    obstacles = [(0.6, -3.0, 1.2, 3.0)]  # parede logo à direita
    clock, game, inp, bot = make_env(cfg, n_monsters=0, npc_pos=None, obstacles=obstacles)
    positions = []
    bot.state_listeners.append(lambda o, n, r: positions.append((round(game.px, 1), round(game.py, 1))))
    bot.run(max_time=150)
    assert bot.stats["blocked_steps"] >= 1
    assert len(set(positions)) >= 8  # continuou se movendo para outras células
    assert game.max_player_dist <= cfg.navigation.nest_radius + 0.6


def test_pause_and_resume(cfg):
    clock, game, inp, bot = make_env(cfg, n_monsters=0, npc_pos=None)
    events = {"paused_at": None}

    def ctrl(t, dt):
        if events["paused_at"] is None and t >= 5.0:
            bot.control.pause("teste")
            events["paused_at"] = t
        if t >= 15.0 and bot.control.paused:
            bot.control.resume()
    clock.add_listener(ctrl)
    bot.run(max_time=30)
    during = [e for e in game.log_keys if 5.2 <= e[0] <= 14.9 and e[2]]
    assert during == []  # nenhuma tecla pressionada durante a pausa
    assert any(e[0] > 15.0 for e in game.log_keys)  # retomou
    downs = [e for e in game.log_keys if e[0] < 5.3]
    held_at_pause = set()
    for t, k, d in downs:
        held_at_pause.add(k) if d else held_at_pause.discard(k)
    assert held_at_pause == set()


def test_emergency_stop_during_movement_releases_keys(cfg):
    clock, game, inp, bot = make_env(cfg, n_monsters=0, npc_pos=None)

    def ctrl(t, dt):
        if game.held & {"W", "A", "S", "D"} and t > 3.0:
            bot.control.stop()
    clock.add_listener(ctrl)
    bot.run(max_time=60)
    assert bot.state == State.STOPPED
    assert clock.now() < 10
    assert game.held == set() and inp.held_keys == set()


def test_transient_capture_failure_recovers(cfg):
    clock, game, inp, bot = make_env(cfg, seed=1, n_monsters=5)

    def ctrl(t, dt):
        if 10.0 <= t < 10.06:
            game.fail_capture_until = t + 0.8
    clock.add_listener(ctrl)
    bot.run(max_time=60)
    assert bot.stats["capture_failures"] >= 1
    assert game.kills >= 3
    assert bot.error_recoveries == 0


def test_black_frame_is_capture_failure(cfg):
    clock, game, inp, bot = make_env(cfg, n_monsters=3)
    game.black_capture_until = 1e9
    bot.run(max_time=60)
    assert bot.state == State.STOPPED
    assert bot.stats["capture_failures"] >= cfg.recovery.max_capture_failures
    assert attack_presses(game) == []


def test_persistent_capture_failure_goes_error_then_stops(cfg):
    clock, game, inp, bot = make_env(cfg, n_monsters=3)
    states = []
    bot.state_listeners.append(lambda o, n, r: states.append(n))
    game.capture_fail_forever = True
    bot.run(max_time=120)
    assert State.ERROR in states
    assert bot.state == State.STOPPED
    assert bot.error_recoveries == cfg.recovery.max_error_recoveries + 1
    assert game.held == set()


def test_capture_recovers_after_error_state(cfg):
    clock, game, inp, bot = make_env(cfg, seed=1, n_monsters=5)
    game.capture_fail_forever = True
    clock.add_listener(lambda t, dt: setattr(game, "capture_fail_forever", t < 4.0))
    bot.run(max_time=60)
    assert bot.error_recoveries >= 1
    assert game.kills >= 2


def test_sendinput_without_focus_waits_and_does_not_type(cfg, monkeypatch):
    """Backend sendinput: sem foco no jogo, não envia tecla nem rouba o foco."""
    from dmo_macro import input_backend
    from dmo_macro.farm import FarmBot
    from dmo_macro.clock import SimClock
    from dmo_macro.sim.game import SimGame, SimConfig

    sent = []
    monkeypatch.setattr(input_backend.win32, "foreground_window", lambda: 999)
    monkeypatch.setattr(input_backend.win32, "send_key", lambda vk, down: sent.append((vk, down)) or True)
    monkeypatch.setattr(input_backend.win32, "vk_code", lambda k: 1)
    focus_calls = []
    monkeypatch.setattr(input_backend.win32, "bring_to_front", lambda h: focus_calls.append(h))
    inp = input_backend.SendInputBackend(lambda: 123)
    clock = SimClock()
    game = SimGame(cfg, SimConfig(n_monsters=2), clock)
    bot = FarmBot(cfg, game, inp, clock)
    bot.run(max_time=15)
    assert [s for s in sent if s[1]] == []
    assert inp.blocked_no_focus >= 1
    assert focus_calls == []
    with pytest.raises(InputError):
        inp.key_down("TAB")


def test_input_failure_releases_and_recovers(cfg):
    """Falha de envio (retorno False) é registrada sem travar o macro."""
    clock, game, inp, bot = make_env(cfg, seed=1, n_monsters=4)
    inp.fail_keys = {"W"}
    bot.run(max_time=60)
    assert inp.failed_events >= 1
    assert bot.state == State.STOPPED and bot.stats["patrol_steps"] >= 1
    assert game.held == set()


def _walks(game):
    return [e for e in game.log_keys if e[1] in ("W", "A", "S", "D") and e[2]]


def test_patrol_disabled_waits_for_respawn_in_place(cfg):
    """Área limpa por habilidade: sem patrulha, o personagem não anda e volta a matar quando reaparecem."""
    cfg.navigation.enabled = False
    clock, game, inp, bot = make_env(cfg, monsters_at=[(0.8, 0.4), (-0.7, 0.5), (0.3, -0.8)], npc_pos=None,
                                     respawn_s=12.0, monster_spawn_radius=1.2)  # reaparecem ali perto
    bot.run(max_time=60)
    assert _walks(game) == []
    assert game.kills >= 6  # matou, esperou o respawn e matou de novo
    assert bot.stats["respawn_waits"] >= 1 and bot.stats["patrol_steps"] == 0
    assert bot.stats["respawn_probes"] >= 2  # continua testando com TAB enquanto espera
    probes = [t for t, k, d in game.log_keys if k == "TAB" and d]
    assert len(probes) <= 60 / cfg.navigation.respawn_probe_s * 3  # sem spam de TAB


def test_patrol_waits_idle_time_before_walking(cfg):
    cfg.navigation.patrol_after_idle_s = 10.0
    clock, game, inp, bot = make_env(cfg, n_monsters=0, npc_pos=None)
    bot.run(max_time=30)
    walks = _walks(game)
    assert walks and min(t for t, _k, _d in walks) >= 10.0  # só andou depois de 10 s sem monstros


def test_patrol_enabled_default_still_patrols(cfg):
    clock, game, inp, bot = make_env(cfg, n_monsters=0, npc_pos=None)
    bot.run(max_time=20)
    assert bot.stats["patrol_steps"] >= 5
