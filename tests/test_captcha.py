"""Etapa 2 — detecção do CAPTCHA, pausa segura, OCR e retomada autorizada (seção 7)."""
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

from dmo_macro.captcha.detector import CaptchaDetector, save_signal
from dmo_macro.captcha.ocr import OcrEngine, preprocess_variants
from dmo_macro.clock import SimClock
from dmo_macro.farm import FarmBot, State
from dmo_macro.input_backend import RecordingInput
from dmo_macro.sim.game import SimConfig, SimGame


def calibrate(cfg, tmp_path, scale=1.0):
    """Faz o que o usuário faz na aba CAPTCHA: marca título, botão e área dos caracteres."""
    g = SimGame(cfg, SimConfig(seed=3, n_monsters=4))
    g.captcha_text = "a7%K$2@"
    g.captcha_scale = scale
    f = g.grab()
    b = g.captcha_boxes
    cfg.captcha.signals = [{"name": n, "file": save_signal(f, b[n], n, tmp_path), "box": list(b[n])}
                           for n in ("title", "confirm")]
    cfg.captcha.char_area = list(b["chars"])
    cfg.logging.dir = str(tmp_path / "logs")
    return cfg


class FakeOcr:
    def __init__(self, by_variant=None, default="a7%K$2@"):
        self.by_variant = by_variant or {}
        self.default = default
        self.calls = 0

    def classification(self, data, probability=False):
        self.calls += 1
        return self.default


def env(cfg, ocr=None, **sim):
    clock = SimClock()
    base = dict(seed=1, n_monsters=5)
    base.update(sim)
    game = SimGame(cfg, SimConfig(**base), clock)
    inp = RecordingInput(sink=game.on_key)
    bot = FarmBot(cfg, game, inp, clock)
    bot.ocr = OcrEngine(cfg.captcha.ocr.charset, 3.0, engine=ocr or FakeOcr())
    return clock, game, inp, bot


# --------------------------------------------------------------- detecção
@pytest.mark.parametrize("w,h,k,off", [(1024, 768, 1.0, (0, 0)), (800, 600, 0.85, (40, -30)),
                                       (1920, 1080, 1.2, (-90, 50)), (1280, 720, 1.0, (150, 70))])
def test_detects_in_resolutions_scales_and_positions(cfg, tmp_path, w, h, k, off):
    calibrate(cfg, tmp_path)
    g = SimGame(cfg, SimConfig(width=w, height=h, seed=9, n_monsters=6))
    g.captcha_text, g.captcha_scale, g.captcha_offset = "Q9@x", k, off
    m = CaptchaDetector(cfg.captcha).detect(g.grab())
    assert m.found, m.detail
    ex, ey, ew, eh = g.captcha_boxes["chars"]
    cx, cy, cw, ch = m.char_box
    # o recorte (com margem) contém a área real dos caracteres inteira
    assert cx <= ex + 2 and cy <= ey + 2 and cx + cw >= ex + ew - 2 and cy + ch >= ey + eh - 2, (m.char_box, (ex, ey, ew, eh))
    assert cw <= ew * 1.25 and ch <= eh * 1.3


def test_noise_and_distortion_do_not_matter_for_detection(cfg, tmp_path):
    calibrate(cfg, tmp_path)
    for txt in ("%%%%", "@$@$@$", "ab", "Zz9%$@xQ"):
        g = SimGame(cfg, SimConfig(seed=4))
        g.captcha_text = txt
        g.attack_flash_until = 10  # efeitos de combate por cima
        assert CaptchaDetector(cfg.captcha).detect(g.grab()).found, txt


def test_no_false_positive_without_captcha_or_with_single_signal(cfg, tmp_path):
    calibrate(cfg, tmp_path)
    d = CaptchaDetector(cfg.captcha)
    for seed in range(5):
        g = SimGame(cfg, SimConfig(seed=seed, n_monsters=6))
        g.attack_flash_until = 10
        assert not d.detect(g.grab()).found
    g = SimGame(cfg, SimConfig(seed=5))
    g.captcha_only_confirm = True  # um botão "Confirm" sozinho não é CAPTCHA
    assert not d.detect(g.grab()).found


