"""Teste de fumaça da interface com tkinter falso (lógica, não aparência)."""
import importlib
import time

import cv2
import pytest

import fake_tk
from dmo_macro.config import load_config


class Ev:
    def __init__(self, x, y):
        self.x, self.y = x, y


@pytest.fixture
def gui(tmp_path, monkeypatch):
    calls = fake_tk.install()
    calls.answers = {}
    calls.log = []
    app_mod = importlib.import_module("dmo_macro.gui.app")
    pickers = []
    real_picker = app_mod.RegionPicker

    def capture_picker(*a, **kw):
        p = real_picker(*a, **kw)
        pickers.append(p)
        return p
    monkeypatch.setattr(app_mod, "RegionPicker", capture_picker)
    cfg_path = tmp_path / "config.yaml"
    root = fake_tk.Tk()
    app = app_mod.App(root, cfg_path, simulate=True)
    yield app, root, calls, pickers, cfg_path
    if app.runner.running:
        app.runner.stop()
        app.runner.join(3)


def bvar(binder, key):
    for v, _gs, k, _kind, _d in binder.items:
        if k == key:
            return v
    raise KeyError(key)


def test_builds_all_tabs_and_saves(gui):
    app, root, calls, pickers, path = gui
    assert app.nb.opts["tabs"] == ["Janela e teclas", "HP / DS e itens", "Farm", "Dungeon", "CAPTCHA",
                                   "Temporização e segurança"]
    assert app.groups["Janela e teclas"].opts["tabs"] == ["Janela e entrada", "Teclas"]
    assert app.groups["Farm"].opts["tabs"] == ["Combate", "Habilidades", "Alvo", "Perfis de monstro", "Monstros",
                                              "Patrulha"]
    assert app.save() and path.exists()
    assert load_config(path).bars.digimon_hp.roi == app.cfg.bars.digimon_hp.roi


def test_numeric_and_choice_fields_write_config(gui):
    app, root, calls, pickers, path = gui
    bvar(app.binder, "min_hp_pct").set("33")
    assert app.cfg.hp.min_hp_pct == 33.0 and app.dirty
    bvar(app.binder, "min_hp_pct").set("3x")  # digitação incompleta é ignorada
    assert app.cfg.hp.min_hp_pct == 33.0
    bvar(app.binder, "confirm_frames").set("4.0")  # Spinbox do Tk pode mostrar inteiros como "4.0"
    assert app.cfg.hp.confirm_frames == 4
    bvar(app.binder, "drop_window_s").set("2,5")  # vírgula decimal
    assert app.cfg.hp.drop_window_s == 2.5
    bvar(app.binder, "attack").set("F1")
    assert app.cfg["keys"]["attack"] == "F1"
    app.dir_vars["left"].set("direita")
    assert app.cfg.navigation.direction_vectors["left"] == [1, 0]
    assert app.save()
    cfg = load_config(path)
    assert cfg.hp.min_hp_pct == 33.0 and cfg["keys"]["attack"] == "F1"


def test_bar_editors_test_and_preview(gui):
    app, *_ = gui
    for ed in (app.hp_editor, app.ds_editor, app.target_editor):
        ed.test()
        assert ed.cap_pane._img is not None and ed.mask_pane._img is not None
    assert "%" in app.hp_editor.result.opts["text"] and app.hp_editor.result.opts["style"] == "Ok.TLabel"
    app.mon_editor.test()
    assert "monstro" in app.mon_editor.result.opts["text"]


def test_region_picker_drag_and_eyedropper(gui):
    app, root, calls, pickers, path = gui
    app.hp_editor.pick_region()
    p = pickers[-1]
    p._press(Ev(10, 10))
    p._drag(Ev(60, 30))
    p._release(Ev(120, 40))
    roi = app.cfg.bars.digimon_hp.roi
    assert roi[0] < roi[2] and roi[1] < roi[3] and app.dirty
    # clique sem arrastar não altera
    app.ds_editor.pick_region()
    before = list(app.cfg.bars.digimon_ds.roi)
    pickers[-1]._press(Ev(50, 50))
    pickers[-1]._release(Ev(50, 50))
    assert app.cfg.bars.digimon_ds.roi == before
    # conta-gotas
    n = len(app.cfg.bars.digimon_ds.colors)
    app.ds_editor.pick_color()
    pickers[-1]._hover(Ev(30, 30))
    pickers[-1]._press(Ev(30, 30))
    assert len(app.cfg.bars.digimon_ds.colors) == n + 1
    app.ds_editor.colors.lb.select(n)
    app.ds_editor.remove_color()
    assert len(app.cfg.bars.digimon_ds.colors) == n


