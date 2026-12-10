"""Jogo simulado para testes reproduzíveis da Etapa 1.

NÃO é o DMO: é um ambiente sintético que imita os elementos que o macro
usa (monstros coloridos, câmera seguindo o personagem, painel de alvo,
barra de HP, efeitos visuais, obstáculos, outro jogador/NPC) para testar
a lógica de ponta a ponta sem o jogo real. Usa tempo virtual (SimClock).
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

import cv2
import numpy as np

from ..capture import CaptureError
from ..vision.roi import roi_to_px

KEY_DIRS = {"W": (0, 1), "S": (0, -1), "A": (-1, 0), "D": (1, 0)}


@dataclass
class SimMonster:
    mid: int
    x: float
    y: float
    hp: float = 1.0
    alive: bool = True
    strong: bool = False
    respawn_at: float = 0.0
    dying_at: float | None = None  # hitkill: momento em que o golpe fatal acerta


@dataclass
class SimConfig:
    width: int = 1024
    height: int = 768
    seed: int = 1
    nest_radius: float = 6.0
    n_monsters: int = 5
    n_strong: int = 0
    monster_spawn_radius: float = 4.0
    tab_range: float = 3.5
    damage_per_hit: float = 0.25
    normal_dps: float = 1.0       # % HP do jogador por segundo
    strong_dps: float = 12.0
    regen_per_s: float = 3.0
    respawn_s: float = 8.0
    speed: float = 1.0            # unidades/s
    npc_pos: tuple[float, float] | None = (1.5, 0.5)
    obstacles: list[tuple[float, float, float, float]] = field(default_factory=list)  # x1,y1,x2,y2
    effects: bool = True
    monsters_at: list[tuple[float, float]] | None = None
    item_keys: dict = field(default_factory=lambda: {"8": ("hp", 40.0), "9": ("ds", 50.0),
                                                       "ALT+3": ("ds", 50.0)})
    ds_per_attack: float = 0.0
    hitkill_anim_s: float = 0.0     # >0: um golpe mata; a barra desce durante a animação
    hit_delay_s: float = 0.0        # tempo entre apertar o ataque e o golpe acertar
    tanky_ids: tuple = ()           # monstros que NÃO morrem num golpe (dano normal)
    # habilidades: tecla -> {cooldown, ds_cost, aoe_radius}; mata tudo no raio em volta do alvo
    skills: dict = field(default_factory=dict)
    ds_regen_per_s: float = 0.0


class SimGame:
    def __init__(self, cfg, sim: SimConfig | None = None, clock=None):
        self.cfg = cfg          # configuração do macro (para posições de UI)
        self.s = sim or SimConfig()
        self.rng = random.Random(self.s.seed)
        self.np_rng = np.random.default_rng(self.s.seed)
        self.ppu = cfg.navigation.px_per_unit * (self.s.width / 1024.0)
        self.t = 0.0
        self.px = 0.0
        self.py = 0.0
        self.hp = 100.0
        self.ds = 100.0
        # Foco: como o DMO real, o jogo simulado ignora teclas quando não está ativo.
        # accepts_fake_activation=True imita jogos que confiam em WM_ACTIVATE.
        self.focused = True
        self.accepts_fake_activation = False
        self._fake_active = False
        self.ignored_keys = 0
        # CAPTCHA simulado (layout do documento da Etapa 2)
        self.captcha_text: str | None = None
        self.captcha_offset = (0, 0)       # deslocamento do diálogo em px
        self.captcha_scale = 1.0           # escala do diálogo (resolução/tamanho da interface)
        self.captcha_boxes: dict = {}      # caixas (x, y, w, h) do último desenho
        self.captcha_only_confirm = False  # desenha só um botão "Confirm" (teste de falso positivo)
        self.items_used: list[tuple[float, str]] = []
        self.skill_ready_at: dict[str, float] = {}
        self.skill_uses: list[tuple[float, str, int]] = []     # (t, tecla, monstros atingidos)
        self.skill_ignored: list[tuple[float, str, str]] = []  # (t, tecla, motivo) — em recarga / sem DS
        self.held: set[str] = set()
        self.target = None  # ("m", id) | ("npc", 0)
        self.monsters: list[SimMonster] = []
        if self.s.monsters_at is not None:
            for i, (x, y) in enumerate(self.s.monsters_at):
                self.monsters.append(SimMonster(i, x, y))
        else:
            for i in range(self.s.n_monsters):
                x, y = self._spawn_pos()
                self.monsters.append(SimMonster(i, x, y, strong=i < self.s.n_strong))
        self.fail_capture_until = -1.0
        self.black_capture_until = -1.0
        self.capture_fail_forever = False
        self.attack_flash_until = 0.0
        self.log_keys: list[tuple[float, str, bool]] = []
        self.max_player_dist = 0.0
        self.kills = 0
        self.attacks_landed = 0
        self.attacks_without_target = 0
        self._bg = self._make_background()
        if clock is not None:
            clock.add_listener(self.advance)

    # ----------------------------------------------------------- mundo
    def _spawn_pos(self) -> tuple[float, float]:
        while True:
            a = self.rng.uniform(0, 2 * math.pi)
            r = self.s.monster_spawn_radius * math.sqrt(self.rng.uniform(0.05, 1.0))
            x, y = r * math.cos(a), r * math.sin(a)
            if not self._in_obstacle(x, y):
                return x, y

    def _in_obstacle(self, x: float, y: float, pad: float = 0.2) -> bool:
        return any(x1 - pad <= x <= x2 + pad and y1 - pad <= y <= y2 + pad for (x1, y1, x2, y2) in self.s.obstacles)

    def _make_background(self) -> np.ndarray:
        size = int(2 * (self.s.nest_radius + 6) * self.ppu + max(self.s.width, self.s.height))
        size = min(size, 6000)
        small = self.np_rng.integers(0, 255, (size // 16 + 1, size // 16 + 1), dtype=np.uint8)
        noise = cv2.resize(small, (size, size), interpolation=cv2.INTER_CUBIC)
        fine = self.np_rng.integers(0, 60, (size, size), dtype=np.uint8)
        g = cv2.addWeighted(noise, 0.75, fine, 0.25, 0)
        bg = np.zeros((size, size, 3), np.uint8)
        bg[..., 0] = (g * 0.35 + 30).astype(np.uint8)   # B
        bg[..., 1] = (g * 0.55 + 50).astype(np.uint8)   # G
        bg[..., 2] = (g * 0.40 + 35).astype(np.uint8)   # R  → verde/oliva pouco saturado
        return bg

    def world_to_screen(self, x: float, y: float) -> tuple[int, int]:
        sx = self.s.width / 2 + (x - self.px) * self.ppu
        sy = self.s.height / 2 - (y - self.py) * self.ppu
        return int(sx), int(sy)

    # ----------------------------------------------------------- tempo
    def advance(self, t: float, dt: float) -> None:
        self.t = t
        vx = sum(KEY_DIRS[k][0] for k in self.held if k in KEY_DIRS)
        vy = sum(KEY_DIRS[k][1] for k in self.held if k in KEY_DIRS)
        if vx or vy:
            n = math.hypot(vx, vy)
            nx = self.px + vx / n * self.s.speed * dt
            ny = self.py + vy / n * self.s.speed * dt
            if not self._in_obstacle(nx, ny, pad=0.0):
                self.px, self.py = nx, ny
        self.max_player_dist = max(self.max_player_dist, math.hypot(self.px, self.py))
        in_combat = False
        tgt = self._target_monster()
        if tgt is not None and tgt.alive and self._dist(tgt) <= self.s.tab_range:
            in_combat = True
            dps = self.s.strong_dps if tgt.strong else self.s.normal_dps
            self.hp = max(0.0, self.hp - dps * dt)
        if not in_combat:
            self.hp = min(100.0, self.hp + self.s.regen_per_s * dt)
        self.ds = min(100.0, self.ds + self.s.ds_regen_per_s * dt)
        for m in self.monsters:
            if m.alive and m.dying_at is not None and t >= m.dying_at:
                m.hp = max(0.0, 1.0 - (t - m.dying_at) / self.s.hitkill_anim_s)
                if t >= m.dying_at + self.s.hitkill_anim_s:
                    m.alive, m.dying_at, m.hp = False, None, 0.0
                    m.respawn_at = t + self.s.respawn_s
                    self.kills += 1
                    if self.target == ("m", m.mid):
                        self.target = None
            if not m.alive and t >= m.respawn_at:
                m.x, m.y = self._spawn_pos()
                m.hp, m.alive = 1.0, True

    def _dist(self, m) -> float:
        return math.hypot(m.x - self.px, m.y - self.py)

    def _target_monster(self) -> SimMonster | None:
        if self.target and self.target[0] == "m":
            return next((m for m in self.monsters if m.mid == self.target[1]), None)
        return None

    # ----------------------------------------------------------- teclas
    def on_activate(self) -> None:
        """Recebeu mensagens de 'ativação simulada'."""
        if self.accepts_fake_activation:
            self._fake_active = True

    def set_focus(self, focused: bool) -> None:
        self.focused = focused
        if not focused:
            self._fake_active = False

    def on_key(self, key: str, down: bool) -> None:
        if not (self.focused or self._fake_active):
            self.ignored_keys += 1
            self.held.discard(key)
            return
        self.log_keys.append((self.t, key, down))
        if down:
            self.held.add(key)
        else:
            self.held.discard(key)
        if not down:
            return
        combo = f"ALT+{key}" if "ALT" in self.held and key != "ALT" else key
        if combo in self.s.item_keys:
            bar, amount = self.s.item_keys[combo]
            self.items_used.append((self.t, combo))
            if bar == "hp":
                self.hp = min(100.0, self.hp + amount)
            else:
                self.ds = min(100.0, self.ds + amount)
            return
        if combo in self.s.skills:
            self._use_skill(combo, self.s.skills[combo])
            return
        if "ALT" in self.held:
            return
        if key == "TAB":
            self._tab()
        elif key == "1":
            m = self._target_monster()
            if (m is not None and m.alive and self._dist(m) <= self.s.tab_range and self.s.hitkill_anim_s > 0
                    and m.mid not in self.s.tanky_ids):
                self.attacks_landed += 1
                if m.dying_at is None:
                    m.dying_at = self.t + self.s.hit_delay_s
                    self.attack_flash_until = self.t + 0.3
            elif m is not None and m.alive and self._dist(m) <= self.s.tab_range:
                m.hp -= self.s.damage_per_hit
                self.attacks_landed += 1
                self.ds = max(0.0, self.ds - self.s.ds_per_attack)
                self.attack_flash_until = self.t + 0.3
                if m.hp <= 1e-6:
                    m.alive = False
                    m.respawn_at = self.t + self.s.respawn_s
                    self.kills += 1
                    self.target = None
            else:
                self.attacks_without_target += 1

    def _kill_or_damage(self, m: SimMonster, dmg: float) -> None:
        if self.s.hitkill_anim_s > 0 and m.mid not in self.s.tanky_ids:
            if m.dying_at is None:
                m.dying_at = self.t + self.s.hit_delay_s
            return
        m.hp -= dmg
        if m.hp <= 1e-6 and m.alive:
            m.alive = False
            m.respawn_at = self.t + self.s.respawn_s
            self.kills += 1
            if self.target == ("m", m.mid):
                self.target = None

    def _use_skill(self, key: str, sk: dict) -> None:
        if self.t < self.skill_ready_at.get(key, -1.0):
            self.skill_ignored.append((self.t, key, "recarga"))
            return
        cost = float(sk.get("ds_cost", 0.0))
        if self.ds < cost:
            self.skill_ignored.append((self.t, key, "sem DS"))
            return
        tgt = self._target_monster()
        if tgt is None or not tgt.alive or self._dist(tgt) > self.s.tab_range:
            self.skill_ignored.append((self.t, key, "sem alvo"))
            return
        self.ds -= cost
        self.skill_ready_at[key] = self.t + float(sk.get("cooldown", 5.0))
        r = float(sk.get("aoe_radius", 0.0))
        hit = [m for m in self.monsters if m.alive and math.hypot(m.x - tgt.x, m.y - tgt.y) <= r] if r > 0 else [tgt]
        for m in hit:
            self._kill_or_damage(m, float(sk.get("damage", 1.0)))
        self.skill_uses.append((self.t, key, len(hit)))
        self.attack_flash_until = self.t + 0.4

    def _tab(self) -> None:
        cands = [(self._dist(m), ("m", m.mid)) for m in self.monsters if m.alive and self._dist(m) <= self.s.tab_range]
        if self.s.npc_pos is not None:
            d = math.hypot(self.s.npc_pos[0] - self.px, self.s.npc_pos[1] - self.py)
            if d <= self.s.tab_range:
                cands.append((d, ("npc", 0)))
        if not cands:
            self.target = None
            return
        cands.sort()
        ids = [c[1] for c in cands]
        if self.target in ids:
            self.target = ids[(ids.index(self.target) + 1) % len(ids)]
        else:
            self.target = ids[0]

    # ----------------------------------------------------------- render
    def grab(self) -> np.ndarray:
        if self.capture_fail_forever or self.t < self.fail_capture_until:
            raise CaptureError("simulação: falha de captura")
        W, H = self.s.width, self.s.height
        if self.t < self.black_capture_until:
            return np.zeros((H, W, 3), np.uint8)
        bs = self._bg.shape[0]
        cx = bs / 2 + self.px * self.ppu
        cy = bs / 2 - self.py * self.ppu
        x0, y0 = int(cx - W / 2), int(cy - H / 2)
        x0 = int(np.clip(x0, 0, bs - W))
        y0 = int(np.clip(y0, 0, bs - H))
        img = self._bg[y0:y0 + H, x0:x0 + W].copy()
        u = self.ppu / 160.0
        for (x1, y1, x2, y2) in self.s.obstacles:
            p1 = self.world_to_screen(x1, y2)
            p2 = self.world_to_screen(x2, y1)
            cv2.rectangle(img, p1, p2, (60, 60, 70), -1)
        for m in self.monsters:
            if not m.alive:
                continue
            sx, sy = self.world_to_screen(m.x, m.y)
            ax, ay = int(22 * u), int(28 * u)
            color = (20, 110, 235) if not m.strong else (10, 90, 225)  # laranja (BGR)
            cv2.ellipse(img, (sx, sy), (ax, ay), 0, 0, 360, color, -1)
            cv2.ellipse(img, (sx, sy), (ax, ay), 0, 0, 360, (10, 40, 80), 2)
            cv2.circle(img, (sx - int(7 * u), sy - int(8 * u)), max(2, int(4 * u)), (20, 20, 20), -1)
            self._name_bar(img, sx, sy - ay - 14, m.hp)
        if self.s.npc_pos is not None:
            sx, sy = self.world_to_screen(*self.s.npc_pos)
            cv2.rectangle(img, (sx - int(12 * u), sy - int(30 * u)), (sx + int(12 * u), sy + int(30 * u)), (160, 60, 160), -1)
        # personagem no centro (azul)
        cv2.ellipse(img, (W // 2, H // 2), (int(16 * u), int(30 * u)), 0, 0, 360, (200, 120, 30), -1)
        if self.s.effects:
            self._effects(img)
        self._ui(img)
        if self.captcha_text is not None or self.captcha_only_confirm:
            self._draw_captcha(img)
        return img

    def _draw_captcha(self, img: np.ndarray) -> None:
        H, W = img.shape[:2]
        k = self.captcha_scale
        pw, ph = int(380 * k), int(250 * k)
        x0 = W // 2 - pw // 2 + self.captcha_offset[0]
        y0 = H // 2 - ph // 2 + self.captcha_offset[1]
        font = cv2.FONT_HERSHEY_SIMPLEX
        bx, by, bw, bh = x0 + int(140 * k), y0 + int(200 * k), int(100 * k), int(32 * k)
        if self.captcha_only_confirm:
            cv2.rectangle(img, (bx, by), (bx + bw, by + bh), (120, 90, 50), -1)
            cv2.rectangle(img, (bx, by), (bx + bw, by + bh), (210, 180, 120), 1)
            cv2.putText(img, "Confirm", (bx + int(14 * k), by + int(22 * k)), font, 0.6 * k, (255, 255, 255), 1,
                        cv2.LINE_AA)
            self.captcha_boxes = {"confirm": (bx, by, bw, bh)}
            return
        cv2.rectangle(img, (x0, y0), (x0 + pw, y0 + ph), (60, 40, 25), -1)
        cv2.rectangle(img, (x0, y0), (x0 + pw, y0 + ph), (200, 170, 110), 2)
        # área dos caracteres: fundo com ruído + texto distorcido
        cx, cy, cw, ch = x0 + int(40 * k), y0 + int(20 * k), int(300 * k), int(90 * k)
        rng = np.random.default_rng(abs(hash(self.captcha_text)) % (2 ** 32))
        noise = rng.integers(150, 235, (ch, cw, 3), dtype=np.uint8)
        noise = cv2.GaussianBlur(noise, (5, 5), 0)
        canvas = noise.copy()
        x = int(14 * k)
        for c in self.captcha_text:
            col = tuple(int(v) for v in rng.integers(0, 110, 3))
            sc = (1.3 + rng.uniform(-0.15, 0.15)) * k
            yb = int(ch * 0.72 + rng.integers(-6, 7) * k)
            cv2.putText(canvas, c, (x, yb), font, sc, col, max(2, int(3 * k)), cv2.LINE_AA)
            x += int(cv2.getTextSize(c, font, sc, 3)[0][0] + rng.integers(2, 8) * k)
        for _ in range(6):
            p1 = (int(rng.integers(0, cw)), int(rng.integers(0, ch)))
            p2 = (int(rng.integers(0, cw)), int(rng.integers(0, ch)))
            cv2.line(canvas, p1, p2, tuple(int(v) for v in rng.integers(40, 160, 3)), 1, cv2.LINE_AA)
        src = np.float32([[0, 0], [cw, 0], [0, ch]])
        dst = np.float32([[rng.uniform(0, 6) * k, rng.uniform(0, 5) * k], [cw - rng.uniform(0, 6) * k, 0],
                          [0, ch - rng.uniform(0, 5) * k]])
        canvas = cv2.warpAffine(canvas, cv2.getAffineTransform(src, dst), (cw, ch), borderMode=cv2.BORDER_REPLICATE)
        img[cy:cy + ch, cx:cx + cw] = canvas
        # texto do campo
        tx, ty = x0 + int(40 * k), y0 + int(135 * k)
        cv2.putText(img, "Please respond to question below", (tx, ty), font, 0.5 * k, (235, 235, 235), 1, cv2.LINE_AA)
        (tw, th), _ = cv2.getTextSize("Please respond to question below", font, 0.5 * k, 1)
        fx, fy, fw, fh = x0 + int(40 * k), y0 + int(148 * k), int(300 * k), int(36 * k)
        cv2.rectangle(img, (fx, fy), (fx + fw, fy + fh), (20, 20, 20), -1)
        cv2.rectangle(img, (fx, fy), (fx + fw, fy + fh), (140, 140, 140), 1)
        cv2.rectangle(img, (bx, by), (bx + bw, by + bh), (120, 90, 50), -1)
        cv2.rectangle(img, (bx, by), (bx + bw, by + bh), (210, 180, 120), 1)
        cv2.putText(img, "Confirm", (bx + int(14 * k), by + int(22 * k)), font, 0.6 * k, (255, 255, 255), 1,
                    cv2.LINE_AA)
        self.captcha_boxes = {"title": (tx - 2, ty - th - 4, tw + 4, th + 8), "chars": (cx, cy, cw, ch),
                              "field": (fx, fy, fw, fh), "confirm": (bx, by, bw, bh)}

    def _effects(self, img: np.ndarray) -> None:
        W, H = self.s.width, self.s.height
        n = 40 if self.t < self.attack_flash_until else 10
        for _ in range(n):
            x = int(self.np_rng.integers(int(W * 0.3), int(W * 0.7)))
            y = int(self.np_rng.integers(int(H * 0.3), int(H * 0.7)))
            col = [(255, 255, 255), (80, 230, 255), (40, 150, 255)][int(self.np_rng.integers(0, 3))]
            cv2.circle(img, (x, y), int(self.np_rng.integers(1, 4)), col, -1)
        if self.t < self.attack_flash_until:
            m = self._target_monster()
            if m is not None:
                sx, sy = self.world_to_screen(m.x, m.y)
                cv2.line(img, (W // 2, H // 2), (sx, sy), (255, 255, 200), 3)

    # cores reais medidas nas capturas do jogo (RGB, de cima para baixo)
    HP_ROWS = [(236, 78, 59), (218, 60, 46), (197, 54, 41), (177, 48, 35), (129, 34, 24), (134, 36, 26),
               (140, 38, 27), (145, 39, 28)]
    DS_ROWS = [(2, 252, 253), (1, 220, 253), (1, 180, 255), (1, 146, 254), (0, 94, 232), (0, 105, 231),
               (0, 119, 231), (1, 133, 233)]
    NAME_ROWS = [(159, 87, 0), (215, 115, 0), (248, 135, 10), (255, 146, 23), (154, 67, 0)]
    NPC_ROWS = [(40, 200, 40)] * 8

    def _name_bar(self, img, cx: int, y: int, frac: float) -> None:
        w = 51
        x0 = cx - w // 2
        H, W = img.shape[:2]
        if not (0 <= x0 and x0 + w < W and 1 <= y and y + 7 < H):
            return
        cv2.rectangle(img, (x0 - 1, y - 1), (x0 + w, y + 5), (14, 13, 13), -1)
        fill = int(w * max(0.0, min(1.0, frac)))
        for i, (r, g, b) in enumerate(self.NAME_ROWS):
            if fill > 0:
                img[y + i, x0:x0 + fill] = (b, g, r)

    def _bar(self, img, roi, frac, rows, text: str = "") -> None:
        x1, y1, x2, y2 = roi_to_px(roi, img.shape)
        cv2.rectangle(img, (x1, y1), (x2, y2), (16, 16, 16), -1)
        h = y2 - y1
        fill = int(x1 + (x2 - x1) * float(np.clip(frac, 0, 1)))
        for i in range(h):
            r, g, b = rows[min(len(rows) - 1, int(i * len(rows) / max(1, h)))]
            if fill > x1:
                img[y1 + i, x1:fill] = (b, g, r)
        if text:
            fs = max(0.25, h / 28.0)
            (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, fs, 1)
            cv2.putText(img, text, ((x1 + x2 - tw) // 2, y1 + (h + th) // 2), cv2.FONT_HERSHEY_SIMPLEX, fs,
                        (230, 230, 230), 1, cv2.LINE_AA)

    def _ui(self, img: np.ndarray) -> None:
        b = self.cfg.bars
        self._bar(img, b.digimon_hp.roi, self.hp / 100.0, self.HP_ROWS, f"{int(self.hp * 400)} / 40000")
        self._bar(img, b.digimon_ds.roi, self.ds / 100.0, self.DS_ROWS, f"{int(self.ds * 110)} / 11000")
        if self.target is not None:
            if self.target[0] == "m":
                m = self._target_monster()
                if m is not None and m.alive:
                    self._bar(img, self.cfg.target_panel.roi, m.hp, self.HP_ROWS, f"{int(m.hp * 100)} %")
            else:
                self._bar(img, self.cfg.target_panel.roi, 1.0, self.NPC_ROWS, "100 %")


class SimMessageInput:
    """Fábrica de backend de teste que imita PostMessage com/sem ativação simulada."""

    @staticmethod
    def make(game, fake_activation: bool):
        from ..input_backend import InputBackend

        class _B(InputBackend):
            def _send(self, key, down, alt_held=False):
                if down and fake_activation:
                    game.on_activate()
                game.on_key(key, down)
                return True
        return _B()
