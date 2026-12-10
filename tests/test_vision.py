"""Reconhecimento visual contra o simulador: monstros, rastreador, alvo, barras, HP, movimento."""
import numpy as np
import pytest

from conftest import make_env
from dmo_macro.config import ConfigError, default_config, load_config, save_config
from dmo_macro.sim.game import SimConfig, SimGame
from dmo_macro.vision.bars import BarReader
from dmo_macro.vision.color import bgr_to_hex, hex_to_bgr, match_mask
from dmo_macro.vision.hp import HPMonitor
from dmo_macro.vision.monsters import MonsterDetector
from dmo_macro.vision.motion import MotionEstimator
from dmo_macro.vision.roi import bar_fill, px_to_roi, roi_to_px
from dmo_macro.vision.target import TargetValidator
from dmo_macro.vision.tracker import CandidateTracker


def visible_bars(game, cfg):
    """Centros das barrinhas de nome que ficam inteiras dentro da ROI e fora das exclusões."""
    W, H = game.s.width, game.s.height
    x1, y1, x2, y2 = roi_to_px(cfg.monster_detection.roi, (H, W))
    out = []
    for m in game.monsters:
        if not m.alive:
            continue
        sx, sy = game.world_to_screen(m.x, m.y)
        ay = int(28 * game.ppu / 160)
        bx, by = sx, sy - ay - 14 + 2
        if not (x1 + 27 <= bx <= x2 - 27 and y1 + 3 <= by <= y2 - 4):
            continue
        if any(ex1 <= bx <= ex2 and ey1 <= by <= ey2
               for ex1, ey1, ex2, ey2 in (roi_to_px(e, (H, W)) for e in cfg.monster_detection.exclude_rois)):
            continue
        out.append((bx, by))
    return out


@pytest.mark.parametrize("w,h", [(800, 600), (1024, 768), (1280, 720), (1920, 1080)])
def test_capture_and_detection_in_resolutions(cfg, w, h):
    game = SimGame(cfg, SimConfig(width=w, height=h, seed=3, n_monsters=6))
    frame = game.grab()
    assert frame.shape == (h, w, 3)
    det = MonsterDetector(cfg.monster_detection).detect(frame)
    expected = visible_bars(game, cfg)
    assert expected, "cenário sem monstros visíveis"
    assert len(det) == len(expected), (w, h, [d.center for d in det], expected)
    for bx, by in expected:
        assert any(abs(d.center[0] - bx) < 6 and abs(d.center[1] - by) < 6 for d in det)
    hp = BarReader(cfg.bars.digimon_hp).read(frame)
    assert hp.ok and hp.pct > 95


@pytest.mark.parametrize("seed", range(5))
def test_effects_and_bodies_do_not_create_false_positives(cfg, seed):
    """Partículas laranja, linha de ataque, NPC e jogador não viram monstros."""
    game = SimGame(cfg, SimConfig(seed=seed, n_monsters=0))
    game.attack_flash_until = 10.0
    assert MonsterDetector(cfg.monster_detection).detect(game.grab()) == []


def test_bar_mode_ignores_monster_body_touching_bar(cfg):
    """Corpo laranja colado na barra: a barra continua sendo detectada uma vez só."""
    game = SimGame(cfg, SimConfig(monsters_at=[(-2.0, 1.0), (-1.75, 1.08), (2.0, -1.5)], npc_pos=None))
    det = MonsterDetector(cfg.monster_detection).detect(game.grab())
    assert 2 <= len(det) <= 3


def test_blob_mode_detects_bodies(cfg):
    cfg.monster_detection.mode = "mancha"
    cfg.monster_detection.colors = ["#eb6e14"]
    cfg.monster_detection.tolerance = 25
    game = SimGame(cfg, SimConfig(monsters_at=[(-2.0, 1.0), (2.0, -1.0)], npc_pos=None, effects=False))
    det = MonsterDetector(cfg.monster_detection).detect(game.grab())
    assert len(det) == 2


def test_tracker_does_not_duplicate_and_needs_confirmation(cfg):
    clock, game, inp, bot = make_env(cfg, seed=4, n_monsters=4, npc_pos=None)
    det = MonsterDetector(cfg.monster_detection)
    tr = CandidateTracker(cfg.tracker.max_match_dist_frac, cfg.tracker.min_hits, cfg.tracker.max_missed)
    assert tr.update(det.detect(game.grab()), (768, 1024)) == []
    for _ in range(5):
        clock.sleep(0.2)
        conf = tr.update(det.detect(game.grab()), (768, 1024))
    assert len(conf) == len(visible_bars(game, cfg))
    assert len(tr.tracks) == len(conf)