def test_item_rules_crud(gui):
    app, *_ = gui
    tv = app.rules_tv
    assert len(tv.get_children()) == 2
    app.add_rule()
    assert len(tv.get_children()) == 3 and tv.selection() == ("2",)
    rb = app.rule_binder
    bvar(rb, "name").set("Poção grande")
    bvar(rb, "key").set("ALT+4")
    bvar(rb, "below_pct").set("35")
    bvar(rb, "enabled").set(True)
    bvar(rb, "bar").set("hp")
    r = app.cfg["items"]["rules"][2]
    assert r["name"] == "Poção grande" and r["key"] == "ALT+4" and r["below_pct"] == 35.0 and r["enabled"]
    assert tv.rows["2"][4] == "ALT+4" and tv.rows["2"][0] == "✔"
    tv.selection_set("0")
    assert bvar(rb, "name").get() == app.cfg["items"]["rules"][0]["name"]
    app.del_rule()
    assert len(app.cfg["items"]["rules"]) == 2
    assert app.save()


def test_profiles_crud_and_test(gui):
    app, root, calls, pickers, path = gui
    app.add_profile()
    pb = app.prof_binder
    bvar(pb, "name").set("DemiMeramon")
    assert app.prof_tv.rows["0"][1] == "DemiMeramon"
    app.prof_editor.pick_color()
    pickers[-1]._press(Ev(5, 5))
    assert app.cfg.target_profiles.profiles[0]["colors"]
    app.prof_editor.test()
    assert app.prof_editor.result.opts["text"]
    app.dup_profile()
    assert len(app.cfg.target_profiles.profiles) == 2
    app.del_profile()
    assert len(app.cfg.target_profiles.profiles) == 1
    assert app.save()


def test_exclusions_and_saved_image(gui, tmp_path):
    app, root, calls, pickers, path = gui
    app.clear_exclusions()
    app.add_exclusion()
    pickers[-1]._press(Ev(0, 0))
    pickers[-1]._release(Ev(100, 80))
    assert len(app.cfg.monster_detection.exclude_rois) == 1
    img = app.link.capture(app.cfg)
    p = tmp_path / "shot.png"
    cv2.imwrite(str(p), img)
    calls.answers["askopenfilename"] = str(p)
    assert app.choose_image() is not None
    assert "imagem salva" in app.src_lbl.opts["text"]
    app.live_source()
    assert app.link.image_override is None


def test_invalid_config_is_rejected_on_save(gui):
    app, root, calls, pickers, path = gui
    bvar(app.binder, "stop").set("1")  # igual à tecla de ataque
    assert not app.save()
    assert any(c[0] == "showerror" for c in calls.log)


def test_measure_movement_in_simulator(gui):
    app, *_ = gui
    app.measure_movement()
    assert "Sugestão" in app.move_result.opts["text"]
    assert 120 <= app.cfg.navigation.px_per_unit <= 200  # simulador usa 160


def test_start_pause_stop_with_simulator(gui):
    app, root, calls, pickers, path = gui
    bvar(app.binder, "start_countdown_s").set("0")
    app.start()
    assert app.runner.running
    t0 = time.time()
    while time.time() - t0 < 3:
        root.run_after()
        time.sleep(0.05)
    assert app.runner.bot.stats["tabs"] >= 1
    app.pause()
    time.sleep(0.4)
    root.run_after()
    assert app.runner.bot.control.paused
    assert app.banner.opts["text"].startswith("Pausado")
    assert app.runner.inp.held_keys == set()
    app.pause()
    time.sleep(0.3)
    app.stop()
    app.runner.join(5)
    root.run_after()
    assert not app.runner.running
    assert app.banner.opts["text"] == "Parado"
    assert app.runner.inp.held_keys == set()
    assert len(app.log_txt.lines) > 5


def test_close_asks_to_save(gui):
    app, root, calls, pickers, path = gui
    bvar(app.binder, "nest_radius").set("4")
    calls.answers["askyesno"] = True
    app.on_close()
    assert load_config(path).navigation.nest_radius == 4.0


def test_layout_controls_always_visible_and_icons(gui):
    app, root, calls, pickers, path = gui
    order = root.pack_order
    assert order.index(app.bottom) < order.index(app.nb), "rodapé deve ser montado antes das abas"
    assert app.bottom.pack_opts.get("side") == "bottom"
    for b, icon in ((app.start_btn, "play"), (app.pause_btn, "pause"), (app.stop_btn, "stop")):
        assert b.opts["image"] is app.icons[icon] and b.opts["compound"] == "left"
    assert "disabled" in app.stop_btn.state() and "disabled" in app.pause_btn.state()
    assert "disabled" not in app.start_btn.state()
    app._set_pause_look(True)
    assert app.pause_btn.opts["image"] is app.icons["play"] and "Retomar" in app.pause_btn.opts["text"]


