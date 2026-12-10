"""Detecção do CAPTCHA por vários sinais visuais concordantes.

Calibração (feita na interface, com o desafio aberto): o usuário marca
alguns elementos característicos — p.ex. o texto "Please respond to
question below" (âncora), o botão "Confirm" — e a área dos caracteres.
Cada elemento vira um modelo (PNG) com sua posição na captura de calibração.

Detecção:
  1. procura a âncora na região central, em várias escalas (a janela pode
     mudar de tamanho/resolução) — nada de coordenadas absolutas;
  2. cada outro sinal é procurado só onde deveria estar em relação à
     âncora (mesma escala), com tolerância de posição;
  3. detectado = âncora + sinais suficientes (min_signals) acima do limiar.
Um botão "Confirm" solto ou uma janela parecida não basta: os elementos
precisam aparecer juntos e na disposição certa.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from ..logging_setup import get_logger
from ..vision.roi import roi_to_px

log = get_logger("captcha")


@dataclass
class SignalHit:
    name: str
    score: float
    box: tuple[int, int, int, int]  # x, y, w, h na captura atual
    ok: bool


@dataclass
class CaptchaMatch:
    found: bool
    calibrated: bool
    scale: float = 1.0
    confidence: float = 0.0
    hits: list[SignalHit] = field(default_factory=list)
    char_box: tuple[int, int, int, int] | None = None
    detail: str = ""


def _gray(img: np.ndarray) -> np.ndarray:
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    # suavizar torna a comparação tolerante a mudanças de escala (texto fino redimensionado)
    return cv2.GaussianBlur(g, (5, 5), 0)


def _resize(img: np.ndarray, sc: float) -> np.ndarray:
    return cv2.resize(img, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA if sc < 1 else cv2.INTER_CUBIC)


def _scales(c) -> list[float]:
    lo, hi, st = float(c.get("scale_min", 0.6)), float(c.get("scale_max", 1.6)), float(c.get("scale_step", 0.05))
    out = list(np.round(np.arange(lo, hi + 1e-9, max(0.01, st)), 3))
    return out or [1.0]


def find_best(region: np.ndarray, tpl: np.ndarray, scales) -> tuple[float, float, tuple[int, int], tuple[int, int]]:
    """Busca grossa em meia resolução em todas as escalas; refinamento na resolução
    cheia perto do melhor ponto. Retorna (score, escala, (x, y), (w, h))."""
    half_r = cv2.resize(region, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    cands = []
    for sc in scales:
        t = _resize(tpl, sc * 0.5)
        if t.shape[0] < 4 or t.shape[1] < 4 or t.shape[0] >= half_r.shape[0] or t.shape[1] >= half_r.shape[1]:
            continue
        res = cv2.matchTemplate(half_r, t, cv2.TM_CCOEFF_NORMED)
        _, mx, _, loc = cv2.minMaxLoc(res)
        cands.append((float(mx), float(sc), (loc[0] * 2, loc[1] * 2)))
    if not cands:
        return -1.0, 1.0, (0, 0), (0, 0)
    cands.sort(reverse=True)
    best = (-1.0, 1.0, (0, 0), (0, 0))
    for _mx, sc0, (lx, ly) in cands[:2]:
        for sc in np.round(np.arange(sc0 - 0.04, sc0 + 0.0401, 0.01), 3):
            t = _resize(tpl, sc)
            th, tw = t.shape[:2]
            m = 8
            x1, y1 = max(0, lx - m), max(0, ly - m)
            x2, y2 = min(region.shape[1], lx + tw + m), min(region.shape[0], ly + th + m)
            win = region[y1:y2, x1:x2]
            if win.shape[0] < th or win.shape[1] < tw:
                continue
            res = cv2.matchTemplate(win, t, cv2.TM_CCOEFF_NORMED)
            _, mx, _, loc = cv2.minMaxLoc(res)
            if mx > best[0]:
                best = (float(mx), float(sc), (x1 + loc[0], y1 + loc[1]), (tw, th))
    return best


class CaptchaDetector:
    def __init__(self, cfg, base_dir: str | Path = "."):
        self.cfg = cfg
        self.base = Path(base_dir)
        self.templates: list[tuple[dict, np.ndarray]] = []
        for s in cfg.get("signals", []) or []:
            p = self._path(s["file"])
            img = cv2.imread(str(p))
            if img is None:
                log.warning("modelo do CAPTCHA não encontrado: %s", p)
                continue
            self.templates.append((s, _gray(img)))

    def _path(self, f) -> Path:
        p = Path(f)
        if p.is_absolute():
            return p
        if (self.base / p).exists():
            return self.base / p
        from ..paths import app_base, bundled
        for cand in (app_base() / p, bundled(str(p))):  # pasta do projeto; cópia dentro do executável
            if cand.exists():
                return cand
        return app_base() / p

    @property
    def calibrated(self) -> bool:
        need = max(1, int(self.cfg.get("min_signals", 2)))
        return len(self.templates) >= need and self.cfg.get("char_area") is not None

    def dialog_extent(self) -> tuple[int, int]:
        """Largura/altura ocupadas pelos sinais + área dos caracteres na calibração."""
        boxes = [s["box"] for s, _ in self.templates] + ([self.cfg["char_area"]] if self.cfg.get("char_area") else [])
        if not boxes:
            return 0, 0
        x1 = min(b[0] for b in boxes)
        y1 = min(b[1] for b in boxes)
        x2 = max(b[0] + b[2] for b in boxes)
        y2 = max(b[1] + b[3] for b in boxes)
        return x2 - x1, y2 - y1

    def status(self) -> str:
        if not self.cfg.get("enabled", True):
            return "detecção de CAPTCHA DESLIGADA"
        if not self.calibrated:
            return (f"CAPTCHA NÃO CALIBRADO ({len(self.templates)} sinal(is), área dos caracteres "
                    f"{'definida' if self.cfg.get('char_area') else 'não definida'}) — o macro não vai pausar sozinho")
        return f"CAPTCHA calibrado: {len(self.templates)} sinais, mínimo {self.cfg.get('min_signals', 2)}"

    def detect(self, frame: np.ndarray) -> CaptchaMatch:
        if not self.calibrated:
            return CaptchaMatch(False, False, detail=self.status())
        c = self.cfg
        thr = float(c.get("match_threshold", 0.78))
        x1, y1, x2, y2 = roi_to_px(c["search_roi"], frame.shape)
        ew, eh = self.dialog_extent()
        smax = float(c.get("scale_max", 1.25)) * 1.3
        if (x2 - x1) < ew * smax or (y2 - y1) < eh * smax:
            # região pequena demais para conter o diálogo (imagem recortada ou janela pequena): imagem inteira
            x1, y1, x2, y2 = 0, 0, frame.shape[1], frame.shape[0]
        region = _gray(frame[y1:y2, x1:x2])
        (anchor_cfg, anchor_tpl), others = self.templates[0], self.templates[1:]

        best = find_best(region, anchor_tpl, _scales(c))
        score, scale, loc, size = best
        ax, ay = loc[0] + x1, loc[1] + y1
        hits = [SignalHit(anchor_cfg["name"], max(0.0, score), (ax, ay, size[0], size[1]), score >= thr)]
        if score < thr:
            return CaptchaMatch(False, True, scale, max(0.0, score), hits,
                                detail=f"âncora '{anchor_cfg['name']}' não encontrada (melhor {score:.2f} < {thr:.2f})")

        abx, aby = anchor_cfg["box"][0], anchor_cfg["box"][1]
        tol = int(c.get("position_tolerance_px", 14) * max(1.0, scale))
        for s_cfg, tpl in others:
            ex = ax + int(round((s_cfg["box"][0] - abx) * scale))
            ey = ay + int(round((s_cfg["box"][1] - aby) * scale))
            t = _resize(tpl, scale)
            th, tw = t.shape[:2]
            sx1, sy1 = max(0, ex - tol), max(0, ey - tol)
            sx2, sy2 = min(frame.shape[1], ex + tw + tol), min(frame.shape[0], ey + th + tol)
            win = _gray(frame[sy1:sy2, sx1:sx2])
            if win.shape[0] < th or win.shape[1] < tw:
                hits.append(SignalHit(s_cfg["name"], 0.0, (ex, ey, tw, th), False))
                continue
            res = cv2.matchTemplate(win, t, cv2.TM_CCOEFF_NORMED)
            _, mx, _, l2 = cv2.minMaxLoc(res)
            hits.append(SignalHit(s_cfg["name"], float(mx), (sx1 + l2[0], sy1 + l2[1], tw, th), mx >= thr))

        n_ok = sum(h.ok for h in hits)
        need = int(c.get("min_signals", 2))
        found = n_ok >= need
        ca = c["char_area"]
        cx = ax + int(round((ca[0] - abx) * scale))
        cy = ay + int(round((ca[1] - aby) * scale))
        cw, ch = int(round(ca[2] * scale)), int(round(ca[3] * scale))
        # margem de 6% para não cortar caracteres na borda se a escala estimada errar um pouco
        mx, my = int(cw * 0.06), int(ch * 0.06)
        cx, cy, cw, ch = cx - mx, cy - my, cw + 2 * mx, ch + 2 * my
        cx, cy = max(0, cx), max(0, cy)
        cw, ch = min(cw, frame.shape[1] - cx), min(ch, frame.shape[0] - cy)
        conf = float(np.mean([h.score for h in hits]))
        detail = (f"{n_ok}/{len(hits)} sinais (mínimo {need}) · escala {scale:.2f} · "
                  + ", ".join(f"{h.name} {h.score:.2f}" for h in hits))
        return CaptchaMatch(found, True, scale, conf, hits, (cx, cy, cw, ch) if found else None, detail)


def crop_box(frame: np.ndarray, box) -> np.ndarray:
    x, y, w, h = box
    return frame[max(0, y):max(0, y) + max(0, h), max(0, x):max(0, x) + max(0, w)].copy()


def save_signal(frame: np.ndarray, box, name: str, templates_dir: str | Path) -> str:
    """Recorta e salva o modelo de um sinal; devolve o caminho relativo gravado na configuração."""
    d = Path(templates_dir)
    d.mkdir(parents=True, exist_ok=True)
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in name)
    path = d / f"{safe}.png"
    cv2.imwrite(str(path), crop_box(frame, box))
    return str(path).replace("\\", "/")
