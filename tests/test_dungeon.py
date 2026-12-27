"""Modo dungeon: chefes em sequência, andar até o primeiro, contar vitórias e clicar em Re-Enter."""
import logging

import cv2
import pytest

from dmo_macro.clock import SimClock
from dmo_macro.farm import FarmBot, State
from dmo_macro.input_backend import RecordingInput
from dmo_macro.sim.game import SimConfig, SimGame
from dmo_macro.vision.button import ButtonFinder

DG = {"bosses": [(0.0, 6.0), (0.5, 1.2), (-0.8, 1.0), (1.0, 0.8)], "boss_hits": 6, "spawn_delay_s": 2.0,
      "button_delay_s": 1.5, "loading_s": 3.0, "boss_dps": 9.0}
SK = {"F2": {"cooldown": 6.0, "ds_cost": 10.0}, "F5": {"cooldown": 10.0, "ds_cost": 0.0}}


def save_template(cfg, tmp_path, scale=1.0):
    g = SimGame(cfg, SimConfig(seed=1, npc_pos=None, effects=False, dungeon=dict(DG)))
    g.force_button = True
    frame = g.grab()
    x, y, w, h = g.button_box
    tpl = frame[y:y + h, x:x + w]
    if scale != 1.0:
        tpl = cv2.resize(tpl, None, fx=scale, fy=scale)
    p = tmp_path / "reenter.png"
    cv2.imwrite(str(p), tpl)
    return p


def env(cfg, tmp_path, dg=None, template=True, **sim):
    cfg.combat.mode = "hitkill"          # a dungeon ignora o hitkill (chefe não morre num golpe)
    cfg.hp.on_low = "switch_target"      # idem: não troca de alvo no chefe
    d = cfg.dungeon
    d.enabled = True
    d.next_boss_wait_s = 6.0
    if template:
        d.reenter.template = str(save_template(cfg, tmp_path))
    else:
        d.reenter.template = str(tmp_path / "nao_existe.png")
    sk = cfg.combat.skills
    sk.enabled = True
    sk.list[1].update(enabled=True, name="Sprout Rush", key="F2", cooldown_s=6.0, area=True, min_monsters=3)
    sk.list[2].update(enabled=True, name="Tamer F5", key="F5", cooldown_s=10.0)
    cfg["items"].rules[0].update(enabled=True, key="8", below_pct=50.0, cooldown_s=5.0)
    clock = SimClock()
    g = SimGame(cfg, SimConfig(seed=3, npc_pos=None, effects=False, dungeon=dict(dg or DG), skills=SK, **sim),
                clock)
    inp = RecordingInput(sink=g.on_key, click_sink=g.on_click)
    return clock, g, inp, FarmBot(cfg, g, inp, clock)


def test_full_dungeon_loop(cfg, tmp_path, caplog):
    clock, g, inp, bot = env(cfg, tmp_path)
    with caplog.at_level(logging.INFO, logger="dmo"):
        bot.run(max_time=200, until=lambda b: g.reenters >= 2 and b.state == State.SEARCHING_TARGET)
    assert g.reenters >= 2, bot.stats
    assert g.bosses_killed >= 8
    assert bot.stats["dungeon_bosses"] >= 8 and bot.stats["dungeon_runs"] >= 2
    assert bot.stats["dungeon_walk_steps"] >= 2 * 2      # o 1º chefe de cada entrada está longe
    assert bot.stats["hitkill_switches"] == 0 and bot.stats["target_switches_hp"] == 0
    assert any(k == "F2" for _, k, _ in g.skill_uses)    # área liberada contra o chefe
    assert any(k == "F5" for _, k, _ in g.skill_uses)
    assert g.items_used                                  # HP abaixo de 50% → item
    # sem andar à toa entre um chefe e o próximo (que aparece perto)
    msgs = [r.getMessage() for r in caplog.records]
    assert any("chefe 4/4 vencido" in m for m in msgs)
    assert any("botão Re-Enter encontrado" in m for m in msgs)
    assert len(g.clicks) == g.reenters                   # um clique por entrada


def test_fixed_position_method(cfg, tmp_path):
    clock, g, inp, bot = env(cfg, tmp_path, template=False)
    cfg.dungeon.reenter.method = "posicao"
    bot.run(max_time=120, until=lambda b: g.reenters >= 1 and b.state == State.SEARCHING_TARGET)
    assert g.reenters == 1


def test_missing_template_keeps_working_then_idle_pause(cfg, tmp_path, caplog):
    """Sem imagem do botão o macro não decide sozinho que acabou: segue procurando e só pausa por ociosidade."""
    clock, g, inp, bot = env(cfg, tmp_path, template=False)
    cfg.dungeon.idle_pause_s = 40.0
    with caplog.at_level(logging.INFO, logger="dmo"):
        bot.run(max_time=150, until=lambda b: b.control.paused)
    assert bot.control.paused and "sem chefe e sem o botão Re-Enter" in bot.control.pause_reason
    assert any("ainda não cadastrada" in r.getMessage() for r in caplog.records)
    assert g.bosses_killed == 4 and not inp.clicks