def test_tabs_scroll(gui):
    from dmo_macro.gui.widgets import ScrollFrame
    app, *_ = gui
    sf = ScrollFrame(app.root)
    sf._on_canvas(type("E", (), {"width": 700})())
    assert sf.canvas.items[sf._win][2]["width"] == 700
    sf.inner.winfo_height = lambda: 2000  # conteúdo maior que a área visível
    sf._on_wheel(type("E", (), {"delta": -120})())
    assert sf.canvas.opts["scrolled"] == 1


def test_background_diagnosis_from_gui(gui):
    app, root, calls, pickers, path = gui
    calls.answers["askokcancel"] = True
    calls.answers["askyesno"] = True
    app.diagnose(delay_s=0)
    t0 = time.time()
    while app.diag_btn.instate(["disabled"]) and time.time() - t0 < 20:
        root.run_after()
        time.sleep(0.05)
    assert app.cfg.input.backend == "postmessage_ativacao"
    assert load_config(path).input.backend == "postmessage_ativacao"
    root.run_after(3)
    assert any("ACEITA" in line for line in app.log_txt.lines)


def test_waiting_focus_banner(gui):
    app, root, calls, pickers, path = gui
    bvar(app.binder, "start_countdown_s").set("0")
    app.unfocused_var.set(True)
    app.start()
    time.sleep(0.5)
    app.runner.sim_game.set_focus(False)
    t0 = time.time()
    while time.time() - t0 < 4 and not app.runner.waiting_focus:
        time.sleep(0.05)
    root.run_after()
    assert app.banner.opts["text"] == "Aguardando o jogo em primeiro plano"
    app.stop()
    app.runner.join(5)


def test_combat_tab_sets_hitkill(gui):
    app, root, calls, pickers, path = gui
    labels = {}
    # o combobox de modo é ligado por choice(): troca pelo rótulo
    for v, gs, key, kind, d in app.binder.items:
        labels[key] = v
    labels["hit_drop_pct"].set("30")
    assert app.cfg.combat.hitkill.hit_drop_pct == 30.0
    app.combat_mode_var.set("Hitkill — troca de alvo assim que o golpe fatal acerta")
    assert app.cfg.combat.mode == "hitkill" and app.dirty
    assert app.save() and load_config(path).combat.mode == "hitkill"


