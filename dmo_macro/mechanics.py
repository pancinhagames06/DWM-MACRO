"""Mecânicas de chefe (ex.: Stadium [Vikaralamon] (Solo)).

- A "bolinha" verde-limão sob o Digimon é a referência: se ela está dentro de um círculo de perigo,
  o Digimon toma dano.
- Círculos de perigo (anel de fogo laranja, runas azuis; o disco vermelho é buff e fica desligado): o macro desvia com W A S D,
  andando para longe do centro do círculo até a bolinha sair dele.
- Fase dos 10%: o chefe cria círculos verdes. O macro para de bater, entra em cada um e espera
  ele sumir; quando não há mais círculo verde, volta a bater.

Os perigos são medidos pela cor em volta da bolinha (perfis HSV ajustáveis no config); os círculos verdes
da fase final têm o contorno ajustado a uma elipse (o chão é visto em perspectiva).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import cv2
import numpy as np

# perfis padrão medidos nas gravações de 19 e 20/12 (HSV do OpenCV: H 0–179).
# Os ataques do Vikaralamon são grandes e quase sempre centrados no chefe/Digimon, então em vez de achar o
# contorno de cada círculo o macro mede quanto da área em volta da bolinha está coberta pela cor do ataque:
#  - "cobre": fração de pixels num disco em volta da bolinha (runas azuis, fumaça preta)
#  - "cerca": o fogo laranja aparece em volta, em vários lados (setores) de um anel ao redor da bolinha;
#    o fogo da própria habilidade e a juba do chefe ficam só de um lado
# Medido: runas 32–38% (calmo ≤ 3%), fumaça 86–99% (calmo ≤ 0,5%).
# "escape": distância do clique para sair (fração da largura da tela), um pouco além da borda do ataque.
DEFAULT_HAZARDS = [
    # o disco vermelho embaixo do Digimon é um buff do próprio jogador (não é perigo): fica desligado
    {"name": "Disco vermelho", "enabled": False, "mode": "cobre", "radius": 0.08, "min_pct": 25.0,
     "ranges": [[0, 145, 125, 8, 255, 255], [172, 145, 125, 179, 255, 255]]},
    # pontuação do fogo = setores × 10 + % de laranja no anel de fora. Medido: ataques 66–75; ataque normal
    # do chefe, juba e a habilidade do próprio Digimon ≤ 41
    {"name": "Anel de fogo laranja", "enabled": True, "mode": "cerca", "radius": 0.10, "radius_out": 0.18,
     "sector_pct": 3.0, "min_score": 55.0, "outer_radius": 0.28, "escape": 0.16, "fill": "ellipse",
     # o cilindro de fogo fica ~2–3 s em volta do chefe e só então explode: voltar a bater antes disso leva o
     # Digimon de volta para dentro dele (caixa-preta 23/12 12:53:33 — saiu, voltou com 1 s e tomou 65%→34%)
     "hold_s": 3.2,
     "ranges": [[8, 120, 150, 24, 255, 255]]},
    {"name": "Runas azuis", "enabled": True, "mode": "cobre", "radius": 0.10, "min_pct": 12.0, "escape": 0.14,
     "edge_gap": 0.07,                       # as runas têm linhas finas com espaço entre elas
     "global_pct": 4.0,                      # runas na arena (calmo ≤ 2,3%, ataque 12–41%): não volta a bater
     "early_min_pct": 4.0, "early_global_pct": 3.5,   # sai já no começo (debuff de +50% de dano)
     "confirm": 1,                           # runas não piscam: desvia na 1ª olhada
     "hold_s": 3.5,                          # do 1º sinal até a execução (~2 s) e um pouco mais: não bate
     # para escolher onde parar, conta também as runas ainda fracas (senão para dentro de uma delas)
     "safe_ranges": [[78, 25, 120, 102, 170, 255]],
     "ranges": [[78, 35, 170, 100, 160, 255]]},
    {"name": "Fumaça preta", "enabled": True, "mode": "cobre", "radius": 0.08, "min_pct": 40.0, "escape": 0.16,
     "global_pct": 40.0, "fill": "hull",
     "ranges": [[0, 0, 0, 179, 255, 40]]},
    # anel laranja pequeno no chão em volta do Digimon: aviso do sopro de fogo do chefe (a explosão vem ~1 s
    # depois). A marca do buff VA (F6) é parecida: logo depois do F6 ela é apagada em vez de desviada.
    {"name": "Alvo laranja", "enabled": True, "mode": "anel", "min_axis": 0.035, "max_axis": 0.11,
     "min_cover": 55.0, "escape": 0.10, "fill": "ellipse", "reach": 0.15, "hold_s": 2.5,
     "ranges": [[7, 140, 200, 22, 255, 255]]},
]
# Câmera livre (vista do alto): o fogo e a fumaça preta saem em volta do CHEFE e o Digimon fica colado nele.
# Mede a cor num anel em volta do chefe (raios em múltiplos do raio da juba) e foge para fora do anel.
DEFAULT_BOSS_HAZARDS = [
    {"name": "Anel de fogo laranja", "ranges": [[5, 140, 55, 25, 255, 255]], "r_in": 1.6, "r_out": 3.0,
     "sector_pct": 6.0, "min_sectors": 5, "min_mean": 5.0, "escape_r": 3.5, "hold_s": 3.2, "confirm": 1},
    {"name": "Fumaça preta", "ranges": [[0, 0, 0, 180, 255, 45]], "r_in": 1.2, "r_out": 2.8,
     "sector_pct": 25.0, "min_sectors": 5, "min_mean": 15.0, "escape_r": 3.3, "hold_s": 3.0, "confirm": 1},
]
DEFAULT_BOSS = [[21, 140, 100, 34, 255, 235]]      # juba amarela do Vikaralamon (grama: H 40–50)
DEFAULT_MARKER = [[28, 135, 145, 45, 255, 255]]       # hexágono verde-limão sob o Digimon
DEFAULT_GREEN = [[45, 95, 140, 58, 200, 255]]         # círculo verde da fase final (mais verde que a marca)


@dataclass
class Zone:
    kind: str
    center: tuple[float, float]
    axes: tuple[float, float]       # semi-eixos (px)
    angle: float
    inside: float                   # <1 = a bolinha está dentro (distância normalizada)
    score: float = 0.0              # perigos: quanto da área em volta está coberta (maior = pior)
    escape: float = 0.0             # perigos: distância (px) para clicar e sair dele
    profile: dict | None = None     # perigos: o perfil de cor que achou
    target: tuple[int, int] | None = None   # ponto pronto para clicar (ataques em volta do chefe)

    def contains(self, p, margin: float = 0.0) -> bool:
        return self.norm_dist(p) < 1.0 + margin

    def norm_dist(self, p) -> float:
        a = math.radians(self.angle)
        dx, dy = p[0] - self.center[0], p[1] - self.center[1]
        x = dx * math.cos(a) + dy * math.sin(a)
        y = -dx * math.sin(a) + dy * math.cos(a)
        ax, ay = max(self.axes[0], 1e-3), max(self.axes[1], 1e-3)
        return math.hypot(x / ax, y / ay)


@dataclass
class MechView:
    marker: tuple[int, int] | None
    found: bool = True                                     # False = posição estimada (bolinha escondida)
    dangers: list[Zone] = field(default_factory=list)     # zonas de perigo que contêm a bolinha
    greens: list[Zone] = field(default_factory=list)      # círculos verdes visíveis
    green_cover: float = 0.0                              # fração verde no anel logo abaixo/ao lado da bolinha
    detail: str = ""


def _fill_hulls(m: np.ndarray, min_area: float) -> np.ndarray:
    out = m.copy()
    cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for c in cnts:
        if cv2.contourArea(c) >= min_area:
            cv2.fillPoly(out, [cv2.convexHull(c)], 255)
    return out


def _mask(hsv: np.ndarray, ranges) -> np.ndarray:
    m = np.zeros(hsv.shape[:2], np.uint8)
    for r in ranges:
        lo, hi = np.array(r[:3], np.uint8), np.array(r[3:], np.uint8)
        m |= cv2.inRange(hsv, lo, hi)
    return m


class MechanicsDetector:
    def __init__(self, cfg):
        self.cfg = cfg or {}
        self.last_marker: tuple[int, int] | None = None
        self.misses = 0
        # câmera livre (Free Roam): a câmera fica parada no alto e o Digimon anda pela tela toda — a bolinha
        # é procurada em qualquer lugar e, se sumir embaixo do Digimon, o nome dele (texto verde-água) serve
        self.free_roam = False
        # escala do desenho na tela (1 = câmera normal, perto). Câmera livre no alto: tudo fica menor —
        # medida pelo tamanho do chefe (estimate_scale) e usada em todos os tamanhos/raios
        self.scale = 1.0
        self._scale_hist: list[float] = []

    # ------------------------------------------------------------ áreas
    def _play_roi(self, shape) -> tuple[int, int, int, int]:
        H, W = shape[:2]
        r = self.cfg.get("play_roi", [0.05, 0.16, 0.82, 0.80])   # sem HUD, chat, barra de atalhos e missões
        return int(r[0] * W), int(r[1] * H), int(r[2] * W), int(r[3] * H)

    # ------------------------------------------------------------ bolinha do Digimon
    def find_marker(self, frame: np.ndarray, hsv: np.ndarray | None = None) -> tuple[int, int] | None:
        H, W = frame.shape[:2]
        x1, y1, x2, y2 = self._play_roi(frame.shape)
        hsv = cv2.cvtColor(frame[y1:y2, x1:x2], cv2.COLOR_BGR2HSV) if hsv is None else hsv[y1:y2, x1:x2]
        m = _mask(hsv, self.cfg.get("marker_ranges") or DEFAULT_MARKER)
        H, W = frame.shape[:2]
        for ex in self.cfg.get("exclude") or [[0.0, 0.66, 0.22, 1.0]]:   # chat (linhas verde-limão)
            ex1, ey1 = int(ex[0] * W) - x1, int(ex[1] * H) - y1
            ex2, ey2 = int(ex[2] * W) - x1, int(ex[3] * H) - y1
            m[max(0, ey1):max(0, ey2), max(0, ex1):max(0, ex2)] = 0
        # o contorno do hexágono é fino e muitas vezes cortado pelo Digimon: junta os pedaços e aceita
        # um contorno aberto, desde que o meio esteja vazio (luva/fita/texto verde não têm esse formato)
        Wg = W * self.scale
        k = max(3, int(W / 480) | 1)
        m = cv2.dilate(m, np.ones((k, k), np.uint8))
        n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
        # a bolinha encolhe menos que o resto quando a câmera sobe: só o limite de baixo acompanha a escala
        lo, hi = float(self.cfg.get("marker_min_frac", 0.012)) * Wg, float(self.cfg.get("marker_max_frac", 0.035)) * W
        best, best_score = None, 1e18
        fb = self.cfg.get("fallback_point") or [0.5, 0.64]
        home = (fb[0] * W, fb[1] * H)
        ref = self.last_marker or home
        far = float(self.cfg.get("max_dist_frac", 0.13)) * W     # o Digimon fica perto do Tamer (centro da tela)
        for i in range(1, n):
            x, y, w, h = st[i, :4]
            if not (lo <= w <= hi and 0.42 * w <= h <= 0.95 * w):
                continue
            box = lab[y:y + h, x:x + w] == i
            fill = box.mean()
            if fill > 0.7 or box.sum() < 1.2 * w:
                continue
            cy0, cy1, cx0, cx1 = int(h * 0.3), max(int(h * 0.3) + 1, int(h * 0.7)), int(w * 0.3), max(int(w * 0.3) + 1, int(w * 0.7))
            if box[cy0:cy1, cx0:cx1].mean() > 0.12:      # meio cheio: não é o contorno
                continue
            # o contorno tem que cobrir os dois lados (esquerda e direita) — um traço ou arco solto não serve
            if box[:, : max(1, w // 4)].sum() == 0 or box[:, -max(1, w // 4):].sum() == 0:
                continue
            cx, cy = x + w / 2 + x1, y + h / 2 + y1
            if not self.free_roam and math.hypot(cx - home[0], cy - home[1]) > far:
                continue
            score = (cx - ref[0]) ** 2 + (cy - ref[1]) ** 2
            if score < best_score:
                best, best_score = (int(cx), int(cy)), score
        if best is not None:
            self.last_marker = best
        return best

    # ------------------------------------------------------------ zonas
    def _zones(self, hsv: np.ndarray, ranges, kind: str, origin, min_axis: float, exclude=None,
               solid: float = 0.0, close: int | None = None) -> list[Zone]:
        m = _mask(hsv, ranges)
        if exclude is not None:
            m[exclude > 0] = 0
        k = max(3, int(close or self.cfg.get("close_px", 9)))
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
        cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        out = []
        min_area = float(self.cfg.get("min_area_px", 250))
        for c in cnts:
            if len(c) < 12 or cv2.contourArea(c) < min_area and cv2.arcLength(c, True) < 4 * min_axis:
                continue
            try:
                (cx, cy), (a, b), ang = cv2.fitEllipse(c)
            except cv2.error:
                continue
            a, b = a / 2, b / 2
            if max(a, b) < min_axis or min(a, b) < 0.25 * min_axis:
                continue
            if max(a, b) > 6 * min_axis * 4:      # ajuste degenerado
                continue
            if solid > 0:                         # disco cheio: a mancha ocupa boa parte da elipse
                if min(a, b) < 0.5 * min_axis or min(a, b) < 0.45 * max(a, b) or \
                        cv2.contourArea(c) / (math.pi * a * b) < solid:
                    continue
            out.append(Zone(kind, (cx + origin[0], cy + origin[1]), (a, b), ang, 9.0))
        return out

    def global_pct(self, frame: np.ndarray, hz) -> float:
        """% da área de jogo com a cor do perfil (para saber se o ataque ainda está na arena)."""
        H, W = frame.shape[:2]
        x1, y1, x2, y2 = self._play_roi(frame.shape)
        y1 = max(y1, int(0.3 * H))                # sem a arquibancada (azul) lá em cima
        hsv = cv2.cvtColor(frame[y1:y2:2, x1:x2:2], cv2.COLOR_BGR2HSV)
        return float((_mask(hsv, hz["ranges"]) > 0).mean() * 100)

    def safe_point(self, frame: np.ndarray, marker, dangers, cfg=None) -> tuple[int, int] | None:
        """Ponto livre mais perto da bolinha: junta as cores dos ataques que estão na tela, fecha os desenhos
        (runas e anéis têm linhas com buracos) em manchas cheias, afasta da borda e procura o pixel livre
        mais próximo (no chão: a distância vertical vale mais, a câmera é inclinada). Evita ir para cima
        (para o chefe), o HUD, o chat e a barra de atalhos."""
        cfg = cfg or {}
        H, W = frame.shape[:2]
        x1, y1, x2, y2 = self._play_roi(frame.shape)
        y1 = max(y1, int(float(cfg.get("floor_top", 0.28)) * H))
        sc = 0.5
        sub = cv2.resize(frame[y1:y2, x1:x2], None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA)
        hsv = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)
        m = np.zeros(hsv.shape[:2], np.uint8)
        k = max(3, int(float(cfg.get("fill_frac", 0.035)) * W * self.scale * sc) | 1)
        kern = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
        mxy = ((marker[0] - x1) * sc, (marker[1] - y1) * sc)
        for z in dangers:
            hz = z.profile
            if not hz:
                continue
            pm = cv2.morphologyEx(_mask(hsv, hz.get("safe_ranges") or hz["ranges"]), cv2.MORPH_CLOSE, kern)
            pm = cv2.morphologyEx(pm, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))   # tira faíscas soltas
            fill = hz.get("fill", "hull" if hz.get("mode") != "cobre" else "close")
            if fill == "ellipse":
                # anéis concêntricos em volta do Digimon (partes escondidas atrás dele e do chefe): o perigo é a
                # elipse inteira que passa pelos arcos visíveis
                ys, xs = np.nonzero(pm)
                near = np.hypot(xs - mxy[0], (ys - mxy[1]) / 0.6) < float(hz.get("reach", 0.3)) * W * self.scale * sc
                pts = np.column_stack([xs[near], ys[near]]).astype(np.int32)
                if len(pts) >= 20:
                    hull = cv2.convexHull(pts)
                    cv2.fillPoly(pm, [hull], 255)
                    if len(hull) >= 5:
                        (cx, cy), (aw, ah), ang = cv2.fitEllipse(hull)
                        cv2.ellipse(pm, ((cx, cy), (aw * 1.05, ah * 1.05), ang), 255, -1)
            elif fill == "hull":
                pm = _fill_hulls(pm, min_area=float(cfg.get("hull_min_frac", 0.0004)) * pm.size)
            m |= pm
        # o corpo do chefe (juba amarela) não é lugar livre: o ataque continua embaixo dele e clicar nele
        # seleciona o chefe em vez de andar
        boss = _mask(hsv, cfg.get("boss_ranges") or DEFAULT_BOSS)
        boss = cv2.morphologyEx(boss, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        boss = _fill_hulls(boss, min_area=0.01 * boss.size)
        nb, _, bst, bcen = cv2.connectedComponentsWithStats(boss, 8)
        boss_c = None
        if nb > 1:
            j = 1 + int(np.argmax(bst[1:, cv2.CC_STAT_AREA]))
            if bst[j, cv2.CC_STAT_AREA] >= 0.01 * boss.size:
                boss_c = bcen[j]
        kb = max(3, int(float(cfg.get("boss_pad_frac", 0.04)) * W * self.scale * sc) | 1)
        m |= cv2.dilate(boss, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kb, kb)))
        free = (m == 0).astype(np.uint8)
        free[:2, :], free[-2:, :], free[:, :2], free[:, -2:] = 0, 0, 0, 0
        clear = cv2.distanceTransform(free, cv2.DIST_L2, 5)
        need = float(cfg.get("safe_clear_frac", 0.025)) * W * self.scale * sc
        ys, xs = np.nonzero(clear >= need)
        if len(xs) == 0:
            return None
        mx, my = (marker[0] - x1) * sc, (marker[1] - y1) * sc
        dx, dy = xs - mx, (ys - my) / float(cfg.get("escape_aspect", 0.75))
        cost = np.hypot(dx, dy) * np.where(dy < 0, float(cfg.get("up_penalty", 1.3)), 1.0)
        if boss_c is not None:
            # nunca na direção do chefe (até 60° dela): o ataque está em volta dele e a cara/cauda dele
            # não aparecem na máscara da juba
            bx, by = boss_c[0] - mx, (boss_c[1] - my) / float(cfg.get("escape_aspect", 0.75))
            bn = math.hypot(bx, by)
            if bn > 1:
                cosang = (dx * bx + dy * by) / (np.hypot(dx, dy) * bn + 1e-6)
                cost = np.where(cosang > 0.5, cost + 1e6, cost)
        # perto demais = ainda dentro do desenho do ataque (o ponto livre pode ser um buraco entre linhas)
        cost = np.where(np.hypot(dx, dy) < float(cfg.get("min_escape_frac", 0.05)) * W * self.scale * sc, cost + 1e6, cost)
        i = int(np.argmin(cost))
        if cost[i] >= 1e6:
            return None
        return int(xs[i] / sc + x1), int(ys[i] / sc + y1)

    def hazards(self) -> list:
        off = set(self.cfg.get("disabled_hazards") or [])
        return [h for h in (self.cfg.get("hazards") or DEFAULT_HAZARDS)
                if h.get("enabled", True) and h["name"] not in off]

    marks_active = False      # o macro acabou de apertar o buff que deixa marca no chão (F6)

    def buff_marks(self, frame: np.ndarray, near) -> list:
        """Marca do buff VA no chão perto da bolinha (só logo depois do F6), para não confundir com ataque."""
        out = []
        if not self.marks_active:
            return out
        for h in (self.cfg.get("hazards") or DEFAULT_HAZARDS):
            if h.get("mode") == "anel" and self.cfg.get("ignore_buff_marks", True):
                z = self.find_ring(frame, h, near)
                if z is not None:
                    out.append(z)
        return out

    def _ring(self, shape, c, r1: float, r2: float, W: int) -> np.ndarray:
        """Máscara elíptica (o chão em perspectiva: altura 60% da largura) entre r1 e r2 (frações da largura)."""
        m = np.zeros(shape[:2], np.uint8)
        cv2.ellipse(m, c, (int(r2 * W), int(r2 * W * 0.6)), 0, 0, 360, 255, -1)
        if r1 > 0:
            cv2.ellipse(m, c, (int(r1 * W), int(r1 * W * 0.6)), 0, 0, 360, 0, -1)
        H = shape[0]
        x1, y1, x2, y2 = self._play_roi(shape)
        m[:y1], m[y2:], m[:, :x1], m[:, x2:] = 0, 0, 0, 0     # sem HUD/chat/atalhos
        return m

    def hazard_at(self, frame: np.ndarray, marker, hz) -> "Zone | None":
        """Mede um perfil de perigo em volta da bolinha. Retorna a zona (centro = onde está a cor) ou None."""
        H, W = frame.shape[:2]
        mode = hz.get("mode", "cobre")
        r = float(hz.get("radius", 0.10))
        r_out = float(hz.get("outer_radius", 0) or 0) if mode == "cerca" else 0.0
        big = max(r, float(hz.get("radius_out", r)), r_out)
        Wg = W * self.scale
        # recorta só o necessário (rápido)
        R, Ry = int(big * Wg) + 2, int(big * Wg * 0.6) + 2
        x1, y1 = max(0, marker[0] - R), max(0, marker[1] - Ry)
        x2, y2 = min(W, marker[0] + R), min(H, marker[1] + Ry)
        if x2 <= x1 or y2 <= y1:
            return None
        sub = frame[y1:y2, x1:x2]
        hsv = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)
        cm = _mask(hsv, hz["ranges"]) > 0
        for mk in getattr(self, "_marks", []):        # apaga a marca do buff VA antes de medir
            em = np.zeros(cm.shape, np.uint8)
            cv2.ellipse(em, (int(mk.center[0] - x1), int(mk.center[1] - y1)),
                        (int(mk.axes[0] * 1.2), int(mk.axes[1] * 1.2)), mk.angle, 0, 360, 255, -1)
            cm[em > 0] = False
        full_shape = (H, W)
        c = (marker[0], marker[1])

        def region(r1, r2):
            m = self._ring(full_shape, c, r1, r2, Wg)[y1:y2, x1:x2]
            return m > 0

        if mode == "cerca":
            reg = region(r, float(hz.get("radius_out", 0.18)))
            ys, xs = np.nonzero(reg)
            if len(xs) == 0:
                return None
            ang = ((np.degrees(np.arctan2(ys + y1 - c[1], xs + x1 - c[0])) + 360) % 360 // 45).astype(int)
            hit = cm[ys, xs]
            sec = 0
            for q in range(8):
                sel = ang == q
                if sel.any() and hit[sel].mean() * 100 > float(hz.get("sector_pct", 3.0)):
                    sec += 1
            outer = 0.0
            if r_out > 0:
                oreg = region(float(hz.get("radius_out", 0.18)), r_out)
                outer = float(cm[oreg].mean() * 100) if oreg.any() else 0.0
            score = sec * 10 + outer
            if "min_score" in hz:
                if score < float(hz["min_score"]):
                    return None
            elif sec < int(hz.get("min_sectors", 5)) and outer < float(hz.get("outer_pct", 9.0)):
                return None
            sel = cm
        else:
            reg = region(0, r)
            if not reg.any():
                return None
            pct = float(cm[reg].mean() * 100)
            if pct < float(hz.get("min_pct", 10.0)):
                # aviso antecipado: o ataque acabou de aparecer na arena inteira (runas surgem todas juntas,
                # ainda fracas) e já há um pouco dele embaixo do Digimon → sai antes de ele ficar forte
                early = float(hz.get("early_min_pct", 0) or 0)
                if not (early and pct >= early and self.global_pct(frame, hz) >= float(hz.get("early_global_pct", 3.0))):
                    return None
            score = pct
            sel = cm & region(0, big * 1.6 if big < 0.2 else big)
        ys, xs = np.nonzero(sel)
        if len(xs):
            center = (float(xs.mean() + x1), float(ys.mean() + y1))
        else:
            center = (float(c[0]), float(c[1]))
        z = Zone(hz["name"], center, (big * Wg, big * Wg * 0.6), 0.0, 0.0, score)
        z.escape = float(hz.get("escape", big)) * Wg
        z.profile = hz
        return z

    def edge_along(self, frame: np.ndarray, marker, vec, hz, reach: float = 0.35) -> float | None:
        """Distância (px na tela) da bolinha até a borda do ataque na direção 'vec': o último pixel com a cor
        do ataque nesse raio, aceitando falhas curtas (o desenho do círculo tem buracos)."""
        H, W = frame.shape[:2]
        n = math.hypot(*vec)
        if n < 1e-6:
            return None
        ux, uy = vec[0] / n, vec[1] / n
        Wg = W * self.scale
        R = int(reach * Wg)
        x1, y1 = max(0, marker[0] - R), max(0, marker[1] - R)
        x2, y2 = min(W, marker[0] + R), min(H, marker[1] + R)
        hsv = cv2.cvtColor(frame[y1:y2, x1:x2], cv2.COLOR_BGR2HSV)
        cm = cv2.dilate(_mask(hsv, hz["ranges"]), np.ones((5, 5), np.uint8)) > 0
        gap_max = float(hz.get("edge_gap", 0.035)) * Wg
        last, gap, d = None, 0.0, 0.0
        step = max(2.0, Wg / 600)
        while d < R:
            x, y = int(marker[0] + ux * d) - x1, int(marker[1] + uy * d) - y1
            if not (0 <= x < cm.shape[1] and 0 <= y < cm.shape[0]):
                break
            if cm[y, x]:
                last, gap = d, 0.0
            else:
                gap += step
                if last is not None and gap > gap_max:
                    break
            d += step
        return last

    def find_ring(self, frame: np.ndarray, hz, near) -> "Zone | None":
        """Anel (elipse) da cor do perfil perto de 'near': o alvo laranja que o chefe marca no Digimon."""
        H, W = frame.shape[:2]
        Wg = W * self.scale
        R = int(float(hz.get("search", 0.2)) * Wg)
        x1, y1 = max(0, near[0] - R), max(0, near[1] - R)
        x2, y2 = min(W, near[0] + R), min(H, near[1] + R)
        hsv = cv2.cvtColor(frame[y1:y2, x1:x2], cv2.COLOR_BGR2HSV)
        m = cv2.dilate(_mask(hsv, hz["ranges"]), np.ones((3, 3), np.uint8))
        cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        lo, hi = float(hz.get("min_axis", 0.035)) * Wg, float(hz.get("max_axis", 0.11)) * Wg
        best = None
        for c in cnts:
            if len(c) < 20:
                continue
            try:
                (cx, cy), (aw, ah), ang = cv2.fitEllipse(c)
            except cv2.error:
                continue
            a, b = max(aw, ah) / 2, min(aw, ah) / 2
            if not (lo <= a <= hi and 0.3 <= b / max(a, 1) <= 0.85):
                continue
            # o contorno da elipse tem que estar quase todo pintado (um anel, não uma mancha solta)
            pts = cv2.ellipse2Poly((int(cx), int(cy)), (int(aw / 2), int(ah / 2)), int(ang), 0, 360, 10)
            ok = sum(1 for px, py in pts if 0 <= px < m.shape[1] and 0 <= py < m.shape[0] and m[py, px])
            cover = 100.0 * ok / max(len(pts), 1)
            if cover < float(hz.get("min_cover", 55.0)):
                continue
            ctr = (cx + x1, cy + y1)
            dist = math.hypot(ctr[0] - near[0], ctr[1] - near[1])
            if best is None or dist < best[0]:
                z = Zone(hz["name"], ctr, (aw / 2, ah / 2), ang, 0.0, cover)
                z.escape = float(hz.get("escape", 0.10)) * Wg
                z.profile = hz
                best = (dist, z)
        return best[1] if best else None

    def boss_blob(self, frame: np.ndarray):
        """Centro e raio (px) da juba amarela do chefe, ou None."""
        H, W = frame.shape[:2]
        x1, y1, x2, y2 = self._play_roi(frame.shape)
        sub = frame[y1:y2:2, x1:x2:2]
        m = _mask(cv2.cvtColor(sub, cv2.COLOR_BGR2HSV), self.cfg.get("boss_ranges") or DEFAULT_BOSS)
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        n, _, st, cen = cv2.connectedComponentsWithStats(m, 8)
        if n < 2:
            return None
        i = 1 + int(np.argmax(st[1:, 4]))
        rb = math.sqrt(float(st[i, 4]) * 4.0 / math.pi)
        if rb < 0.012 * W:
            return None
        return (float(cen[i][0] * 2 + x1), float(cen[i][1] * 2 + y1)), rb

    def boss_hazards(self, frame: np.ndarray, marker) -> list:
        """Ataques em volta do chefe (câmera livre): fogo e fumaça preta. Só conta se o Digimon está dentro."""
        bb = self.boss_blob(frame)
        if bb is None:
            return []
        (cx, cy), rb = bb
        H, W = frame.shape[:2]
        sy = float(self.cfg.get("floor_squash", 0.8))       # a câmera ainda é um pouco inclinada
        out = []
        for hz in self.cfg.get("boss_hazards") or DEFAULT_BOSS_HAZARDS:
            if not hz.get("enabled", True) or hz.get("name") in set(self.cfg.get("disabled_hazards") or []):
                continue
            r_out = float(hz.get("r_out", 3.0)) * rb
            dm = math.hypot(marker[0] - cx, (marker[1] - cy) / sy)
            if dm > r_out * 1.05:
                continue                                    # o Digimon já está fora
            R, Ry = int(r_out) + 2, int(r_out * sy) + 2
            x1, y1 = max(0, int(cx) - R), max(0, int(cy) - Ry)
            x2, y2 = min(W, int(cx) + R), min(H, int(cy) + Ry)
            sub = frame[y1:y2:2, x1:x2:2]
            if sub.size == 0:
                continue
            cm = _mask(cv2.cvtColor(sub, cv2.COLOR_BGR2HSV), hz["ranges"]) > 0
            yy, xx = np.mgrid[y1:y2:2, x1:x2:2]
            dx, dy = xx - cx, (yy - cy) / sy
            d = np.hypot(dx, dy)
            reg = (d >= float(hz.get("r_in", 1.6)) * rb) & (d <= r_out)
            ns = 12
            ang = ((np.arctan2(dy, dx) + np.pi) / (2 * np.pi) * ns).astype(int) % ns
            secs, tot = 0, 0.0
            for k in range(ns):
                r = reg & (ang == k)
                n = int(r.sum())
                if not n:
                    continue
                f = 100.0 * np.count_nonzero(cm[r]) / n
                tot += f
                if f >= float(hz.get("sector_pct", 6.0)):
                    secs += 1
            mean = tot / ns
            if secs < int(hz.get("min_sectors", 5)) or mean < float(hz.get("min_mean", 5.0)):
                continue
            # sai em linha reta para longe do chefe, até fora do anel; se cair fora da área de jogo, gira
            ux, uy = marker[0] - cx, (marker[1] - cy) / sy
            n = math.hypot(ux, uy)
            ux, uy = (ux / n, uy / n) if n > 1 else (0.0, 1.0)
            px1, py1, px2, py2 = self._play_roi(frame.shape)
            er = float(hz.get("escape_r", 3.5)) * rb
            target = None
            for rot in (0, 25, -25, 50, -50, 80, -80, 120, -120, 180):
                a = math.radians(rot)
                vx, vy = ux * math.cos(a) - uy * math.sin(a), ux * math.sin(a) + uy * math.cos(a)
                tx, ty = cx + vx * er, cy + vy * er * sy
                if px1 + 10 <= tx <= px2 - 10 and py1 + 10 <= ty <= py2 - 10:
                    target = (int(tx), int(ty))
                    break
            z = Zone(hz["name"], (cx, cy), (r_out, r_out * sy), 0.0, dm / max(r_out, 1.0), secs * 10 + mean)
            z.escape = max(er - dm, 0.05 * W)
            z.profile = dict(hz, mode="chefe")
            z.target = target
            out.append(z)
        return out

    def estimate_scale(self, frame: np.ndarray) -> float:
        """Tamanho do chefe (juba amarela) comparado com a câmera normal → escala de tudo na tela.
        Usa a mediana das últimas medidas (efeitos e a caixa do aviso atrapalham uma ou outra)."""
        H, W = frame.shape[:2]
        x1, y1, x2, y2 = self._play_roi(frame.shape)
        sub = frame[y1:y2:2, x1:x2:2]
        m = _mask(cv2.cvtColor(sub, cv2.COLOR_BGR2HSV), self.cfg.get("boss_ranges") or DEFAULT_BOSS)
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        n, _, st, _ = cv2.connectedComponentsWithStats(m, 8)
        if n >= 2:
            area = float(st[1:, 4].max()) * 4.0
            size = math.sqrt(area) / W
            if size > 0.02:
                ref = float(self.cfg.get("boss_size_ref", 0.185))     # câmera normal (perto)
                self._scale_hist = (self._scale_hist + [max(0.25, min(1.0, size / ref))])[-15:]
                self.scale = float(np.median(self._scale_hist))
        return self.scale

    def reset_scale(self) -> None:
        self.scale, self._scale_hist = 1.0, []

    def free_roam_banner(self, frame: np.ndarray) -> bool:
        """Aviso "Free Roam Camera" no meio da tela (caixa escura com título amarelo) — aparece ao ligar e ao
        desligar a câmera livre."""
        H, W = frame.shape[:2]
        r = self.cfg.get("banner_roi") or [0.36, 0.39, 0.64, 0.445]
        sub = frame[int(r[1] * H):int(r[3] * H), int(r[0] * W):int(r[2] * W)]
        if sub.size == 0:
            return False
        hsv = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)
        yellow = cv2.inRange(hsv, (18, 90, 170), (34, 255, 255))
        dark = float(np.mean(hsv[..., 2] < 95))
        frac = float(np.count_nonzero(yellow)) / yellow.size
        return dark > 0.45 and 0.02 < frac < 0.35

    def find_label(self, frame: np.ndarray) -> tuple[int, int] | None:
        """Nome do Digimon (texto verde-água em cima dele) → posição aproximada dos pés. Só na câmera livre."""
        H, W = frame.shape[:2]
        x1, y1, x2, y2 = self._play_roi(frame.shape)
        hsv = cv2.cvtColor(frame[y1:y2, x1:x2], cv2.COLOR_BGR2HSV)
        rg = self.cfg.get("label_range") or [66, 80, 150, 96, 255, 255]
        t = cv2.inRange(hsv, tuple(int(v) for v in rg[:3]), tuple(int(v) for v in rg[3:]))
        for ex in self.cfg.get("exclude") or [[0.0, 0.66, 0.22, 1.0]]:
            ex1, ey1 = int(ex[0] * W) - x1, int(ex[1] * H) - y1
            ex2, ey2 = int(ex[2] * W) - x1, int(ex[3] * H) - y1
            t[max(0, ey1):max(0, ey2), max(0, ex1):max(0, ex2)] = 0
        kx, ky = max(3, int(W * 0.006)) | 1, max(3, int(H * 0.008)) | 1
        tm = cv2.dilate(t, np.ones((ky, kx), np.uint8))
        n, _, st, _ = cv2.connectedComponentsWithStats(tm, 8)
        off = self.cfg.get("label_offset") or [0.0, 0.05]
        ref = self.last_marker
        best, bs = None, 1e18
        for i in range(1, n):
            x, y, w, h, _a = st[i]
            if not (0.028 * W <= w <= 0.05 * W and 0.016 * H <= h <= 0.038 * H and w > 1.8 * h):
                continue
            if np.count_nonzero(t[y:y + h, x:x + w]) < 0.045 * w * h:
                continue
            px, py = int(x + w / 2 + x1 + off[0] * W), int(y + h / 2 + y1 + off[1] * H)
            sc = (px - ref[0]) ** 2 + (py - ref[1]) ** 2 if ref else 0.0
            if sc < bs:
                best, bs = (px, py), sc
        return best

    def view(self, frame: np.ndarray, want_green: bool = False) -> MechView:
        H, W = frame.shape[:2]
        marker = self.find_marker(frame)
        guess = ""
        if marker is None:
            # a bolinha some atrás do Digimon e dos efeitos: usa a última posição vista por um tempo e depois
            # o ponto padrão (onde o Digimon costuma ficar, perto do Tamer)
            lab = self.find_label(frame) if self.free_roam else None
            if lab is not None:
                marker, guess = lab, " (nome do Digimon)"
                self.last_marker = lab
            elif self.last_marker is not None and self.misses < int(self.cfg.get("marker_hold_frames", 8)):
                marker, guess = self.last_marker, " (última posição)"
            elif self.cfg.get("use_fallback", True) and not self.free_roam:
                fb = self.cfg.get("fallback_point") or [0.5, 0.64]
                marker, guess = (int(fb[0] * W), int(fb[1] * H)), " (ponto padrão)"
            self.misses += 1
            if marker is None:
                return MechView(None, detail="bolinha do Digimon não encontrada")
        else:
            self.misses = 0
        rx1, ry1, rx2, ry2 = self._play_roi(frame.shape)
        dangers = []
        self._marks = self.buff_marks(frame, marker)
        boss_names = set()
        if self.free_roam and self.cfg.get("boss_centered", True):
            for z in self.boss_hazards(frame, marker):
                dangers.append(z)
            boss_names = {h.get("name") for h in (self.cfg.get("boss_hazards") or DEFAULT_BOSS_HAZARDS)}
        for hz in self.hazards():
            if hz.get("name") in boss_names or (self.free_roam and hz.get("mode") == "anel"):
                continue                          # na vista do alto esses são medidos em volta do chefe
            if hz.get("mode") == "anel":
                if self.marks_active:
                    continue                      # é a marca do buff, já apagada
                z = self.find_ring(frame, hz, marker)
                if z is None:
                    continue
                fb = self.cfg.get("fallback_point") or [0.5, 0.64]
                near_home = not self.free_roam and \
                    math.hypot(z.center[0] - fb[0] * W, z.center[1] - fb[1] * H) < 0.08 * W
                if not guess and z.norm_dist(marker) > 1.3 and not near_home:
                    continue                      # o anel está em outro lugar (bolinha vista fora dele)
                if z.norm_dist(marker) > 1.3:
                    guess = " (anel)"
                if guess or z.norm_dist(marker) > 1.0:
                    marker = (int(z.center[0]), int(z.center[1]))   # o anel marca o Digimon
                z.center = (float(marker[0]), float(marker[1]))
                dangers.append(z)
            else:
                z = self.hazard_at(frame, marker, hz)
                if z is not None:
                    dangers.append(z)
        greens, cover = [], 0.0
        if want_green:
            # os círculos verdes podem estar longe: procura na área de jogo inteira
            ghsv = cv2.cvtColor(frame[ry1:ry2, rx1:rx2], cv2.COLOR_BGR2HSV)
            mk = np.zeros(ghsv.shape[:2], np.uint8)
            r1 = int(float(self.cfg.get("ring_in_frac", 0.02)) * W * self.scale)
            r2 = int(float(self.cfg.get("ring_out_frac", 0.04)) * W * self.scale)
            mc = (marker[0] - rx1, marker[1] - ry1)
            cv2.circle(mk, mc, r1, 255, -1)   # sem a própria bolinha
            # chão em volta da bolinha (metade de baixo: o corpo do Digimon fica em cima)
            ring = np.zeros_like(mk)
            cv2.ellipse(ring, mc, (r2, r2), 0, -15, 195, 255, -1)
            ring[mk > 0] = 0
            gr = self.cfg.get("green_ranges") or DEFAULT_GREEN
            gm = _mask(ghsv, gr)
            n = int(np.count_nonzero(ring))
            cover = float(np.count_nonzero(gm[ring > 0])) / n if n else 0.0
            if self.free_roam:
                # vista de cima: o círculo é menor e é um desenho vazado (linhas), não um disco cheio
                g_axis = float(self.cfg.get("green_min_axis_frac_free", 0.03)) * W * min(self.scale, 0.6)
                g_solid, g_close = 0.0, int(self.cfg.get("green_close_px_free", 21))
            else:
                g_axis = float(self.cfg.get("green_min_axis_frac", 0.03)) * W
                g_solid, g_close = float(self.cfg.get("green_solid", 0.6)), None
            for z in self._zones(ghsv, gr, "Círculo verde", (rx1, ry1), g_axis, exclude=mk,
                                 solid=g_solid, close=g_close):
                z.inside = z.norm_dist(marker)
                greens.append(z)
        d = ", ".join(f"{z.kind} ({z.score:.0f})" for z in dangers) or "sem perigo"
        return MechView(marker, not guess, dangers, greens, cover,
                        f"bolinha {marker}{guess}; {d}; {len(greens)} círculo(s) verde(s), chão verde {cover:.0%}")


def keys_for(vec: tuple[float, float]) -> list[str]:
    """Direção na tela → teclas W A S D (W = para cima na tela, como a câmera do jogo)."""
    dx, dy = vec
    n = math.hypot(dx, dy)
    if n < 1e-6:
        return ["S"]
    dx, dy = dx / n, dy / n
    keys = []
    if dy < -0.38:
        keys.append("W")
    elif dy > 0.38:
        keys.append("S")
    if dx < -0.38:
        keys.append("A")
    elif dx > 0.38:
        keys.append("D")
    return keys or ["S"]


def escape_vector(marker, dangers: list[Zone], fallback=(0.0, 1.0)) -> tuple[float, float]:
    """Para longe de onde está a cor do ataque. Se ela está em volta por igual (centro ≈ bolinha),
    usa a direção padrão (para baixo na tela = para trás, de costas para o chefe)."""
    vx = vy = 0.0
    for z in dangers:
        dx, dy = marker[0] - z.center[0], marker[1] - z.center[1]
        n = math.hypot(dx, dy)
        if n < 0.15 * max(z.axes[0], 1.0):
            dx, dy, n = fallback[0], fallback[1], math.hypot(*fallback) or 1.0
        vx += dx / n
        vy += dy / n
    if math.hypot(vx, vy) < 0.3:
        vx, vy = fallback
    return vx, vy


def draw_mech(frame, v):
    """Desenha a bolinha, os perigos e os círculos verdes (para a aba e para os quadros de depuração)."""
    img = frame.copy()
    for z in v.greens:
        cv2.ellipse(img, (int(z.center[0]), int(z.center[1])), (int(z.axes[0]), int(z.axes[1])), z.angle,
                    0, 360, (0, 255, 0), 2)
    for z in v.dangers:
        cv2.ellipse(img, (int(v.marker[0]), int(v.marker[1])), (int(z.axes[0]), int(z.axes[1])), 0,
                    0, 360, (0, 0, 255), 3)
        cv2.arrowedLine(img, (int(z.center[0]), int(z.center[1])), (int(v.marker[0]), int(v.marker[1])),
                        (0, 0, 255), 2)
        cv2.putText(img, z.kind, (int(v.marker[0]) - 60, int(v.marker[1] - z.axes[1]) - 8),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
    if v.marker:
        x, y = v.marker
        cv2.drawMarker(img, (x, y), (255, 255, 255), cv2.MARKER_CROSS, 30, 2)
    return img