def test_click_ignored_pauses_after_retries(cfg, tmp_path):
    dg = dict(DG, click_works=False)
    clock, g, inp, bot = env(cfg, tmp_path, dg=dg)
    bot.run(max_time=150, until=lambda b: b.state == State.PAUSED)
    assert bot.control.paused and "Re-Enter" in bot.control.pause_reason
    assert len(inp.clicks) == cfg.dungeon.reenter.click_retries


def test_max_runs_stops(cfg, tmp_path):
    clock, g, inp, bot = env(cfg, tmp_path)
    cfg.dungeon.max_runs = 1
    bot.run(max_time=150)
    assert bot.state == State.STOPPED and g.reenters == 0 and bot.stats["dungeon_runs"] == 1


def test_boss_far_away_walk_limit_does_not_pause(cfg, tmp_path):
    dg = dict(DG, bosses=[(0.0, 40.0)] + DG["bosses"][1:])
    clock, g, inp, bot = env(cfg, tmp_path, dg=dg)
    cfg.dungeon.max_walk_steps = 4
    cfg.dungeon.idle_pause_s = 30.0
    bot.run(max_time=120, until=lambda b: b.control.paused)
    assert bot.stats["dungeon_walk_steps"] == 4             # parou de andar no limite…
    assert "sem chefe e sem o botão" in bot.control.pause_reason   # …e só pausou por ociosidade


@pytest.mark.parametrize("scale", [0.85, 1.0, 1.2])
def test_button_finder_scales(cfg, tmp_path, scale):
    p = save_template(cfg, tmp_path, scale=1.0 / scale)
    g = SimGame(cfg, SimConfig(seed=1, npc_pos=None, effects=False, dungeon=dict(DG)))
    g.force_button = True
    m = ButtonFinder.from_file(p, 0.8).find(g.grab())
    x, y, w, h = g.button_box
    assert m.found, m.detail
    assert abs(m.center[0] - (x + w / 2)) < 6 and abs(m.center[1] - (y + h / 2)) < 6
    g.force_button = False
    assert not ButtonFinder.from_file(p, 0.8).find(g.grab()).found


def test_mid_dungeon_start_still_reenters(cfg, tmp_path):
    """Iniciado depois do 1º chefe: o macro conta só 3, mas o botão na tela basta para clicar."""
    clock, g, inp, bot = env(cfg, tmp_path, dg=dict(DG, auto_exit_s=10.0))
    g.monsters[0].alive = False          # o 1º chefe já tinha morrido antes de iniciar
    bot.run(max_time=120, until=lambda b: g.reenters >= 1 and b.state == State.SEARCHING_TARGET)
    assert g.reenters == 1 and not g.expelled


def test_fixed_position_without_template_beats_auto_exit(cfg, tmp_path):
    clock, g, inp, bot = env(cfg, tmp_path, dg=dict(DG, auto_exit_s=10.0), template=False)
    cfg.dungeon.reenter.method = "posicao"
    bot.run(max_time=120, until=lambda b: g.reenters >= 1 and b.state == State.SEARCHING_TARGET)
    assert g.reenters == 1 and not g.expelled


@pytest.mark.parametrize("ok,first", [(("cursor",), "cursor"), (("mensagem",), "mensagem")])
def test_click_mode_auto_finds_working_method(cfg, tmp_path, ok, first):
    clock, g, inp, bot = env(cfg, tmp_path, dg=dict(DG, auto_exit_s=10.0, click_modes_ok=ok))
    bot.run(max_time=220, until=lambda b: g.reenters >= 2 and b.state == State.SEARCHING_TARGET)
    assert g.reenters == 2 and not g.expelled
    assert g.click_modes[0] == "cursor"            # com o jogo em foco começa pelo cursor
    # na 2ª entrada já começa pelo método que funcionou
    assert g.click_modes[-1] == first
    assert len(g.click_modes) == (2 if first == "cursor" else 3)


def test_no_focus_uses_message_click(cfg, tmp_path):
    clock, g, inp, bot = env(cfg, tmp_path)
    inp.focused = False
    bot.run(max_time=120, until=lambda b: g.reenters >= 1 and b.state == State.SEARCHING_TARGET)
    assert g.reenters == 1 and set(g.click_modes) == {"mensagem"}


def test_old_30s_wait_is_migrated(tmp_path):
    from dmo_macro.config import load_config, save_config, default_config
    c = default_config()
    c.dungeon.reenter.wait_after_last_s = 30.0
    p = tmp_path / "c.yaml"
    save_config(c, p)
    c2 = load_config(p)
    assert c2.dungeon.reenter.wait_after_last_s == 7.0 and any("7 s" in n for n in c2["_notes"])


def test_result_dialog_appearing_late_still_reenters(cfg, tmp_path):
    """No jogo o 'Dungeon Result' aparece 5–9 s depois do último chefe."""
    clock, g, inp, bot = env(cfg, tmp_path, dg=dict(DG, button_delay_s=8.0, auto_exit_s=10.0))
    bot.run(max_time=120, until=lambda b: g.reenters >= 1 and b.state == State.SEARCHING_TARGET)
    assert g.reenters == 1 and not bot.control.paused