@pytest.mark.parametrize("name", ["captura_20261209_164220.png", "captura_20261209_164244.png",
                                  "captura_20261209_165206.png"])
def test_no_false_positive_on_real_game_captures(cfg, tmp_path, name):
    p = Path("calibracao/capturas") / name
    if not p.exists():
        pytest.skip("captura real ausente")
    calibrate(cfg, tmp_path)
    assert not CaptchaDetector(cfg.captcha).detect(cv2.imread(str(p))).found


def test_default_config_is_calibrated_with_real_templates(cfg):
    assert CaptchaDetector(cfg.captcha).calibrated
    assert cfg.captcha.signals[0]["name"] == "texto_pergunta"
    assert "respond" not in " ".join(s["name"] for s in cfg.captcha.signals)  # placeholder não é sinal


def test_uncalibrated_detector_reports_clearly(cfg):
    cfg.captcha.signals = []
    cfg.captcha.char_area = None
    d = CaptchaDetector(cfg.captcha)
    assert not d.calibrated and "NÃO CALIBRADO" in d.status()
    assert not d.detect(np.zeros((600, 800, 3), np.uint8)).found


# --------------------------------------------------------------- OCR
def test_preprocessing_variants(cfg, tmp_path):
    g = SimGame(cfg, SimConfig(seed=3))
    g.captcha_text = "a7%K$2@"
    f = g.grab()
    x, y, w, h = g.captcha_boxes["chars"]
    vs = preprocess_variants(f[y:y + h, x:x + w], 3.0)
    names = [n for n, _ in vs]
    assert names == ["original", "ampliada", "contraste", "sem_ruido", "otsu", "adaptativa", "otsu_limpa",
                     "sem_pontos", "mediana_sem_pontos", "sem_linhas", "sem_linhas_cheia"]
    for n, v in vs[1:]:
        assert v.ndim == 2 and v.shape == (h * 3, w * 3)
    otsu = dict(vs)["otsu"]
    assert set(np.unique(otsu)) <= {0, 255} and (otsu == 255).mean() > 0.5  # texto escuro em fundo claro


class SeqOcr:
    """OCR falso: devolve as respostas na ordem das variantes."""

    def __init__(self, answers):
        self.answers = iter(answers)

    def classification(self, data, probability=False):
        return next(self.answers)


NAMES = ["original", "ampliada", "contraste", "sem_ruido", "otsu", "adaptativa", "otsu_limpa", "sem_pontos",
         "mediana_sem_pontos", "sem_linhas", "sem_linhas_cheia"]


def test_ocr_voting_special_chars_and_filter():
    ans = ["a7%K$2@", "a7%K$2@", "a7%KS2@", "", "a7%K$2@ ", "a 7%K$2@", "a7%K$2@\n", "a7%K$2@", "a7%KS2@",
           "a7%K$2@", "a7%KS2@"]
    eng = OcrEngine("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789%$@", engine=SeqOcr(ans))
    r = eng.read(np.full((40, 120, 3), 200, np.uint8))
    assert r.available and r.text == "a7%K$2@" and len(r.candidates) == 11
    assert r.alternatives and r.alternatives[0][0] == "a7%KS2@"


def test_ocr_real_case_line_over_I():
    """Caso real: risco sobre o 'I' faz 9 variantes lerem 'ctrnfb'; as 2 sem riscos leem 'CIRNFB'."""
    from dmo_macro.config import CHARSET_UPPER
    ans = ["ctrnfb"] * 9 + ["CIRNFB", "CIRNFB"]
    r = OcrEngine(CHARSET_UPPER, engine=SeqOcr(ans)).read(np.full((40, 120, 3), 200, np.uint8))
    assert r.text == "CIRNFB" and "sem riscos" in r.detail
    assert r.alternatives[0][0] == "CTRNFB"  # a leitura errada continua visível como alternativa


