"""Mecânicas do chefe (Vikaralamon): bolinha do Digimon, desvio dos círculos e fase dos círculos verdes."""
import logging

import cv2
import numpy as np

from dmo_macro.farm import State
from dmo_macro.mechanics import MechanicsDetector, Zone, escape_vector, keys_for
from dmo_macro.sim.game import SIM_BLUE, SIM_ORANGE, SIM_RED, SimConfig, SimGame

from test_dungeon import env

ONE = {"bosses": [(0.0, 1.0)], "boss_hits": 40, "spawn_delay_s": 2.0, "button_delay_s": 1.5,
       "loading_s": 3.0, "boss_dps": 1.0}


def frame_with(cfg, hazards=(), greens=()):
    mc = {"hazards": [dict(h, t=0.0) for h in hazards], "warn_s": 99}
    g = SimGame(cfg, SimConfig(seed=1, npc_pos=None, effects=False, dungeon=dict(ONE, mechanics=mc)))
    g._mech_tick(0.0, 0.0)
    for dx, dy in greens:
        g.greens.append({"x": dx, "y": dy, "r": 0.45, "stay": 0.0})
    return g, g.grab()


def test_marker_found_at_digimon(cfg):
    g, f = frame_with(cfg)
    m = MechanicsDetector({}).find_marker(f)
    assert m is not None and abs(m[0] - f.shape[1] // 2) <= 3 and abs(m[1] - f.shape[0] // 2) <= 3


def test_each_hazard_detected_only_when_inside(cfg):
    for col, ring, name in [(SIM_ORANGE, True, "Anel de fogo laranja"), (SIM_BLUE, False, "Runas azuis")]:
        _, f = frame_with(cfg, [{"dx": 0.3, "dy": 0.1, "r": 0.8, "color": col, "ring": ring}])
        v = MechanicsDetector({}).view(f)
        assert [z.kind for z in v.dangers] == [name], (name, v.detail)
        _, f = frame_with(cfg, [{"dx": 1.8, "dy": 0.0, "r": 0.6, "color": col, "ring": ring}])
        assert not MechanicsDetector({}).view(f).dangers, name


def test_red_buff_disc_is_not_danger(cfg):
    """O disco vermelho embaixo do Digimon é buff do jogador: não desvia dele (a menos que seja ligado)."""
    _, f = frame_with(cfg, [{"dx": 0.0, "dy": 0.0, "r": 0.8, "color": SIM_RED}])
    assert not MechanicsDetector({}).view(f).dangers
    from dmo_macro.mechanics import DEFAULT_HAZARDS
    on = [dict(h, enabled=True) for h in DEFAULT_HAZARDS]
    assert [z.kind for z in MechanicsDetector({"hazards": on}).view(f).dangers] == ["Disco vermelho"]


def test_small_ring_ignored(cfg):
    """O anel vermelho do Tamer é pequeno: não é perigo."""
    _, f = frame_with(cfg, [{"dx": 0.0, "dy": 0.0, "r": 0.15, "color": SIM_ORANGE, "ring": True}])
    assert not MechanicsDetector({}).view(f).dangers


def test_green_circles_found(cfg):
    _, f = frame_with(cfg, greens=[(1.0, 0.0), (-1.0, 0.5), (0.0, -1.0)])
    v = MechanicsDetector({}).view(f, want_green=True)
    assert len(v.greens) == 3 and not v.dangers


def test_escape_keys():
    z = Zone("x", (100, 100), (80, 60), 0, 0.3)
    assert keys_for(escape_vector((100, 80), [z])) == ["W"]     # acima do centro → sobe
    assert keys_for(escape_vector((130, 100), [z])) == ["D"]
    assert set(keys_for((-1, 1))) == {"S", "A"}


def mech_env(cfg, tmp_path, hazards, greens=None, free_roam=False):
    mc = {"hazards": hazards, "warn_s": 1.5, "green_stay_s": 1.2}
    if greens:
        mc["greens"] = greens
    clock, g, inp, bot = env(cfg, tmp_path, dg=dict(ONE, mechanics=mc))
    d = cfg.dungeon
    d.bosses = 1
    d.mechanics.enabled = True
    d.mechanics.free_roam.enabled = free_roam      # o simulador não tem a câmera livre do jogo
    bot.request_config(cfg)
    return clock, g, inp, bot


HZ = [{"t": 4.0, "dx": 0.2, "dy": 0.0, "r": 0.7, "color": SIM_ORANGE, "ring": True, "dur": 3.0},
      {"t": 9.0, "dx": -0.1, "dy": 0.2, "r": 0.8, "color": SIM_ORANGE, "ring": True, "dur": 2.5},
      {"t": 14.0, "dx": 0.0, "dy": -0.2, "r": 0.8, "color": SIM_BLUE, "dur": 3.0}]


def test_dodges_hazards_in_fight(cfg, tmp_path, caplog):
    clock, g, inp, bot = mech_env(cfg, tmp_path, HZ)
    with caplog.at_level(logging.INFO, logger="dmo"):
        bot.run(max_time=25)
    assert bot.stats["mech_dodges"] >= 3, bot.stats
    assert g.hazard_hits == 0, g.hazard_time
    assert not inp.held_keys
    msgs = [r.getMessage() for r in caplog.records]
    assert any("desviou de Anel de fogo laranja (mouse)" in m for m in msgs)
    assert any("desviou de Runas azuis" in m for m in msgs)


def test_mouse_and_keys_dodge(cfg, tmp_path):
    """Mouse (clique logo depois da borda) e teclado saem dos ataques sem tomar dano, andando pouco."""
    for how in ("mouse", "teclado"):
        clock, g, inp, bot = mech_env(cfg, tmp_path / how, HZ)
        cfg.dungeon.mechanics.move_with = how
        bot.request_config(cfg)
        bot.run(max_time=25)
        n = bot.stats["mech_dodges"]
        assert n >= 3 and g.hazard_hits == 0, (how, n, g.hazard_hits)
        assert g.walked / n < 1.6, (how, g.walked / n)          # o círculo tem raio 0,7–0,8
        if how == "mouse":
            assert len(g.clicks) <= 4 * n          # cada clique é repetido uma vez (cancela ataque na fila)


def test_brief_flash_not_dodged(cfg, tmp_path):
    """Ataque normal do chefe: pisca por um instante — não é desviado (tem que aparecer em 2 olhadas)."""
    clock, g, inp, bot = mech_env(cfg, tmp_path, [{"t": 4.0, "dx": 0.0, "dy": 0.0, "r": 0.8, "color": SIM_ORANGE,
                                                  "ring": True, "dur": 0.1}])
    bot.run(max_time=8)
    assert bot.stats["mech_dodges"] == 0


def test_without_mechanics_takes_damage(cfg, tmp_path):
    clock, g, inp, bot = mech_env(cfg, tmp_path, HZ)
    cfg.dungeon.mechanics.enabled = False
    bot.request_config(cfg)
    bot.run(max_time=25)
    assert g.hazard_hits >= 2


def test_green_phase_enters_all_circles_then_kills(cfg, tmp_path, caplog):
    clock, g, inp, bot = mech_env(cfg, tmp_path, [], greens=[(1.2, 0.3), (-1.2, 0.6), (0.2, -1.1)])
    with caplog.at_level(logging.INFO, logger="dmo"):
        bot.run(max_time=150, until=lambda b: g.reenters >= 1 and b.state == State.SEARCHING_TARGET)
    msgs = [r.getMessage() for r in caplog.records]
    assert g.greens_total == 3, msgs[-30:]
    assert bot.stats["mech_greens"] == 3
    assert any("fase dos círculos verdes encerrada (3/3)" in m for m in msgs)
    assert g.reenters >= 1 and g.bosses_killed >= 1
    assert g.boss_hits_in_green == 0          # não bate com o círculo verde na tela


def test_prep_presses_keys_and_heals(cfg, tmp_path, caplog):
    clock, g, inp, bot = mech_env(cfg, tmp_path, [])
    p = cfg.dungeon.prep
    p.enabled = True
    p.keys = ["F5", "ALT+7"]
    p.heal_below_pct = 80.0
    bot.request_config(cfg)
    g.hp = 50.0
    with caplog.at_level(logging.INFO, logger="dmo"):
        bot.run(max_time=6)
    assert any("preparação" in r.getMessage() and "cura 8" in r.getMessage() for r in caplog.records)
    assert bot.stats["dungeon_preps"] == 1
    assert any(k == "8" for _, k in g.items_used)


def test_safe_point_outside_whole_ring(cfg):
    """Anel de fogo em volta do Digimon: o ponto livre fica fora do disco inteiro, não entre as linhas."""
    import math
    _, f = frame_with(cfg, [{"dx": 0.0, "dy": 0.0, "r": 0.8, "color": SIM_ORANGE, "ring": True},
                            {"dx": 0.0, "dy": 0.0, "r": 0.45, "color": SIM_ORANGE, "ring": True}])
    d = MechanicsDetector({})
    v = d.view(f)
    assert v.dangers
    p = d.safe_point(f, v.marker, v.dangers, {})
    assert p is not None
    ex, ey = (p[0] - v.marker[0]) / (0.8 * 160), (p[1] - v.marker[1]) / (0.8 * 0.8 * 160)
    assert math.hypot(ex, ey) > 1.0, (p, v.marker)


def test_disabled_hazard_not_dodged(cfg):
    """Ataque desligado na aba (ex.: fogo) não gera desvio; os outros continuam."""
    _, f = frame_with(cfg, [{"dx": 0.0, "dy": 0.0, "r": 0.8, "color": SIM_ORANGE, "ring": True}])
    assert MechanicsDetector({}).view(f).dangers
    assert not MechanicsDetector({"disabled_hazards": ["Anel de fogo laranja"]}).view(f).dangers


def test_va_buff_mark_only_ignored_right_after_f6(cfg):
    """Anel laranja pequeno em volta do Digimon: logo depois do F6 é a marca do buff VA (ignora); fora dessa
    janela é o aviso do sopro de fogo do chefe (desvia)."""
    _, f = frame_with(cfg, [{"dx": 0.0, "dy": 0.0, "r": 0.4, "color": SIM_ORANGE, "ring": True}])
    d = MechanicsDetector({})
    d.marks_active = True
    v = d.view(f)
    assert not v.dangers, v.detail
    assert d._marks
    d2 = MechanicsDetector({})
    assert [z.kind for z in d2.view(f).dangers] == ["Alvo laranja"]


def test_hp_blink_spike_does_not_block_item(cfg, tmp_path):
    """Com HP baixo o jogo pisca o quadro do Digimon e a barra é lida ~99% em alguns quadros: o item tem que
    sair mesmo assim (antes o 99% zerava a confirmação e o Chocolate nunca era usado)."""
    from dmo_macro.items import ItemManager
    from dmo_macro.vision.bars import BarReading
    from dmo_macro.input_backend import RecordingInput
    inp = RecordingInput()
    rules = {"enabled": True, "confirm_readings": 2, "global_cooldown_s": 0.0, "verify_after_s": 2.5,
             "min_gain_pct": 2, "max_ineffective": 3,
             "rules": [{"name": "Choc", "enabled": True, "bar": "hp", "below_pct": 80, "key": "0", "cooldown_s": 10}]}
    im = ItemManager(rules, cfg.bars, inp, lambda s: None, 0.0)
    seq = [14, 99, 14, 99, 14]
    t = [0.0]

    class R:
        def read(self, frame):
            return BarReading(float(seq.pop(0)), 0.9, 10.0, True, "")
    im.readers["hp"] = R()
    used = []
    for i in range(5):
        used += im.check(None, 0.3 * i)
    assert used == ["Choc"], used


def test_burst_mode_only_dodges_runes(cfg, tmp_path, caplog):
    """Chefe abaixo de 30%: só desvia das runas; o fogo é ignorado para bater mais rápido."""
    clock, g, inp, bot = mech_env(cfg, tmp_path, [{"t": 6.0, "dx": 0.0, "dy": 0.0, "r": 0.8, "color": SIM_ORANGE,
                                                  "ring": True, "dur": 2.0}])
    cfg.dungeon.mechanics.burst.below_pct = 100.0
    bot.request_config(cfg)
    with caplog.at_level(logging.INFO, logger="dmo"):
        bot.run(max_time=10)
    assert bot.stats["mech_dodges"] == 0
    assert any("modo rápido" in r.getMessage() for r in caplog.records)


def test_dungeon_never_disables_hp_item(cfg, tmp_path):
    """Na dungeon o dano chega junto com a cura: a regra de HP não é desativada por 'sem efeito'."""
    clock, g, inp, bot = mech_env(cfg, tmp_path, [])
    assert bot.items.keep_trying
    st = bot.items.states[0]
    st.ineffective = 10
    bot.items.states[0].pending_since = 0.0
    bot.items.states[0].pending_before = 50.0
    from dmo_macro.vision.bars import BarReading
    bot.items._verify({bot.items.rules[0]["bar"]: BarReading(50.0, 1.0, 50.0, True, "")}, 100.0)
    assert not st.disabled


def test_runes_dodged_on_first_look(cfg, tmp_path):
    """Runas: desvia na 1ª olhada (não esperam confirmação como o fogo)."""
    clock, g, inp, bot = mech_env(cfg, tmp_path, [{"t": 4.0, "dx": 0.0, "dy": 0.0, "r": 0.8, "color": SIM_BLUE,
                                                  "dur": 3.0}])
    bot.run(max_time=7)
    assert bot.stats["mech_dodges"] >= 1
    assert g.clicks and g.clicks[0][0] - 4.0 <= 0.25, g.clicks[:1]


def test_runes_hold_attack_until_execution(cfg, tmp_path):
    """Depois de desviar das runas, não aperta ataque até passar a execução (~3,5 s do 1º sinal): senão o
    Digimon corre de volta para o chefe e passa por dentro de uma runa bem na explosão."""
    clock, g, inp, bot = mech_env(cfg, tmp_path, [{"t": 4.0, "dx": 0.0, "dy": 0.0, "r": 0.8, "color": SIM_BLUE,
                                                  "dur": 1.0}])
    atk = str(cfg["keys"]["attack"])
    bot.run(max_time=10)
    assert bot.stats["mech_dodges"] >= 1
    first = g.clicks[0][0]
    presses = [t for t, k in g.key_times if k == atk and first < t < first + 3.3]
    assert not presses, presses
    assert any(k == atk and t > first + 3.3 for t, k in g.key_times)     # e volta a bater depois


def test_blackbox_saves_frames_around_dodge(cfg, tmp_path):
    """Caixa-preta: em volta de cada desvio salva os quadros, o que o macro viu e as teclas/cliques."""
    import json, time
    clock, g, inp, bot = mech_env(cfg, tmp_path, [{"t": 6.0, "dx": 0.0, "dy": 0.0, "r": 0.8, "color": SIM_BLUE,
                                                  "dur": 2.0}])
    out = tmp_path / "cx"
    bot.blackbox.out_dir_fn = lambda: out
    bot.run(max_time=12)
    for _ in range(50):                      # gravação roda numa thread
        if out.exists() and any(out.rglob("resumo.txt")):
            break
        time.sleep(0.1)
    dirs = sorted(d for d in out.iterdir() if d.is_dir())
    assert dirs and "desvio" in dirs[0].name
    d = dirs[0]
    frames = sorted(d.glob("*.jpg"))
    assert len(frames) >= 30                 # ~6 quadros/s × (≥5 s antes + 3 s depois)
    rows = [json.loads(l) for l in (d / "quadros.jsonl").read_text(encoding="utf-8").splitlines()]
    assert any(r.get("perigos") for r in rows) and all("estado" in r for r in rows)
    ev = [json.loads(l) for l in (d / "eventos.jsonl").read_text(encoding="utf-8").splitlines()]
    assert any(e["tipo"] == "clique" for e in ev) and any(e["tipo"] == "desvio" for e in ev)
    assert any(e["tipo"] == "tecla" for e in ev)


def test_replay_tool_runs(cfg, tmp_path):
    import json, time, importlib.util, sys
    clock, g, inp, bot = mech_env(cfg, tmp_path, [{"t": 6.0, "dx": 0.0, "dy": 0.0, "r": 0.8, "color": SIM_BLUE,
                                                  "dur": 2.0}])
    out = tmp_path / "cx"
    bot.blackbox.out_dir_fn = lambda: out
    bot.run(max_time=12)
    for _ in range(50):
        if out.exists() and any(out.rglob("resumo.txt")):
            break
        time.sleep(0.1)
    d = sorted(x for x in out.iterdir() if x.is_dir())[0]
    spec = importlib.util.spec_from_file_location("rb", str(__import__("pathlib").Path(__file__).parents[1] / "tools" / "replay_blackbox.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.main([str(d)]) == 0
    assert (d / "replay" / "linha_do_tempo.txt").exists()


def test_fire_hold_until_eruption(cfg, tmp_path):
    """Fogo: depois de sair, fica ~3 s sem bater (o cilindro de fogo explode depois)."""
    clock, g, inp, bot = mech_env(cfg, tmp_path, [{"t": 4.0, "dx": 0.0, "dy": 0.0, "r": 0.8, "color": SIM_ORANGE,
                                                  "ring": True, "dur": 1.0}])
    atk = str(cfg["keys"]["attack"])
    bot.run(max_time=10)
    first = g.clicks[0][0]
    assert not [t for t, k in g.key_times if k == atk and first < t < first + 2.6]


def test_no_walk_after_boss_engaged(cfg, tmp_path):
    """Chefe de mecânicas: se a seleção cair no meio da luta, não anda para frente (andaria para o ataque)."""
    clock, g, inp, bot = mech_env(cfg, tmp_path, [])
    bot.dg_engaged = True
    from dmo_macro.farm import State
    bot.state = State.SEARCHING_TARGET
    bot.dg_tabbed = True
    bot.dg_walk_steps = 0
    for _ in range(10):
        bot._st_dungeon_search() if bot.state == State.SEARCHING_TARGET else bot.step()
    fwd = str(cfg["keys"]["forward"])
    assert not any(k == fwd for k, down in inp.events if down)


def test_camera_zoom_out_on_prep_and_green_phase(cfg, tmp_path):
    """Afasta a câmera (rodinha do mouse) no início da dungeon e ao começar a fase verde."""
    clock, g, inp, bot = mech_env(cfg, tmp_path, [])
    bot._camera_zoom_out(np.zeros((1057, 1920, 3), np.uint8), "teste")
    w = getattr(bot.inp, "wheels", None) or getattr(inp, "wheels", [])
    assert w and w[-1][2] == -15


def test_free_roam_camera_setup_and_exit_on_reenter(cfg, tmp_path, caplog):
    """Câmera livre: liga ao começar a luta com o chefe ([), sobe (]) e inclina arrastando o botão direito;
    no Re-Enter desliga antes de andar (a câmera ficaria presa na entrada) e liga de novo no próximo chefe."""
    clock, g, inp, bot = mech_env(cfg, tmp_path, [], free_roam=True)
    with caplog.at_level(logging.INFO, logger="dmo"):
        bot.run(max_time=200, until=lambda b: getattr(b, "free_roam_toggles", 0) >= 3)
    msgs = [r.getMessage() for r in caplog.records]
    downs = [k for k, d in inp.events if d]
    assert "[" in downs and "]" in downs
    assert any("câmera livre ligada" in m for m in msgs)
    assert any("câmera livre desligada (nova entrada" in m for m in msgs)
    drags = getattr(inp, "drags", None) or getattr(getattr(bot.inp, "_inner", None), "drags", [])
    assert drags and drags[0][3] > 0                   # arrasta para baixo
    assert any("câmera livre desligada (macro parado)" in m for m in msgs)   # parou com ela ligada: desliga
    assert not bot.free_roam and not bot.mech.free_roam
    assert not inp.held_keys


def test_free_roam_marker_from_name_label():
    """Na câmera de cima a bolinha some embaixo do Digimon: o nome verde-água dele marca a posição."""
    f = np.full((1080, 1920, 3), (40, 90, 60), np.uint8)
    cv2.putText(f, "Frisquila", (1100, 500), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (190, 230, 90), 2)
    d = MechanicsDetector({})
    d.free_roam = True
    v = d.view(f)
    assert v.marker is not None and abs(v.marker[0] - 1134) < 30 and 500 < v.marker[1] < 600, v.detail
    assert "nome do Digimon" in v.detail
    assert "nome" not in MechanicsDetector({}).view(f).detail      # câmera normal: não usa o nome


def test_free_roam_banner_detection():
    f = np.full((1080, 1920, 3), (40, 90, 60), np.uint8)
    d = MechanicsDetector({})
    assert not d.free_roam_banner(f)
    cv2.rectangle(f, (666, 418), (1253, 502), (30, 30, 30), -1)
    cv2.putText(f, "Free Roam Camera", (820, 455), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (60, 200, 240), 3)
    assert d.free_roam_banner(f)


def _boss_frame(ring=None):
    f = np.full((1057, 1920, 3), (40, 110, 70), np.uint8)              # grama
    cv2.circle(f, (960, 500), 70, (20, 200, 220), -1)                    # juba amarela (BGR)
    if ring == "fogo":
        cv2.ellipse(f, (960, 500), (190, 152), 0, 0, 360, (20, 110, 230), 14)
    elif ring == "fumaca":
        cv2.ellipse(f, (960, 500), (150, 120), 0, 0, 360, (15, 15, 15), 60)
    return f


def test_boss_centered_hazards_in_free_roam():
    """Vista do alto: fogo/fumaça em volta do chefe com o Digimon colado nele → ponto de fuga fora do anel."""
    d = MechanicsDetector({})
    d.free_roam = True
    mk = (960, 590)
    assert not d.boss_hazards(_boss_frame(), mk)
    zs = d.boss_hazards(_boss_frame("fogo"), mk)
    assert [z.kind for z in zs] == ["Anel de fogo laranja"]
    tx, ty = zs[0].target
    assert ty > 500 + 0.8 * 3.0 * 70           # foi para fora do anel, do lado do Digimon (para baixo)
    assert [z.kind for z in d.boss_hazards(_boss_frame("fumaca"), mk)] == ["Fumaça preta"]
    assert not d.boss_hazards(_boss_frame("fogo"), (960, 1000))     # Digimon já fora: nada a fazer


def test_scale_from_boss_size():
    d = MechanicsDetector({})
    for _ in range(3):
        d.estimate_scale(_boss_frame())
    assert 0.3 < d.scale < 0.45                 # juba de raio 70 px ≈ 0.37 da câmera normal
