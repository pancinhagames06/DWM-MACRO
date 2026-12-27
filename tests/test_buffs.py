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
    assert [w for _, _, w in g.buff_log] == ["aplicado", "renovado"]   # aplicou e conferiu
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


def _alt_only_by(inp, modes):
    inp.combo_mode_ok = set(modes)


def test_alt_combo_falls_back_to_a_method_the_game_accepts(cfg, tmp_path):
    """O caso real de 13/12: Alt+8 por mensagem não chega ao DMO. O macro percebe (nem o aviso aparece
    na 2ª tentativa), troca o jeito de enviar e guarda o que funcionou."""
    clock, g, inp, bot = env(cfg, tmp_path, n=1)
    _alt_only_by(inp, ["sistema"])
    bot.run(max_time=30)
    assert [w for _, k, w in g.buff_log] == ["aplicado", "renovado"]   # 1º toque aplica, 2º confere
    modes = [m for c, m in inp.combo_log]
    assert modes[:4] == ["estado", "estado", "mensagem", "mensagem"] and modes[4] == "sistema"
    assert bot.buffs.good_mode == "sistema"
    assert json.loads((tmp_path / "estado_buffs.json").read_text())["modo_atalho"] == "sistema"
    assert g.chat_typed == 0


def test_alt_never_reaches_game_warns_and_backs_off(cfg, tmp_path, caplog):
    import logging
    clock, g, inp, bot = env(cfg, tmp_path, n=1)
    _alt_only_by(inp, ["sistema"])
    inp.focused = False                    # jogo sem foco: teclado do sistema indisponível
    with caplog.at_level(logging.WARNING, logger="dmo"):
        bot.run(max_time=400)
    assert g.buff_log == [] and g.chat_typed == 0
    warns = [r for r in caplog.records if "NÃO ativou" in r.getMessage()]
    # não fica gastando tecla sem parar: no máximo uma tentativa por intervalo do buff (90 s aqui)
    assert 2 <= len(warns) <= 5
    assert "primeiro plano" in warns[0].getMessage()


def test_old_unverified_state_is_ignored(cfg, tmp_path):
    p = tmp_path / "estado_buffs.json"
    import time
    p.write_text(json.dumps({"ultimo_uso": {"ALT+8": time.time()}}))
    cfg.buffs.state_file = str(p)
    cfg.buffs.enabled = True
    cfg.buffs.list[0].enabled = True
    clock = SimClock()
    bm = BuffManager(cfg.buffs, RecordingInput(), clock.sleep, clock.now, lambda: None)
    assert [b["key"] for b in bm.due()] == ["ALT+8"]


def test_simple_buff_just_presses_without_blocking(cfg, tmp_path):
    """Habilidade do Tamer como buff 'simples': um toque, sem Enter, sem as 6 tentativas de conferência
    que travavam o farm ~9 s a cada 2,5 min (registro de 13/12)."""
    clock, g, inp, bot = env(cfg, tmp_path, n=0)
    cfg.buffs.list.append(dict(enabled=True, name="SKILL TAMER 2", key="3", interval_min=1.5, tipo="simples"))
    bot.buffs = BuffManager(cfg.buffs, inp, bot.wait, clock.now, bot._grab_plain)
    t0 = clock.now()
    assert bot.buffs.renew(cfg.buffs.list[-1]) == "aplicado"
    assert clock.now() - t0 < 0.5
    downs = [k for k, d in inp.events if d]
    assert downs.count("3") == 1 and "ENTER" not in downs
    assert g.chat_typed == 0


def test_old_config_migrates_tamer_skill_buffs_and_dungeon_timings(tmp_path):
    import yaml
    from dmo_macro.config import default_config, load_config, to_plain
    c = to_plain(default_config())
    c["buffs"]["list"] = [{"name": "BUFF DMG", "enabled": True, "key": "5", "interval_min": 90.0},
                          {"name": "SKILL TAMER 2", "enabled": True, "key": "3", "interval_min": 2.5}]
    c["dungeon"]["settle_s"] = 2.0
    c["dungeon"]["probe_s"] = 0.9
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(c, allow_unicode=True), encoding="utf-8")
    c2 = load_config(p)
    assert [b["tipo"] for b in c2.buffs.list] == ["aviso", "simples"]
    assert c2.dungeon.settle_s == 0.8 and c2.dungeon.probe_s == 0.4
    assert any("SKILL TAMER 2" in n for n in c2["_notes"])


def test_lost_focus_never_crashes_the_farm(cfg, tmp_path):
    """Erro real de 14/12 07:50: buff simples com Alt, o jeito que funciona é o teclado do sistema e o jogo
    perdeu o foco → InputError derrubava o macro. Agora adia 30 s e o farm segue."""
    clock, g, inp, bot = env(cfg, tmp_path, n=0)
    cfg.buffs.list.append(dict(enabled=True, name="SKILL TAMER 3", key="ALT+3", interval_min=2.0, tipo="simples"))
    bot.buffs = BuffManager(cfg.buffs, inp, bot.wait, clock.now, bot._grab_plain)
    bot.buffs.good_mode = "sistema"
    inp.focused = False

    def boom(combo, mode, sleep_fn, duration=0.05):
        from dmo_macro.input_backend import InputError
        raise InputError("teclado do sistema só com o jogo em primeiro plano")
    inp.tap_combo = boom
    bot.run(max_time=40)
    assert bot.state.value != "ERROR" and g.kills > 0
    assert 0 < bot.buffs.next_in(cfg.buffs.list[-1]) <= 30 + 120   # adiado, não perdido


def test_aviso_buff_that_is_really_a_skill_becomes_simple(cfg, tmp_path, caplog):
    import logging
    clock, g, inp, bot = env(cfg, tmp_path, n=0)
    cfg.buffs.list.append(dict(enabled=True, name="SKILL TAMER 3", key="3", interval_min=20.0, tipo="aviso"))
    bm = BuffManager(cfg.buffs, inp, bot.wait, clock.now, bot._grab_plain)
    bm.good_mode = "mensagem"
    b = cfg.buffs.list[-1]
    t0 = clock.now()
    with caplog.at_level(logging.INFO, logger="dmo"):
        assert bm.renew(b) == "falhou"
        assert clock.now() - t0 < 4.5                      # uma rodada curta (só o jeito conhecido)
        assert bm.renew(b) == "aplicado"
    assert b["tipo"] == "simples"
    assert any("passei para o tipo 'simples'" in r.getMessage() for r in caplog.records)
    t1 = clock.now()
    bm.renew(b)
    assert clock.now() - t1 < 0.5


def test_short_interval_aviso_buff_migrates_to_simple(tmp_path):
    import yaml
    from dmo_macro.config import default_config, load_config, to_plain
    c = to_plain(default_config())
    c["buffs"]["list"] = [{"name": "SKILL TAMER 3", "enabled": True, "key": "ALT+3", "interval_min": 2.0,
                           "tipo": "aviso"},
                          {"name": "BUFF DMG", "enabled": True, "key": "ALT+0", "interval_min": 90.0, "tipo": "aviso"}]
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(c, allow_unicode=True), encoding="utf-8")
    c2 = load_config(p)
    assert [b["tipo"] for b in c2.buffs.list] == ["simples", "aviso"]
