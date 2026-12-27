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

def _hsv(h, s, v):
    return tuple(int(x) for x in cv2.cvtColor(np.uint8([[[h, s, v]]]), cv2.COLOR_HSV2BGR)[0, 0])


SIM_MARKER = _hsv(37, 180, 190)          # hexágono verde-limão sob o Digimon
SIM_GREEN = _hsv(50, 150, 190)           # círculo verde da fase final
SIM_RED = _hsv(1, 180, 190)              # disco vermelho
SIM_ORANGE = _hsv(15, 200, 235)          # anel de fogo
SIM_BLUE = _hsv(89, 90, 220)             # runas azuis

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
    boss: bool = False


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
    item_keys: dict = field(default_factory=lambda: {"8": ("hp", 40.0), "9": ("ds", 50.0), "0": ("ds", 50.0),
                                                       "ALT+3": ("ds", 50.0)})
    ds_per_attack: float = 0.0
    hitkill_anim_s: float = 0.0     # >0: um golpe mata; a barra desce durante a animação
    hit_delay_s: float = 0.0        # tempo entre apertar o ataque e o golpe acertar
    tanky_ids: tuple = ()           # monstros que NÃO morrem num golpe (dano normal)
    # habilidades: tecla -> {cooldown, ds_cost, aoe_radius}; mata tudo no raio em volta do alvo
    skills: dict = field(default_factory=dict)
    ds_regen_per_s: float = 0.0
    # dungeon: {"bosses": [(x, y), ...] (1º absoluto, demais relativos ao jogador), "boss_hits": 6,
    #           "spawn_delay_s": 2, "button_delay_s": 1.5, "loading_s": 3, "boss_dps": 2,
    #           "click_works": True}
    dungeon: dict | None = None
    # buffs: atalho -> duração (s). Usar com o buff ativo abre o aviso "Same Buff is already effected"
    buffs: dict = field(default_factory=dict)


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
        self.dg = self.s.dungeon
        self.button_at: float | None = None
        self.button_box: tuple[int, int, int, int] | None = None
        self.force_button = False
        self.loading_until = -1.0
        self.reenters = 0
        self.buff_until: dict[str, float] = {}
        self.buff_dialog: str | None = None
        self.buff_log: list[tuple[float, str, str]] = []   # (t, atalho, aplicado|renovado)
        self.chat_open = False
        self.chat_typed = 0
        self.expelled = False
        self.button_shown_at = None
        self.bosses_killed = 0
        self.clicks: list[tuple[float, int, int]] = []
        self.click_modes: list[str] = []
        self._next_boss_at: float | None = None
        # mecânicas do chefe (Vikaralamon): círculos de perigo e círculos verdes da fase final
        self.mc = (self.dg or {}).get("mechanics") or {}
        self.hazards: list[dict] = []
        self.key_times: list[tuple[float, str]] = []
        self.move_to: tuple[float, float] | None = None
        self.walked = 0.0                 # distância andada (teclas ou clique)
        self.hazard_time = 0.0            # segundos com o Digimon dentro de um círculo de perigo (já ativo)
        self.hazard_hits = 0              # círculos que acertaram o Digimon
        self.greens: list[dict] = []
        self.greens_cleared = 0
        self.greens_total = 0
        self.greens_spawned = False
        self.boss_hits_in_green = 0
        self.run_start = 0.0
        self._hz_sched: list[dict] = []
        if self.dg is not None:
            self._start_dungeon()
        elif self.s.monsters_at is not None:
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

    # ----------------------------------------------------------- dungeon
    def _start_dungeon(self) -> None:
        self.px = self.py = 0.0
        self.hp = 100.0
        self.target = None
        self.monsters = []
        self.button_at = None
        self._boss_idx = 0
        self._spawn_boss(absolute=True)
        self.run_start = self.t
        self.hazards, self.greens = [], []
        self.greens_spawned = False
        self.greens_cleared = 0
        self._hz_sched = [dict(h) for h in self.mc.get("hazards", [])]

    def _spawn_boss(self, absolute: bool = False) -> None:
        x, y = self.dg["bosses"][self._boss_idx]
        if not absolute:
            x, y = self.px + x, self.py + y
        self.monsters.append(SimMonster(100 + self._boss_idx, x, y, boss=True))
        self._next_boss_at = None

    def _dungeon_tick(self, t: float) -> None:
        if self.t < self.loading_until:
            return
        if self.loading_until > 0 and self.reenters and not self.monsters:
            self._start_dungeon()
        boss = next((m for m in self.monsters if m.boss and m.alive), None)
        if boss is not None or self.button_at is not None:
            return
        n = len(self.dg["bosses"])
        if self._next_boss_at is None:
            if self._boss_idx + 1 < n:
                self._next_boss_at = t + float(self.dg.get("spawn_delay_s", 2.0))
            else:
                self.button_at = t + float(self.dg.get("button_delay_s", 1.5))
                self.button_shown_at = self.button_at
        elif t >= self._next_boss_at:
            self._boss_idx += 1
            self._spawn_boss()

    # ----------------------------------------------------------- mecânicas do chefe
    def _player_in(self, z: dict) -> bool:
        return math.hypot((self.px - z["x"]) / z["r"], (self.py - z["y"]) / (0.8 * z["r"])) < 1.0

    def _greens_block(self) -> bool:
        n = len(self.mc.get("greens", []))
        return bool(n) and self.greens_cleared < n

    def _mech_tick(self, t: float, dt: float) -> None:
        if self.t < self.loading_until:
            return
        rel = t - self.run_start
        for h in list(self._hz_sched):
            if rel >= h["t"]:
                self._hz_sched.remove(h)
                self.hazards.append(dict(h, x=self.px + h.get("dx", 0.0), y=self.py + h.get("dy", 0.0),
                                         born=t, until=t + h.get("dur", 3.0), hit=False))
        warn = float(self.mc.get("warn_s", 0.6))       # tempo para sair antes do círculo dar dano
        for z in list(self.hazards):
            if t >= z["until"]:
                self.hazards.remove(z)
                continue
            if t - z["born"] >= warn and self._player_in(z):
                self.hazard_time += dt
                self.hp = max(0.0, self.hp - float(z.get("dps", 25.0)) * dt)
                if not z["hit"]:
                    z["hit"] = True
                    self.hazard_hits += 1
        boss = next((m for m in self.monsters if m.boss and m.alive), None)
        if boss is not None and not self.greens_spawned and self.mc.get("greens") and boss.hp <= 0.10 + 1e-9:
            self.greens_spawned = True
            for dx, dy in self.mc["greens"]:
                self.greens.append({"x": self.px + dx, "y": self.py + dy, "r": float(self.mc.get("green_r", 0.45)),
                                    "stay": 0.0})
        need = float(self.mc.get("green_stay_s", 1.2))
        for z in list(self.greens):
            if self._player_in(z):
                z["stay"] += dt
                if z["stay"] >= need:
                    self.greens.remove(z)
                    self.greens_cleared += 1
                    self.greens_total += 1

    def _draw_mechanics(self, img: np.ndarray) -> None:
        def ell(z):
            sx, sy = self.world_to_screen(z["x"], z["y"])
            r = z["r"] * self.ppu
            return (sx, sy), (int(r), int(r * 0.8))
        for z in self.hazards:
            c, ax = ell(z)
            col = tuple(int(v) for v in z["color"])
            if z.get("ring"):
                cv2.ellipse(img, c, ax, 0, 0, 360, col, max(6, ax[0] // 8))
            else:
                ov = img.copy()
                cv2.ellipse(ov, c, ax, 0, 0, 360, col, -1)
                cv2.addWeighted(ov, 0.85, img, 0.15, 0, img)
        for z in self.greens:
            c, ax = ell(z)
            ov = img.copy()
            cv2.ellipse(ov, c, ax, 0, 0, 360, SIM_GREEN, -1)
            cv2.addWeighted(ov, 0.85, img, 0.15, 0, img)

    def _draw_marker(self, img: np.ndarray) -> None:
        H, W = img.shape[:2]
        r = int(0.011 * W)
        cx, cy = W // 2, H // 2
        pts = np.array([[cx + r * math.cos(math.radians(60 * i)), cy + 0.75 * r * math.sin(math.radians(60 * i))]
                        for i in range(6)], np.int32)
        cv2.polylines(img, [pts], True, SIM_MARKER, max(2, r // 4))

    def button_visible(self) -> bool:
        if self.force_button:
            return True
        if self.button_at is None or self.t < self.button_at or self.t < self.loading_until:
            return False
        ex = self.dg.get("auto_exit_s")
        if ex is not None and self.t >= self.button_at + float(ex):
            self.expelled = True   # como o jogo real: tira o jogador da dungeon depois de ~10 s
            return False
        return True

    def on_click(self, x: int, y: int, mode: str = "mensagem") -> None:
        self.clicks.append((self.t, x, y))
        self.click_modes.append(mode)
        if self.mc and not self.button_visible():
            # clique no chão: o Tamer (e o Digimon junto) anda até o ponto
            self.move_to = (self.px + (x - self.s.width / 2) / self.ppu, self.py - (y - self.s.height / 2) / self.ppu)
            return
        if not self.dg or not self.dg.get("click_works", True) or not self.button_visible():
            return
        if mode not in self.dg.get("click_modes_ok", ("cursor", "mensagem")):
            return  # como o DMO real: pode ignorar o clique por mensagem (lê o cursor de verdade)
        bx, by, bw, bh = self.button_box or self._button_rect()
        if bx <= x <= bx + bw and by <= y <= by + bh:
            self.reenters += 1
            self.button_at = None
            self.monsters = []
            self.held.clear()
            self.loading_until = self.t + float(self.dg.get("loading_s", 3.0))

    def _button_rect(self) -> tuple[int, int, int, int]:
        W, H = self.s.width, self.s.height
        bw, bh = int(118 * W / 1024), int(34 * W / 1024)
        cx, cy = int(0.635 * W), int(0.426 * H)
        return cx - bw // 2, cy - bh // 2, bw, bh

    def _draw_button(self, img: np.ndarray) -> None:
        W = img.shape[1]
        bx, by, bw, bh = self._button_rect()
        k = W / 1024
        cv2.rectangle(img, (bx - int(150 * k), by - int(90 * k)), (bx + bw + int(40 * k), by + bh + int(30 * k)),
                      (70, 45, 25), -1)
        cv2.putText(img, "Dungeon Clear!", (bx - int(130 * k), by - int(50 * k)), cv2.FONT_HERSHEY_SIMPLEX,
                    0.8 * k, (90, 220, 255), 2, cv2.LINE_AA)
        cv2.rectangle(img, (bx, by), (bx + bw, by + bh), (150, 100, 40), -1)
        cv2.rectangle(img, (bx, by), (bx + bw, by + bh), (240, 210, 150), 2)
        cv2.putText(img, "Re-Enter", (bx + int(14 * k), by + int(24 * k)), cv2.FONT_HERSHEY_SIMPLEX, 0.7 * k,
                    (255, 255, 255), 2, cv2.LINE_AA)
        self.button_box = (bx, by, bw, bh)

    def _loading_frame(self) -> np.ndarray:
        W, H = self.s.width, self.s.height
        img = np.zeros((H, W, 3), np.uint8)
        img[:] = (60, 50, 40)
        img[int(H * 0.1):int(H * 0.9)] = (40, 110, 150)
        cv2.putText(img, "Loading....", (W // 2 - 60, int(H * 0.78)), cv2.FONT_HERSHEY_SIMPLEX, 0.8,
                    (255, 255, 255), 2, cv2.LINE_AA)
        frac = 1 - max(0.0, self.loading_until - self.t) / float(self.dg.get("loading_s", 3.0))
        cv2.rectangle(img, (int(W * 0.3), int(H * 0.8)), (int(W * (0.3 + 0.4 * frac)), int(H * 0.81)),
                      (255, 200, 40), -1)
        return img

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
            self.move_to = None
            n = math.hypot(vx, vy)
            nx = self.px + vx / n * self.s.speed * dt
            ny = self.py + vy / n * self.s.speed * dt
            if not self._in_obstacle(nx, ny, pad=0.0):
                self.walked += math.hypot(nx - self.px, ny - self.py)
                self.px, self.py = nx, ny
        elif self.move_to is not None:
            dx, dy = self.move_to[0] - self.px, self.move_to[1] - self.py
            n = math.hypot(dx, dy)
            step = self.s.speed * dt
            if n <= step:
                self.walked += n
                self.px, self.py = self.move_to
                self.move_to = None
            else:
                self.walked += step
                self.px += dx / n * step
                self.py += dy / n * step
        self.max_player_dist = max(self.max_player_dist, math.hypot(self.px, self.py))
        in_combat = False
        tgt = self._target_monster()
        if tgt is not None and tgt.alive and self._dist(tgt) <= self.s.tab_range:
            in_combat = True
            dps = self.s.strong_dps if tgt.strong else self.s.normal_dps
            if tgt.boss:
                dps = float(self.dg.get("boss_dps", 2.0))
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
            if not m.alive and not m.boss and t >= m.respawn_at:
                m.x, m.y = self._spawn_pos()
                m.hp, m.alive = 1.0, True

        if self.dg is not None:
            self._dungeon_tick(t)
            if self.mc:
                self._mech_tick(t, dt)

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
        if down:
            self.key_times.append((self.t, key))
        if self.t < self.loading_until:
            self.ignored_keys += 1
            self.held.discard(key)
            return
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
        if key == "ALT":
            return
        if self.chat_open:              # como no DMO: com o chat aberto as teclas viram texto
            if key in ("ENTER", "ESC"):
                self.chat_open = False
            else:
                self.chat_typed += 1
            return
        if self.buff_dialog is not None:
            if key == "ENTER":
                k = self.buff_dialog
                self.buff_until[k] = self.t + float(self.s.buffs[k])
                self.buff_log.append((self.t, k, "renovado"))
                self.buff_dialog = None
            elif key == "ESC":
                self.buff_dialog = None
            return                      # o aviso segura as outras teclas
        if combo in self.s.buffs:
            if self.buff_until.get(combo, -1) > self.t:
                self.buff_dialog = combo
            else:
                self.buff_until[combo] = self.t + float(self.s.buffs[combo])
                self.buff_log.append((self.t, combo, "aplicado"))
            return
        if key == "ENTER":
            self.chat_open = True
            return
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
                m.hp -= (1.0 / float(self.dg.get("boss_hits", 6))) if m.boss else self.s.damage_per_hit
                if m.boss and self.mc and self._greens_block():
                    if self.greens:
                        self.boss_hits_in_green += 1
                    m.hp = max(m.hp, 0.08)
                self.attacks_landed += 1
                self.ds = max(0.0, self.ds - self.s.ds_per_attack)
                self.attack_flash_until = self.t + 0.3
                if m.hp <= 1e-6:
                    m.alive = False
                    m.respawn_at = self.t + self.s.respawn_s
                    self.kills += 1
                    self.bosses_killed += m.boss
                    self.target = None
            else:
                self.attacks_without_target += 1

    def _kill_or_damage(self, m: SimMonster, dmg: float) -> None:
        if m.boss:
            dmg = 1.0 / float(self.dg.get("boss_hits", 6)) * 2  # habilidade = 2 golpes
        elif self.s.hitkill_anim_s > 0 and m.mid not in self.s.tanky_ids:
            if m.dying_at is None:
                m.dying_at = self.t + self.s.hit_delay_s
            return
        m.hp -= dmg
        if m.boss and self.mc and self._greens_block():
            m.hp = max(m.hp, 0.08)
        if m.hp <= 1e-6 and m.alive:
            m.alive = False
            m.respawn_at = self.t + self.s.respawn_s
            self.kills += 1
            self.bosses_killed += m.boss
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
        if self.dg is not None and self.t < self.loading_until:
            return self._loading_frame()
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
            if m.boss:  # chefe: grande, sem a barrinha laranja de nome
                cv2.ellipse(img, (sx, sy), (int(60 * u), int(50 * u)), 0, 0, 360, (90, 140, 60), -1)
                cv2.ellipse(img, (sx, sy), (int(60 * u), int(50 * u)), 0, 0, 360, (30, 50, 20), 3)
                continue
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
        if self.mc:
            self._draw_mechanics(img)
        cv2.ellipse(img, (W // 2, H // 2), (int(16 * u), int(30 * u)), 0, 0, 360, (200, 120, 30), -1)
        if self.mc:
            self._draw_marker(img)
        if self.s.effects:
            self._effects(img)
        self._ui(img)
        if self.dg is not None and self.button_visible():
            self._draw_button(img)
        if self.buff_dialog is not None:
            self._draw_buff_dialog(img)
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

    def _draw_buff_dialog(self, img: np.ndarray) -> None:
        H, W = img.shape[:2]
        k = W / 1024
        x, y = int(0.41 * W), int(0.24 * H)
        cv2.rectangle(img, (x, y), (x + int(190 * k), y + int(85 * k)), (60, 30, 10), -1)
        cv2.putText(img, "Notice", (x + int(75 * k), y + int(14 * k)), cv2.FONT_HERSHEY_SIMPLEX, 0.4 * k,
                    (230, 230, 230), 1, cv2.LINE_AA)
        cv2.putText(img, "Same Buff is already effected.", (x + int(12 * k), y + int(34 * k)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.38 * k, (40, 230, 60), 1, cv2.LINE_AA)
        cv2.putText(img, "Do you want to change the Buff", (x + int(10 * k), y + int(48 * k)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.38 * k, (40, 230, 60), 1, cv2.LINE_AA)
        self.buff_dialog_box = (x + int(8 * k), y + int(22 * k), int(175 * k), int(30 * k))

    def _plate(self, img: np.ndarray) -> None:
        """Placa azul-marinho com o nome, acima da barra do alvo (como no DMO)."""
        H, W = img.shape[:2]
        r = self.cfg.target_panel.roi
        x1, x2 = int(r[0] * W), int(r[2] * W)
        y1 = int(r[1] * H)
        cv2.rectangle(img, (x1, max(0, y1 - int(0.021 * H))), (x2, max(0, y1 - int(0.002 * H))), (75, 38, 18), -1)

    def _ui(self, img: np.ndarray) -> None:
        b = self.cfg.bars
        self._bar(img, b.digimon_hp.roi, self.hp / 100.0, self.HP_ROWS, f"{int(self.hp * 400)} / 40000")
        self._bar(img, b.digimon_ds.roi, self.ds / 100.0, self.DS_ROWS, f"{int(self.ds * 110)} / 11000")
        if self.target is not None:
            if self.target[0] == "m":
                m = self._target_monster()
                if m is not None and m.alive:
                    self._plate(img)
                    self._bar(img, self.cfg.target_panel.roi, m.hp, self.HP_ROWS, f"{int(m.hp * 100)} %")
            else:
                self._plate(img)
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