def test_ocr_uppercase_charset_uppercases():
    from dmo_macro.config import CHARSET_UPPER
    r = OcrEngine(CHARSET_UPPER, engine=SeqOcr(["cirnfb"] * 11)).read(np.full((40, 120, 3), 200, np.uint8))
    assert r.text == "CIRNFB"


def test_ocr_clean_variants_disagree_falls_back_to_vote():
    ans = ["abc"] * 9 + ["abd", "abe"]
    r = OcrEngine("", engine=SeqOcr(ans)).read(np.full((40, 120, 3), 200, np.uint8))
    assert r.text == "abc" and "concordam" in r.detail


def test_ocr_empty_and_unavailable():
    class Empty:
        def classification(self, data, probability=False):
            return ""
    r = OcrEngine("", engine=Empty()).read(np.full((40, 120, 3), 200, np.uint8))
    assert r.available and r.text == "" and "não reconheceu" in r.detail
    eng = OcrEngine("")
    eng._error = "ddddocr indisponível: No module named 'ddddocr'"
    r = eng.read(np.zeros((10, 10, 3), np.uint8))
    assert not r.available and "indisponível" in r.detail


# --------------------------------------------------------------- pausa e retomada
def _show_captcha_at(game, clock, t_show, t_hide=None, text="x7$Q"):
    def ctrl(t, dt):
        if t >= t_show and game.captcha_text is None and (t_hide is None or t < t_hide):
            game.captcha_text = text
        if t_hide is not None and t >= t_hide:
            game.captcha_text = None
    clock.add_listener(ctrl)


def wait_ocr(bot, timeout=5):
    t0 = time.time()
    while bot.captcha is not None and bot.captcha.ocr_running and time.time() - t0 < timeout:
        time.sleep(0.02)


def test_captcha_pauses_farm_immediately_and_releases_keys(cfg, tmp_path):
    calibrate(cfg, tmp_path)
    clock, game, inp, bot = env(cfg)
    _show_captcha_at(game, clock, 15.0)
    states = []
    bot.state_listeners.append(lambda o, n, r: states.append((clock.now(), n)))
    bot.run(max_time=60)
    t_cap = next(t for t, s in states if s == State.CAPTCHA_DETECTED)
    assert t_cap - 15.0 <= 1.5  # confirmado em ~2 verificações
    after = [e for e in game.log_keys if e[0] > t_cap + 0.01 and e[2]]
    assert after == []  # nenhuma tecla depois da detecção (nem ataque, nem patrulha, nem item)
    assert inp.held_keys == set() and game.held == set()
    assert bot.state == State.STOPPED and bot.stats["captchas"] == 1
    wait_ocr(bot)
    info = bot.captcha
    assert info.visible and not info.ready
    assert info.ocr is not None and info.ocr.text == "A7%K$2@"  # padrão: só maiúsculas
    assert len(info.images) == 2 and all(Path(p).exists() for p in info.images)
    img = cv2.imread(info.images[0])
    assert img.shape[0] < 400 and img.shape[1] < 500  # só o recorte do desafio, não a tela inteira


def test_disappearance_does_not_resume_without_authorization(cfg, tmp_path):
    calibrate(cfg, tmp_path)
    clock, game, inp, bot = env(cfg)
    _show_captcha_at(game, clock, 10.0, t_hide=25.0)
    bot.run(max_time=80)
    assert bot.captcha is not None and not bot.captcha.visible and bot.captcha.ready
    assert not [e for e in game.log_keys if e[0] > 10.5 and e[2]]  # continuou parado


def test_authorization_before_disappearance_is_refused(cfg, tmp_path):
    calibrate(cfg, tmp_path)
    clock, game, inp, bot = env(cfg)
    _show_captcha_at(game, clock, 10.0)
    clock.add_listener(lambda t, dt: bot.control.authorize_captcha_resume() if 20 <= t < 20.06 else None)
    bot.run(max_time=40)
    assert bot.captcha is not None and bot.captcha.visible
    assert not [e for e in game.log_keys if e[0] > 10.5 and e[2]]