def _drag(picker, box):
    x, y, w, h = box
    picker._press(Ev(x, y))
    picker._drag(Ev(x + w // 2, y + h // 2))
    picker._release(Ev(x + w - 1, y + h - 1))


def _calibrate_captcha_in_gui(app, pickers, tmp_path):
    app.cfg.captcha.templates_dir = str(tmp_path / "tpl")
    app.captcha_tab.clear()
    game = app.link._sim_game(app.cfg)
    game.captcha_text = "a7%K$2@"
    tab = app.captcha_tab
    tab.capture()
    boxes = game.captcha_boxes
    tab.mark_signal("texto_pergunta", anchor=True)
    _drag(pickers[-1], boxes["title"])
    tab.mark_signal("botao_confirm")
    _drag(pickers[-1], boxes["confirm"])
    tab.mark_chars()
    _drag(pickers[-1], boxes["chars"])
    return game


def test_captcha_calibration_and_test_in_gui(gui, tmp_path):
    app, root, calls, pickers, path = gui
    assert "calibrado:" in app.captcha_tab.status_lbl.opts["text"]  # já vem com os modelos do CAPTCHA real
    app.captcha_tab.clear()
    assert "NÃO CALIBRADO" in app.captcha_tab.status_lbl.opts["text"]
    game = _calibrate_captcha_in_gui(app, pickers, tmp_path)
    assert [s["name"] for s in app.cfg.captcha.signals] == ["texto_pergunta", "botao_confirm"]
    assert app.cfg.captcha.char_area is not None
    assert "calibrado" in app.captcha_tab.status_lbl.opts["text"]
    app.captcha_tab.frame = None
    app.captcha_tab.test()
    assert app.captcha_tab.test_lbl.opts["text"].startswith("CAPTCHA DETECTADO")
    assert app.captcha_tab.chars_pane._img is not None and app.captcha_tab.pre_pane._img is not None
    game.captcha_text = None
    app.captcha_tab.test()
    assert app.captcha_tab.test_lbl.opts["text"].startswith("não detectado")
    assert app.save()
    cfg = load_config(path)
    assert len(cfg.captcha.signals) == 2


def test_captcha_alert_and_authorized_resume(gui, tmp_path, monkeypatch):
    app, root, calls, pickers, path = gui
    from dmo_macro import win32
    taskbar = []
    monkeypatch.setattr(win32, "taskbar_attention", lambda h, on: taskbar.append((h, on)) or "ok")
    game = _calibrate_captcha_in_gui(app, pickers, tmp_path)
    game.captcha_text = None
    bvar(app.binder, "start_countdown_s").set("0")
    app.start()
    time.sleep(0.6)
    sim = app.runner.sim_game
    sim.captcha_text = "Zx9$"
    t0 = time.time()
    from dmo_macro.farm import State
    while time.time() - t0 < 8 and (app.runner.bot.captcha is None
                                    or app.runner.bot.state != State.CAPTCHA_DETECTED):
        time.sleep(0.05)
    root.run_after()
    alert = app.captcha_alert
    assert alert is not None and app.banner.opts["text"].startswith("CAPTCHA")
    assert "disabled" in alert.resume_btn.state()  # desafio ainda aberto: retomada bloqueada
    assert taskbar == [(0x1a2b, True)]  # barra de tarefas: piscando + amarelo
    n_keys = len(sim.log_keys)
    time.sleep(1.0)
    assert len(sim.log_keys) == n_keys  # nada enviado ao jogo com o desafio aberto
    sim.captcha_text = None
    t0 = time.time()
    while time.time() - t0 < 8 and not app.runner.bot.captcha.ready:
        time.sleep(0.05)
    root.run_after()
    assert "disabled" not in alert.resume_btn.state()
    alert.authorize()
    t0 = time.time()
    while time.time() - t0 < 8 and app.runner.bot.captcha is not None:
        time.sleep(0.05)
    root.run_after()
    assert app.captcha_alert is None
    assert taskbar[-1] == (0x1a2b, False)  # alerta da barra de tarefas desligado
    t0 = time.time()
    while time.time() - t0 < 5 and len(sim.log_keys) == n_keys:
        time.sleep(0.05)
    assert len(sim.log_keys) > n_keys  # voltou a farmar
    app.stop()
    app.runner.join(5)


def test_captcha_tab_warns_single_signal(gui):
    app, *_ = gui
    bvar(app.binder, "min_signals").set("1")
    assert "ATENÇÃO" in app.captcha_tab.status_lbl.opts["text"]
    bvar(app.binder, "min_signals").set("2")
    assert "ATENÇÃO" not in app.captcha_tab.status_lbl.opts["text"]


def test_saved_small_captcha_image_is_detected_in_gui(gui):
    """Reproduz o caso do usuário: testar com o captcha.png recortado (433x528)."""
    import os
    app, root, calls, pickers, path = gui
    if not os.path.exists("captcha.png"):
        import pytest
        pytest.skip("captcha.png ausente")
    calls.answers["askopenfilename"] = "captcha.png"
    bvar(app.binder, "match_threshold").set("0.79")
    bvar(app.binder, "min_signals").set("1")
    app.captcha_tab.use_image()
    app.captcha_tab.test()
    assert app.captcha_tab.test_lbl.opts["text"].startswith("CAPTCHA DETECTADO"), app.captcha_tab.test_lbl.opts["text"]


def test_skills_tab_crud(gui):
    app, root, calls, pickers, path = gui
    assert "Habilidades" in app.groups["Farm"].opts["tabs"]
    tv = app.skills_tv
    assert len(tv.get_children()) == 4
    tv.selection_set("2")
    sb = app.skill_binder
    bvar(sb, "name").set("Flower Vine")
    bvar(sb, "enabled").set(True)
    bvar(sb, "area").set(True)
    bvar(sb, "min_monsters").set("3.0")
    bvar(sb, "cooldown_s").set("8")
    s = app.cfg.combat.skills.list[2]
    assert s["name"] == "Flower Vine" and s["area"] and s["min_monsters"] == 3 and s["cooldown_s"] == 8.0
    assert tv.rows["2"][1] == "Flower Vine" and "≥3" in tv.rows["2"][4]
    app.move_skill(-1)
    app.move_skill(-1)
    assert app.cfg.combat.skills.list[0]["name"] == "Flower Vine" and tv.selection() == ("0",)
    app.add_skill()
    assert len(app.cfg.combat.skills.list) == 5
    app.del_skill()
    assert len(app.cfg.combat.skills.list) == 4
    assert app.save()
    assert load_config(path).combat.skills.list[0]["name"] == "Flower Vine"


def test_patrol_toggle(gui):
    app, root, calls, pickers, path = gui
    assert app.cfg.navigation.enabled is True
    app.patrol_var.set(False)
    bvar(app.binder, "patrol_after_idle_s").set("15")
    assert app.cfg.navigation.enabled is False and app.cfg.navigation.patrol_after_idle_s == 15.0
    assert app.save() and load_config(path).navigation.enabled is False


def test_save_while_running_applies_to_running_macro(gui):
    app, root, calls, pickers, path = gui
    bvar(app.binder, "start_countdown_s").set("0")
    app.start()
    time.sleep(0.4)
    app.cfg["items"]["rules"][1].update(key="0", below_pct=50.0, enabled=True)
    assert app.save()
    assert "aplicado ao macro em execução" in app.dirty_lbl.opts["text"]
    t0 = time.time()
    while time.time() - t0 < 5 and app.runner.bot.stats.get("config_reloads", 0) == 0:
        time.sleep(0.05)
    assert app.runner.bot.items.rules[1]["key"] == "0" and app.runner.bot.items.rules[1]["below_pct"] == 50.0
    app.stop()
    app.runner.join(5)


def test_skill_zero_cooldown_warning(gui):
    app, *_ = gui
    app.skills_tv.selection_set("3")
    bvar(app.skill_binder, "enabled").set(True)
    bvar(app.skill_binder, "cooldown_s").set("0")
    assert "⚠" in app.skills_status.opts["text"]
    bvar(app.skill_binder, "cooldown_s").set("8")
    assert "⚠" not in app.skills_status.opts["text"]


def test_dungeon_tab_capture_find_and_save(gui, tmp_path):
    from dmo_macro.sim.game import SimConfig, SimGame
    app, root, calls, pickers, path = gui
    app.cfg.dungeon.reenter.template = str(tmp_path / "dg" / "reenter.png")
    tab = app.dungeon_tab
    tab.refresh()
    assert "não cadastrada" in tab.status.opts["text"]
    g = SimGame(app.cfg, SimConfig(seed=1, npc_pos=None, effects=False,
                                   dungeon={"bosses": [(0, 6)], "boss_hits": 3}))
    g.force_button = True
    app.link.image_override = g.grab()
    tab.capture_template()
    _drag(pickers[-1], g.button_box)
    assert (tmp_path / "dg" / "reenter.png").is_file()
    assert "Imagem do botão" in tab.status.opts["text"]
    x, y, w, h = g.button_box
    assert abs(app.cfg.dungeon.reenter.pos[0] - (x + w / 2) / g.s.width) < 0.01
    tab.test_find()
    assert "encontrado em" in tab.status.opts["text"]
    g.force_button = False
    app.link.image_override = g.grab()
    tab.test_find()
    assert "não encontrado" in tab.status.opts["text"]
    tab.enabled_var.set(True)
    tab.pos_vars[1].set("0,5")
    assert app.cfg.dungeon.enabled and app.cfg.dungeon.reenter.pos[1] == 0.5
    assert app.save()
    c2 = load_config(path)
    assert c2.dungeon.enabled and c2.dungeon.reenter.pos[1] == 0.5


def test_buffs_tab_edit_capture_and_save(gui, tmp_path):
    from dmo_macro.sim.game import SimConfig, SimGame
    app, root, calls, pickers, path = gui
    tab = app.buffs_tab
    app.cfg.buffs.confirm_template = str(tmp_path / "b" / "aviso.png")
    tab.refresh_preview()
    assert "não cadastrada" in tab.status.opts["text"]
    g = SimGame(app.cfg, SimConfig(seed=1, npc_pos=None, effects=False, buffs={"ALT+8": 60.0}))
    for k, d in (("ALT", True), ("8", True), ("8", False), ("8", True), ("8", False), ("ALT", False)):
        g.on_key(k, d)
    app.link.image_override = g.grab()
    tab.capture()
    _drag(pickers[-1], g.buff_dialog_box)
    assert (tmp_path / "b" / "aviso.png").is_file()
    tab.test_find()
    assert "Aviso encontrado" in tab.status.opts["text"]
    tab.tv.selection_set("1")
    bvar(tab.binder, "enabled").set(True)
    bvar(tab.binder, "interval_min").set("75")
    assert tab.tv.item("1")["values"][0] == "✔"
    tab.add()
    assert len(app.cfg.buffs.list) == 4
    tab.delete()
    assert len(app.cfg.buffs.list) == 3
    app.cfg.buffs.enabled = True
    assert app.save()
    c2 = load_config(path)
    assert c2.buffs.enabled and c2.buffs.list[1].enabled and c2.buffs.list[1].interval_min == 75.0
