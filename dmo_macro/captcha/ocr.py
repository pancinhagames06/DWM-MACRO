"""Leitura do CAPTCHA com ddddocr + pré-processamento OpenCV.

Gera variantes da imagem recortada (escala de cinza, contraste, redução
de ruído, ampliação proporcional, limiarizações), lê cada uma com o
ddddocr e escolhe a leitura mais votada. O resultado é só uma SUGESTÃO
mostrada ao usuário — a resposta no jogo é dada por ele.
"""
from __future__ import annotations

import threading
from collections import Counter
from dataclasses import dataclass, field

import cv2
import numpy as np

from ..logging_setup import get_logger

log = get_logger("ocr")


@dataclass
class OcrResult:
    available: bool
    text: str
    agreement: float                      # fração das variantes que deram a leitura escolhida
    candidates: list[tuple[str, str]] = field(default_factory=list)  # (variante, leitura)
    detail: str = ""
    alternatives: list[tuple[str, float]] = field(default_factory=list)  # outras leituras e seus pesos


def preprocess_variants(bgr: np.ndarray, upscale: float = 3.0) -> list[tuple[str, np.ndarray]]:
    """Variantes de pré-processamento (todas em escala de cinza, 1 canal)."""
    if bgr is None or bgr.size == 0:
        return []
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if bgr.ndim == 3 else bgr.copy()
    h, w = gray.shape[:2]
    s = max(1.0, float(upscale))
    big = cv2.resize(gray, (int(w * s), int(h * s)), interpolation=cv2.INTER_CUBIC)   # redimensionamento proporcional
    clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(4, 4)).apply(big)             # ajuste de contraste
    den = cv2.fastNlMeansDenoising(clahe, None, h=12, templateWindowSize=7, searchWindowSize=21)  # ruído
    med = cv2.medianBlur(den, 3)
    _, otsu = cv2.threshold(med, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)          # limiarização
    if (otsu > 0).mean() < 0.5:  # texto deve ficar escuro sobre fundo claro
        otsu = 255 - otsu
    adap = cv2.adaptiveThreshold(med, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 51, 15)
    opened = cv2.morphologyEx(255 - otsu, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))   # remove riscos finos
    clean = 255 - opened
    nodots = _remove_small(otsu, min_area=int(0.0025 * otsu.size))                     # remove pontos de ruído
    med5 = cv2.medianBlur(big, 5)
    _, med_otsu = cv2.threshold(med5, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    if (med_otsu > 0).mean() < 0.5:
        med_otsu = 255 - med_otsu
    med_otsu = _remove_small(med_otsu, min_area=int(0.0025 * med_otsu.size))
    out = [("original", gray), ("ampliada", big), ("contraste", clahe), ("sem_ruido", den),
           ("otsu", otsu), ("adaptativa", adap), ("otsu_limpa", clean), ("sem_pontos", nodots),
           ("mediana_sem_pontos", med_otsu)]
    if bgr.ndim == 3:
        out += [("sem_linhas", remove_lines(bgr, s, close_k=5, open_k=9)),
                ("sem_linhas_cheia", remove_lines(bgr, s, close_k=7, open_k=9))]
    return out


# Peso de cada variante na votação: as que removem riscos/pontos valem mais, porque riscos
# cruzando letras viram outros caracteres (ex.: o risco sobre o "I" vira "t").
VARIANT_WEIGHTS = {"sem_linhas": 3.0, "sem_linhas_cheia": 3.0, "sem_pontos": 2.0, "mediana_sem_pontos": 2.0}


def remove_lines(bgr: np.ndarray, upscale: float = 3.0, close_k: int = 5, open_k: int = 9) -> np.ndarray:
    """Remove riscos finos e pontos mantendo as letras (traços mais grossos):
    1) apaga pixels magenta (cor dos riscos ondulados, que as letras não usam);
    2) amplia; 3) fechamento preenche a textura listrada das letras;
    4) abertura remove o que for mais fino que um traço de letra (riscos de ~2 px, pontos);
    5) descarta componentes pequenos. Resultado: texto preto em fundo branco."""
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    ink = bgr.min(axis=2) < 200
    magenta = (hsv[..., 0] >= 140) & (hsv[..., 0] <= 175) & (hsv[..., 1] > 150) & (hsv[..., 2] > 180)
    m = ((ink & ~magenta) * 255).astype(np.uint8)
    s = max(1.0, float(upscale))
    m = cv2.resize(m, None, fx=s, fy=s, interpolation=cv2.INTER_NEAREST)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (close_k, close_k)))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (open_k, open_k)))
    n, lab, st, _ = cv2.connectedComponentsWithStats(m)
    keep = np.zeros(n, bool)
    keep[1:] = st[1:, cv2.CC_STAT_AREA] >= 0.004 * m.size
    return np.where(keep[lab], 0, 255).astype(np.uint8)