def test_target_validator_states(cfg):
    game = SimGame(cfg, SimConfig(monsters_at=[(1.0, 1.0)], npc_pos=(0.5, 0.2)))
    v = TargetValidator(cfg.target_panel, cfg.target_profiles)
    s = v.read(game.grab())
    assert not s.present and not s.valid
    game.on_key("TAB", True)  # NPC (barra verde) → não é monstro
    s = v.read(game.grab())
    assert not s.valid
    game.on_key("TAB", True)  # monstro
    s = v.read(game.grab())
    assert s.valid and s.hp_fraction > 0.95 and s.confidence > 0.8
    game.on_key("1", True)
    s = v.read(game.grab())
    assert s.valid and 0.65 < s.hp_fraction < 0.85


def test_target_invalid_colors(cfg):
    cfg.target_panel.invalid_colors = ["#28c828"]
    game = SimGame(cfg, SimConfig(monsters_at=[(2.5, 2.5)], npc_pos=(0.5, 0.2)))
    game.on_key("TAB", True)
    s = TargetValidator(cfg.target_panel).read(game.grab())
    assert s.present and not s.valid and "não-monstro" in s.reason


def test_target_profiles_filter(cfg):
    """Com 'somente perfis ativos', o alvo só vale se a região do perfil bater."""
    game = SimGame(cfg, SimConfig(monsters_at=[(1.0, 1.0)], npc_pos=None))
    game.on_key("TAB", True)
    frame = game.grab()
    prof = {"name": "barra cheia", "active": True, "roi": cfg.target_panel.roi,
            "colors": ["#ff9217"], "tolerance": 10, "min_pixels_pct": 1.0}
    pc = {"only_matching": True, "profiles": [prof]}
    s = TargetValidator(cfg.target_panel, pc).read(frame)
    assert not s.valid and "fora dos perfis" in s.reason
    prof["colors"] = ["#ec4e3b"]
    s = TargetValidator(cfg.target_panel, pc).read(frame)
    assert s.valid and s.profile == "barra cheia"
    prof["active"] = False
    assert not TargetValidator(cfg.target_panel, pc).read(frame).valid


def test_color_helpers():
    assert hex_to_bgr("#92271c") == (0x1c, 0x27, 0x92)
    assert bgr_to_hex((0x1c, 0x27, 0x92)) == "#92271c"
    img = np.zeros((2, 2, 3), np.uint8)
    img[0, 0] = (0x1c, 0x27, 0x92)
    img[0, 1] = (0x1c + 20, 0x27, 0x92)
    m = match_mask(img, ["#92271c"], 10)
    assert m[0, 0] == 255 and m[0, 1] == 0 and m[1, 1] == 0
    assert match_mask(img, ["#92271c"], 20)[0, 1] == 255
    with pytest.raises(ValueError):
        hex_to_bgr("123")


def test_roi_roundtrip():
    roi = px_to_roi(826, 51, 981, 70, (1057, 1920, 3))
    assert roi_to_px(roi, (1057, 1920)) == (826, 51, 981, 70)
    assert px_to_roi(981, 70, 826, 51, (1057, 1920)) == roi  # arraste invertido


def test_bar_fill_tolerates_text_over_bar():
    m = np.zeros((10, 100), np.uint8)
    m[:, :60] = 255
    m[2:8, 20:40] = 0  # números escritos sobre a barra
    fill, conf = bar_fill(m)
    assert abs(fill - 0.6) < 0.02 and conf > 0.95
    m2 = np.zeros((10, 100), np.uint8)
    m2[:, 70:75] = 255
    assert bar_fill(m2)[1] < 0.5


@pytest.mark.parametrize("pct", [100, 75, 50, 25, 10])
def test_digimon_hp_and_ds_bars_partial(cfg, pct):
    game = SimGame(cfg, SimConfig(n_monsters=0, npc_pos=None))
    game.hp, game.ds = pct, pct
    f = game.grab()
    hp = BarReader(cfg.bars.digimon_hp).read(f)
    ds = BarReader(cfg.bars.digimon_ds).read(f)
    assert hp.ok and abs(hp.pct - pct) <= 4, hp
    assert ds.ok and abs(ds.pct - pct) <= 4, ds


