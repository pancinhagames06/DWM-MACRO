"""Segundo plano: jogo que ignora teclas sem foco (como o DMO nos testes reais),
aguardar foco, pausa quando o jogo não responde e diagnóstico automático."""
import pytest

from dmo_macro import input_backend, win32
from dmo_macro.clock import SimClock
from dmo_macro.config import ConfigError, default_config, save_config
from dmo_macro.diagnostics import run_background_diagnosis, summarize
from dmo_macro.farm import FarmBot, State
from dmo_macro.input_backend import BACKENDS, RecordingInput, make_backend
from dmo_macro.sim.game import SimConfig, SimGame, SimMessageInput
from dmo_macro.vision.target import TargetValidator


def env(cfg, **kw):
    clock = SimClock()
    game = SimGame(cfg, SimConfig(**{"seed": 1, "n_monsters": 5, **kw}), clock)
    inp = RecordingInput(sink=game.on_key)
    bot = FarmBot(cfg, game, inp, clock, focus_fn=lambda: game.focused)
    return clock, game, inp, bot


def test_unfocused_game_ignores_keys_and_bot_pauses_itself(cfg):
    """Reproduz o log real: sem foco, TAB não tem efeito. O macro deve perceber e pausar."""
    clock, game, inp, bot = env(cfg)
    game.set_focus(False)
    bot.run(max_time=120)
    assert game.kills == 0 and game.ignored_keys > 0
    assert bot.control.paused and "não respondeu" in bot.control.pause_reason
    assert bot.unanswered_tabs >= cfg.targeting.max_unanswered_tabs
    assert inp.held_keys == set()


def test_wait_for_focus_sends_nothing_and_resumes(cfg):
    cfg.input.pause_when_unfocused = True
    clock, game, inp, bot = env(cfg)
    game.set_focus(False)
    clock.add_listener(lambda t, dt: game.set_focus(True) if t >= 20 and not game.focused else None)
    bot.run(max_time=60)
    early = [e for e in inp.events if e[1]]
    assert game.ignored_keys == 0  # nada foi enviado enquanto o jogo estava sem foco
    assert bot.stats["focus_waits"] == 1
    assert game.kills >= 3  # retomou sozinho quando o foco voltou
    assert all(t >= 20 for t, _k, d in game.log_keys if d)
    assert early


def test_focus_lost_mid_action_releases_keys(cfg):
    cfg.input.pause_when_unfocused = True
    clock, game, inp, bot = env(cfg, n_monsters=0, npc_pos=None)
    lost = {"done": False}

    def ctrl(t, dt):
        if not lost["done"] and game.held & {"W", "A", "S", "D"}:
            game.set_focus(False)
            lost["done"] = True
    clock.add_listener(ctrl)
    bot.run(max_time=30)
    assert lost["done"] and bot.waiting_focus
    assert inp.held_keys == set()


def _diag(cfg, accepts_activation, focused=False):
    clock = SimClock()
    game = SimGame(cfg, SimConfig(seed=2, monsters_at=[(0.8, 0.4), (-0.9, 0.6)], npc_pos=None), clock)
    game.set_focus(focused)
    game.accepts_fake_activation = accepts_activation

    def sender(name):
        b = SimMessageInput.make(game, fake_activation=name != "postmessage")
        return lambda: b.tap("TAB", clock.sleep, 0.05)
    names = ["postmessage", "postmessage_ativacao", "sendmessage_ativacao"]
    return run_background_diagnosis([(n, BACKENDS[n], sender(n)) for n in names], game.grab,
                                    TargetValidator(cfg.target_panel), cfg.target_panel.roi,
                                    lambda: game.focused, clock.sleep)


def test_diagnosis_finds_activation_method(cfg):
    res = _diag(cfg, accepts_activation=True)
    assert [r.worked for r in res] == [False, True]
    assert res[1].method == "postmessage_ativacao"
    assert "ACEITA" in summarize(res)


def test_diagnosis_reports_foreground_only(cfg):
    res = _diag(cfg, accepts_activation=False)
    assert [r.worked for r in res] == [False, False, False]
    assert "PRIMEIRO PLANO" in summarize(res)


def test_diagnosis_invalid_when_game_focused(cfg):
    res = _diag(cfg, accepts_activation=False, focused=True)
    assert all(r.worked is None for r in res)
    assert "inválido" in summarize(res)


def test_fake_activation_is_sent_before_keydown(monkeypatch):
    calls = []
    monkeypatch.setattr(win32, "fake_activate", lambda h, sync=False: calls.append(("act", h, sync)) or True)
    monkeypatch.setattr(win32, "post_key", lambda h, vk, down, send_char=False, alt_held=False, sync=False:
                        calls.append(("key", vk, down, sync)) or True)
    b = make_backend("sendmessage_ativacao", lambda: 77)
    b.tap("TAB", lambda s: None)
    assert calls == [("act", 77, True), ("key", 0x09, True, True), ("key", 0x09, False, True)]
    calls.clear()
    make_backend("postmessage", lambda: 77).tap("TAB", lambda s: None)
    assert [c[0] for c in calls] == ["key", "key"]


def test_backend_names_and_validation(tmp_path):
    for n in BACKENDS:
        assert make_backend(n, lambda: 1) is not None
    with pytest.raises(ValueError):
        make_backend("xyz", lambda: 1)
    cfg = default_config()
    cfg.input.backend = "postmessage_ativacao"
    save_config(cfg, tmp_path / "ok.yaml")
    cfg.input.backend = "xyz"
    with pytest.raises(ConfigError):
        save_config(cfg, tmp_path / "bad.yaml")


def test_sendinput_never_types_into_other_window(monkeypatch):
    """Com outro programa em foco (ex.: CS2), SendInput não envia nada."""
    sent = []
    monkeypatch.setattr(input_backend.win32, "foreground_window", lambda: 999)
    monkeypatch.setattr(input_backend.win32, "send_key", lambda vk, down: sent.append(vk) or True)
    b = make_backend("sendinput", lambda: 123)
    with pytest.raises(input_backend.InputError):
        b.key_down("TAB")
    assert sent == []


def test_taskbar_attention_is_noop_off_windows():
    if win32.IS_WINDOWS:
        return
    assert win32.taskbar_attention(123, True) == ""
    assert win32.flash_window(123, True) is False