def test_dungeon_skills_wait_for_a_stable_target(cfg, tmp_path):
    clock, g, inp, bot = env(cfg, tmp_path)
    starts = []
    bot.state_listeners.append(lambda o, n, r: starts.append(clock.now()) if n == State.ATTACKING
                               and o == State.SELECTING_TARGET else None)
    bot.run(max_time=60)
    assert g.skill_uses and starts
    for t, k, _ in g.skill_uses:
        last = max(s for s in starts if s <= t)
        assert t - last >= 0.45, (t, last)


def _run_flaky(cfg, tmp_path, flaky_on):
    clock, g, inp, bot = env(cfg, tmp_path, dg=dict(DG, boss_hits=14))
    real = g.grab

    def flaky():
        img = real()
        if flaky_on and int(clock.now() * 10) % 7 == 0:   # ~1 em 7 quadros: algo cobre a barra do alvo
            from dmo_macro.vision.roi import roi_to_px
            x1, y1, x2, y2 = roi_to_px(cfg.target_panel.roi, img.shape)
            img[y1:y2, x1:x1 + (x2 - x1) // 2] = (200, 200, 200)
        return img
    g.grab = flaky
    bot.run(max_time=200, until=lambda b: g.reenters >= 1 and b.state == State.SEARCHING_TARGET)
    return g, bot, len([e for e in g.log_keys if e[1] == "TAB" and e[2]])


def test_flaky_boss_panel_does_not_retab_or_miscount(cfg, tmp_path):
    """Leitura duvidosa do painel em alguns quadros (efeitos por cima): continua no mesmo chefe, sem TAB,
    sem contar chefe vencido à toa — o caso real das 12:49 que levou a '4/4' falso e à pausa."""
    import copy
    g0, b0, tabs0 = _run_flaky(copy.deepcopy(cfg), tmp_path, False)
    g, bot, tabs = _run_flaky(cfg, tmp_path, True)
    assert g.reenters == 1 and bot.stats["dungeon_bosses"] <= 4
    assert tabs <= tabs0 + 2, (tabs0, tabs)
    assert bot.stats["combats"] <= b0.stats["combats"] + 1


def test_button_seen_during_combat_fast(cfg, tmp_path):
    """O botão é vigiado também durante a luta (busca rápida)."""
    clock, g, inp, bot = env(cfg, tmp_path)
    bot.run(max_time=120, until=lambda b: g.reenters >= 1 and b.state == State.SEARCHING_TARGET)
    t_btn = g.clicks[0][0]
    # clicou logo depois que o botão apareceu (no simulador ele aparece 1,5 s após o último chefe)
    assert g.reenters == 1 and t_btn - (g.button_shown_at or t_btn) <= 1.0


def test_red_scenery_behind_target_panel_is_not_a_target(cfg, tmp_path):
    """Holy Beast Dungeon: o cristal vermelho atrás do painel de alvo tem a cor da barra de HP.
    Sem a placa azul do nome em cima, não é alvo — o macro anda até o chefe em vez de 'atacar o nada'."""
    from dmo_macro.vision.roi import roi_to_px
    clock, g, inp, bot = env(cfg, tmp_path)
    real = g.grab

    def scenery():
        img = real()
        if g.target is None:      # sem alvo: pinta "cristal" vermelho onde fica a barra
            x1, y1, x2, y2 = roi_to_px(cfg.target_panel.roi, img.shape)
            img[y1 - 12:y2 + 6, x1:x2] = (40, 60, 225)
        return img
    g.grab = scenery
    bot.run(max_time=120, until=lambda b: g.reenters >= 1 and b.state == State.SEARCHING_TARGET)
    assert g.reenters == 1
    assert bot.stats["dungeon_walk_steps"] >= 2          # andou até o 1º chefe
    assert bot.stats.get("skills_not_fired", 0) == 0     # nada de habilidade no vazio


def _avg_run(cfg, tmp_path, old: bool):
    clock, g, inp, bot = env(cfg, tmp_path, dg=dict(DG, spawn_delay_s=2.5))
    if old:   # parâmetros da sessão real de 13/12
        cfg.dungeon.update(settle_s=2.0, probe_s=0.9, walk_tab_s=0.0)
    starts = []
    bot.state_listeners.append(lambda o, n, r: starts.append(clock.now())
                               if o == State.DUNGEON_LOADING and n == State.SEARCHING_TARGET else None)
    bot.run(max_time=600, until=lambda b: g.reenters >= 5 and b.state == State.SEARCHING_TARGET)
    return (starts[-1] - starts[0]) / (len(starts) - 1), bot


def test_tuned_dungeon_cycle_is_faster(cfg, tmp_path):
    import copy
    old, _ = _avg_run(copy.deepcopy(cfg), tmp_path, True)
    new, bot = _avg_run(cfg, tmp_path, False)
    assert new < old - 1.0, (old, new)            # carregamento, espera entre chefes e caminhada
    assert bot.stats["dungeon_walk_steps"] >= 5    # ainda anda até o 1º chefe…