def test_hp_smoothing_ignores_oscillation(cfg):
    game = SimGame(cfg, SimConfig(n_monsters=0, npc_pos=None))
    hp = HPMonitor(cfg.hp, cfg.bars.digimon_hp)
    t = 0.0
    for i in range(30):
        game.hp = 80.0 if i % 7 else 55.0
        hp.read(game.grab(), t)
        assert hp.evaluate(t).event == "none", i
        t += 0.25


def test_hp_real_drop_detected_after_confirmation(cfg):
    game = SimGame(cfg, SimConfig(n_monsters=0, npc_pos=None))
    hp = HPMonitor(cfg.hp, cfg.bars.digimon_hp)
    t, events = 0.0, []
    for i in range(20):
        game.hp = 90.0 - (i * 5.0 if i > 4 else 0)
        hp.read(game.grab(), t)
        events.append(hp.evaluate(t).event)
        t += 0.25
    assert "drop" in events
    assert events.index("drop") >= 4 + cfg.hp.confirm_frames - 1


def test_hp_bar_vanishing_after_low_counts_as_low(cfg):
    """HP despenca até a barra sumir: conta como 'baixo', não como 'ilegível'."""
    game = SimGame(cfg, SimConfig(n_monsters=0, npc_pos=None))
    hp = HPMonitor(cfg.hp, cfg.bars.digimon_hp)
    t, events = 0.0, []
    for v in [60, 40, 28, 15, 3, 1, 0, 0]:
        game.hp = v
        hp.read(game.grab(), t)
        events.append(hp.evaluate(t).event)
        t += 0.25
    assert events[-1] == "low"


def test_motion_estimator_measures_scroll(cfg):
    game = SimGame(cfg, SimConfig(n_monsters=0, npc_pos=None, effects=False))
    me = MotionEstimator(cfg.motion.roi, 0.35, 0.08)
    me.update(game.grab())
    game.px += 0.3
    m = me.update(game.grab())
    assert me.reliable(m)
    assert abs(m.dx - (-0.3 * game.ppu)) < 6 and abs(m.dy) < 6


def test_config_validation_and_roundtrip(tmp_path):
    cfg = default_config()
    p = save_config(cfg, tmp_path / "c.yaml")
    again = load_config(p)
    assert again.bars.digimon_hp.colors == cfg.bars.digimon_hp.colors
    bad = default_config()
    bad.bars.digimon_hp.roi = [0.3, 0.1, 0.2, 0.2]
    with pytest.raises(ConfigError):
        save_config(bad, tmp_path / "x.yaml")
    bad = default_config()
    bad["items"].rules[0].key = "ALT+QQ"
    with pytest.raises(ConfigError):
        save_config(bad, tmp_path / "x.yaml")
    bad = default_config()
    bad.hotkeys.stop = "F1"
    bad["items"].rules[0].key = "F1"
    bad["items"].rules[0].enabled = True
    with pytest.raises(ConfigError, match="atalho do macro"):
        save_config(bad, tmp_path / "x.yaml")
    with pytest.raises(ConfigError):
        load_config(tmp_path / "nao_existe.yaml")
    assert load_config(tmp_path / "nao_existe.yaml", create_if_missing=True).config_version == 2


def test_v1_config_is_migrated(tmp_path):
    old = tmp_path / "v1.yaml"
    old.write_text("window:\n  title_contains: 'Client Version 1.2.0(0)'\n"
                   "hp:\n  roi: [0.02, 0.03, 0.22, 0.06]\n  bar_hsv: []\n"
                   "keys: {target: TAB, attack: '2', forward: W, backward: S, left: A, right: D}\n", encoding="utf-8")
    cfg = load_config(old)
    assert cfg.window.title_contains == "Client Version 1.2.0(0)"
    assert cfg["keys"]["attack"] == "2"
    assert "roi" not in cfg.hp  # região antiga descartada
    assert cfg._notes


def test_old_default_charset_is_migrated(tmp_path):
    from dmo_macro.config import CHARSET_MIXED, CHARSET_UPPER
    cfg = default_config()
    cfg.captcha.ocr.charset = CHARSET_MIXED
    p = save_config(cfg, tmp_path / "c.yaml")
    again = load_config(p)
    assert again.captcha.ocr.charset == CHARSET_UPPER and again._notes
    cfg.captcha.ocr.charset = "ABC123"  # personalizado: não mexe
    p = save_config(cfg, tmp_path / "d.yaml")
    assert load_config(p).captcha.ocr.charset == "ABC123"
