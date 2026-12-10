"""CAPTCHA REAL (captcha.png na raiz do projeto) com os modelos padrão da configuração.

O recorte real é colado sobre as capturas reais do jogo em várias escalas,
posições e transparências. Pulado se as imagens não existirem."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from dmo_macro.captcha.detector import CaptchaDetector, crop_box
from dmo_macro.captcha.ocr import preprocess_variants
from dmo_macro.config import default_config

CAP = Path("captcha.png")
SHOTS = [Path("calibracao/capturas") / f"captura_20261209_{n}.png" for n in ("164220", "164244", "165206")]


def need(*paths):
    for p in paths:
        if not Path(p).exists():
            pytest.skip(f"imagem real ausente: {p}")


def paste(bg, dlg, x, y, alpha=1.0):
    out = bg.copy()
    h, w = dlg.shape[:2]
    out[y:y + h, x:x + w] = (alpha * dlg + (1 - alpha) * out[y:y + h, x:x + w]).astype(np.uint8)
    return out


@pytest.mark.parametrize("shot", range(3))
@pytest.mark.parametrize("scale", [0.9, 1.0, 1.15])
@pytest.mark.parametrize("alpha", [1.0, 0.85])
def test_real_captcha_detected_over_real_game(shot, scale, alpha):
    need(CAP, *SHOTS)
    cfg = default_config()
    dlg = cv2.imread(str(CAP))
    d = cv2.resize(dlg, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
    bg = cv2.imread(str(SHOTS[shot]))
    x, y = bg.shape[1] // 2 - d.shape[1] // 2 - 150, bg.shape[0] // 2 - d.shape[0] // 2 + 40
    m = CaptchaDetector(cfg.captcha).detect(paste(bg, d, x, y, alpha))
    assert m.found, m.detail
    assert all(h.score > 0.9 for h in m.hits), m.detail
    # o recorte contém o quadro branco dos caracteres inteiro
    ex, ey = x + 73 * scale, y + 243 * scale
    cx, cy, cw, ch = m.char_box
    assert cx <= ex + 3 and cy <= ey + 3 and cx + cw >= ex + 256 * scale - 3 and cy + ch >= ey + 64 * scale - 3


def test_still_detected_while_typing_and_with_other_count():
    """O texto provisório 'Please respond…' some ao digitar e o número de tentativas muda: continua detectado."""
    need(CAP, *SHOTS)
    cfg = default_config()
    dlg = cv2.imread(str(CAP))
    dlg[428:455, 30:400] = dlg[405:420, 30:400].mean(axis=(0, 1))
    cv2.putText(dlg, "abc", (60, 447), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)
    dlg[492:510, 360:380] = dlg[492:510, 380:385].mean(axis=(0, 1))
    cv2.putText(dlg, "2", (368, 507), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
    assert CaptchaDetector(cfg.captcha).detect(paste(cv2.imread(str(SHOTS[0])), dlg, 700, 250)).found


@pytest.mark.parametrize("shot", range(3))
def test_no_false_positive_in_real_game(shot):
    need(*SHOTS)
    m = CaptchaDetector(default_config().captcha).detect(cv2.imread(str(SHOTS[shot])))
    assert not m.found and m.confidence < 0.6, m.detail


def test_preprocessing_removes_noise_dots_from_real_captcha():
    need(CAP)
    dlg = cv2.imread(str(CAP))
    crop = crop_box(dlg, default_config().captcha.char_area)
    vs = dict(preprocess_variants(crop, 3.0))

    def blobs(b):
        n, _l, st, _c = cv2.connectedComponentsWithStats((b == 0).astype(np.uint8))
        return n - 1
    assert blobs(vs["sem_pontos"]) < blobs(vs["otsu"]) / 3  # a maior parte dos pontos sumiu
    assert (vs["sem_pontos"] == 0).mean() > 0.15  # as letras continuam lá


def test_cropped_captcha_image_is_searched_whole():
    """Imagem recortada (433x528): a região de busca relativa cortaria o diálogo; busca na imagem inteira."""
    need(CAP)
    cfg = default_config()
    cfg.captcha.match_threshold, cfg.captcha.min_signals = 0.79, 1
    m = CaptchaDetector(cfg.captcha).detect(cv2.imread(str(CAP)))
    assert m.found and all(h.score > 0.95 for h in m.hits), m.detail


def test_line_removal_cleans_the_I_of_real_captcha():
    """O risco rosa sobre o 'I' (que o OCR lia como 't') sai na variante sem_linhas."""
    need(CAP)
    from dmo_macro.captcha.ocr import remove_lines
    crop = crop_box(cv2.imread(str(CAP)), default_config().captcha.char_area)
    clean = remove_lines(crop, 3.0)
    # faixa por onde o risco passa acima do 'I' (x 64-91, y 10-22 no recorte): tinta no original, nada depois
    orig = (crop[10:22, 64:91].min(axis=2) < 200).mean()
    after = (clean[10 * 3:22 * 3, 64 * 3:91 * 3] == 0).mean()
    assert orig > 0.08 and after < 0.02, (orig, after)
    # a haste do 'I' (bbox x 64-91, y 33-64) continua inteira
    stem = clean[43 * 3:53 * 3, 75 * 3:79 * 3]
    assert (stem == 0).mean() > 0.9