def _remove_small(binary: np.ndarray, min_area: int) -> np.ndarray:
    """Texto escuro (0) em fundo claro (255): apaga componentes escuros pequenos (pontos)."""
    inv = (binary == 0).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(inv, connectivity=8)
    keep = np.zeros(n, bool)
    keep[1:] = st[1:, cv2.CC_STAT_AREA] >= max(1, min_area)
    out = np.full_like(binary, 255)
    out[keep[lab]] = 0
    return out


def _png(img: np.ndarray) -> bytes:
    ok, buf = cv2.imencode(".png", img)
    return buf.tobytes() if ok else b""


class OcrEngine:
    """Envoltório preguiçoso do ddddocr (carrega o modelo na primeira leitura)."""

    def __init__(self, charset: str = "", upscale: float = 3.0, engine=None, beta: bool = False):
        self.charset = charset
        self.beta = beta
        self.upscale = upscale
        self._engine = engine          # injeção para testes
        self._lock = threading.Lock()
        self._error = ""
        self._ranges_ok = False

    def available(self) -> bool:
        return self._load() is not None

    @property
    def error(self) -> str:
        return self._error

    def _load(self):
        with self._lock:
            if self._engine is not None:
                return self._engine
            if self._error:
                return None
            try:
                import ddddocr  # noqa: WPS433
                kw = {"beta": True} if self.beta else {}
                try:
                    eng = ddddocr.DdddOcr(show_ad=False, **kw)
                except TypeError:
                    eng = ddddocr.DdddOcr(**kw)
                if self.charset and hasattr(eng, "set_ranges"):
                    try:
                        eng.set_ranges(self.charset)  # restringe o alfabeto (inclui % $ @ se o modelo souber)
                        self._ranges_ok = True
                    except Exception as exc:  # versões antigas
                        log.info("ddddocr sem set_ranges utilizável (%s); filtrando depois", exc)
                self._engine = eng
                log.info("ddddocr carregado")
                return eng
            except Exception as exc:
                self._error = f"ddddocr indisponível: {exc}"
                log.warning(self._error)
                return None

    def _classify(self, eng, img: np.ndarray) -> str:
        data = _png(img)
        try:
            if self._ranges_ok:
                r = eng.classification(data, probability=True)
                if isinstance(r, dict) and "charsets" in r and "probability" in r:
                    cs = r["charsets"]
                    return "".join(cs[int(np.argmax(p))] for p in r["probability"])
            return str(eng.classification(data))
        except Exception as exc:
            log.debug("falha do OCR numa variante: %s", exc)
            return ""

    @property
    def uppercase_only(self) -> bool:
        return bool(self.charset) and not any(ch.islower() for ch in self.charset)

    def _filter(self, text: str) -> str:
        t = "".join(ch for ch in str(text).strip() if not ch.isspace())
        if self.uppercase_only:
            t = t.upper()  # o CAPTCHA só tem maiúsculas: "ctrnfb" → "CTRNFB"
        if self.charset:
            t = "".join(ch for ch in t if ch in self.charset)
        return t

    def read(self, bgr: np.ndarray) -> OcrResult:
        eng = self._load()
        if eng is None:
            return OcrResult(False, "", 0.0, [], self._error or "ddddocr indisponível")
        cands = []
        for name, img in preprocess_variants(bgr, self.upscale):
            cands.append((name, self._filter(self._classify(eng, img))))
        votes: Counter = Counter()
        for name, t in cands:
            if t:
                votes[t] += VARIANT_WEIGHTS.get(name, 1.0)
        if not votes:
            return OcrResult(True, "", 0.0, cands, "OCR não reconheceu nenhum caractere — responda lendo a imagem")
        total = sum(VARIANT_WEIGHTS.get(n, 1.0) for n, _ in cands)
        ranked = sorted(votes.items(), key=lambda kv: (kv[1], len(kv[0])), reverse=True)
        by_name = dict(cands)
        clean = [by_name.get("sem_linhas", ""), by_name.get("sem_linhas_cheia", "")]
        if clean[0] and clean[0] == clean[1]:
            # As variantes sem riscos concordam: elas têm prioridade. Riscos cruzando letras fazem as
            # outras variantes errarem juntas (ex.: risco sobre o "I" → "t" em todas).
            text = clean[0]
            ranked = [(text, votes[text])] + [kv for kv in ranked if kv[0] != text]
            agree = votes[text] / total
            n = sum(1 for _, t in cands if t == text)
            detail = f"variantes sem riscos concordam ({n}/{len(cands)} no total)"
            alts = [(t, round(v / total, 2)) for t, v in ranked[1:4]]
            return OcrResult(True, text, agree, cands, detail, alts)
        text, w = ranked[0]
        agree = w / total
        n = sum(1 for _, t in cands if t == text)
        detail = f"{n}/{len(cands)} variantes concordam (peso {agree:.0%})"
        if agree < 0.4:
            detail += " — leitura INCERTA, confira com atenção"
        alts = [(t, round(v / total, 2)) for t, v in ranked[1:4]]
        return OcrResult(True, text, agree, cands, detail, alts)
