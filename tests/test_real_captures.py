"""Testes com as capturas REAIS do jogo em calibracao/capturas (1920x1057).

São pulados se as imagens não existirem. Validam os padrões da
configuração contra o jogo de verdade (não o simulador).
"""
from pathlib import Path

import cv2
import pytest

from dmo_macro.config import default_config
from dmo_macro.vision.bars import BarReader
from dmo_macro.vision.monsters import MonsterDetector
from dmo_macro.vision.roi import roi_to_px
from dmo_macro.vision.target import TargetValidator

CAP = Path("calibracao/capturas")
SHOTS = {
    # arquivo: (mín. de barras de monstro, alvo selecionado?)
    "captura_20261209_164220.png": (25, True),   # Tokyo Tower, DemiMeramon
    "captura_20261209_164244.png": (8, True),    # Digimon Maze, Diablomon
    "captura_20261209_165206.png": (1, False),   # NPCs + 1 Diablomon com barra
}


def load(name):
    p = CAP / name
    if not p.exists():
        pytest.skip(f"captura real ausente: {p}")
    return cv2.imread(str(p))


@pytest.mark.parametrize("name", SHOTS)
def test_digimon_bars_read_full(name):
    cfg = default_config()
    img = load(name)
    for bar in ("digimon_hp", "digimon_ds"):
        r = BarReader(cfg.bars[bar]).read(img)
        assert r.ok and r.pct >= 95, (bar, r)


@pytest.mark.parametrize("name", SHOTS)
def test_digimon_bars_partial(name):
    """Escurece parte da barra real (como o jogo faz ao perder HP/DS) e confere a leitura."""
    cfg = default_config()
    img = load(name)
    for bar in ("digimon_hp", "digimon_ds"):
        for frac in (0.7, 0.4, 0.15):
            im = img.copy()
            x1, y1, x2, y2 = roi_to_px(cfg.bars[bar].roi, im.shape)
            cut = x1 + int((x2 - x1) * frac)
            im[y1:y2, cut:x2] = (16, 16, 16)
            r = BarReader(cfg.bars[bar]).read(im)
            assert r.ok and abs(r.pct - frac * 100) <= 6, (bar, frac, r)


@pytest.mark.parametrize("name", SHOTS)
def test_target_panel(name):
    cfg = default_config()
    s = TargetValidator(cfg.target_panel).read(load(name))
    assert s.valid == SHOTS[name][1], s
    if s.valid:
        assert s.hp_fraction > 0.9


@pytest.mark.parametrize("name", SHOTS)
def test_monster_namebars(name):
    cfg = default_config()
    det = MonsterDetector(cfg.monster_detection).detect(load(name))
    assert len(det) >= SHOTS[name][0], len(det)
    for d in det:  # todas com formato de barrinha de nome
        assert 25 <= d.w <= 90 and 2 <= d.h <= 10


def test_no_namebar_on_npcs():
    """Na captura com NPCs (Master SaberLeomon, Anubimon...), só a barra do Diablomon conta."""
    cfg = default_config()
    det = MonsterDetector(cfg.monster_detection).detect(load("captura_20261209_165206.png"))
    assert len(det) == 1
    x, y = det[0].center
    assert x > 1100 and y < 350  # Diablomon à direita, perto da plataforma