def test_resume_after_disappearance_and_authorization(cfg, tmp_path):
    calibrate(cfg, tmp_path)
    clock, game, inp, bot = env(cfg)
    _show_captcha_at(game, clock, 10.0, t_hide=25.0)
    clock.add_listener(lambda t, dt: bot.control.authorize_captcha_resume() if 35 <= t < 35.06 else None)
    kills_before = {}
    clock.add_listener(lambda t, dt: kills_before.setdefault("k", game.kills) if t >= 34 else None)
    bot.run(max_time=90)
    assert bot.captcha is None
    assert any(e[0] > 35 and e[1] == "TAB" for e in game.log_keys)
    assert game.kills > kills_before["k"]


def test_capture_failure_during_captcha_keeps_paused(cfg, tmp_path):
    calibrate(cfg, tmp_path)
    clock, game, inp, bot = env(cfg)
    _show_captcha_at(game, clock, 10.0, t_hide=20.0)

    def ctrl(t, dt):
        game.capture_fail_forever = 22.0 <= t < 40.0
        if 30 <= t < 30.06:
            bot.control.authorize_captcha_resume()
    clock.add_listener(ctrl)
    bot.run(max_time=45)
    assert bot.captcha is not None  # autorização durante a falha foi ignorada
    assert "Falha de captura" in bot.captcha.message or bot.captcha.capture_error == ""
    assert not [e for e in game.log_keys if e[0] > 10.5 and e[2]]


def test_pause_hotkey_does_not_leave_captcha_state(cfg, tmp_path):
    calibrate(cfg, tmp_path)
    clock, game, inp, bot = env(cfg)
    _show_captcha_at(game, clock, 10.0)
    clock.add_listener(lambda t, dt: bot.control.toggle_pause() if 15 <= t < 15.06 else None)
    clock.add_listener(lambda t, dt: bot.control.toggle_pause() if 20 <= t < 20.06 else None)
    seen = []
    bot.state_listeners.append(lambda o, n, r: seen.append(n))
    bot.run(max_time=30)
    assert seen.count(State.CAPTCHA_DETECTED) == 1 and State.PAUSED not in seen[seen.index(State.CAPTCHA_DETECTED):]


def test_no_detection_when_uncalibrated_logs_warning(cfg, tmp_path, caplog):
    cfg.logging.dir = str(tmp_path)
    cfg.captcha.signals = []
    cfg.captcha.char_area = None
    clock, game, inp, bot = env(cfg)
    _show_captcha_at(game, clock, 5.0)
    import logging
    with caplog.at_level(logging.INFO, logger="dmo"):
        bot.run(max_time=15)
    assert bot.stats["captchas"] == 0
    assert any("NÃO CALIBRADO" in r.getMessage() for r in caplog.records)


def test_captcha_check_runs_in_background_with_real_clock(cfg, tmp_path):
    """Com o relógio real a busca do CAPTCHA (~50 ms) roda em outra thread: o laço de combate não espera."""
    import time as _t
    from dmo_macro.clock import RealClock
    from dmo_macro.farm import CaptchaDetected, FarmBot
    from dmo_macro.input_backend import RecordingInput
    from dmo_macro.sim.game import SimConfig, SimGame
    calibrate(cfg, tmp_path)
    cfg.captcha.ocr.enabled = False
    g = SimGame(cfg, SimConfig(seed=3, n_monsters=4))
    g.captcha_text = "a7%K$2@"
    frame = g.grab()
    bot = FarmBot(cfg, g, RecordingInput(), RealClock())
    bot.state = State.ATTACKING
    assert bot._captcha_async
    slow = bot.captcha_detector.detect
    bot.captcha_detector.detect = lambda f: (_t.sleep(0.05), slow(f))[1]
    raised = False
    worst = 0.0
    t_end = _t.monotonic() + 5
    while _t.monotonic() < t_end:
        t0 = _t.monotonic()
        try:
            bot._check_captcha(frame)
        except CaptchaDetected:
            raised = True
            break
        worst = max(worst, _t.monotonic() - t0)
        _t.sleep(0.02)
    bot._captcha_quit = True
    assert raised
    assert worst < 0.02          # nunca bloqueou pela busca de 50 ms
