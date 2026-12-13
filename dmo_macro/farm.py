"""Máquina de estados do farm (Etapa 1).

Um único laço executa um estado por vez, então combate, busca e
movimentação nunca acontecem ao mesmo tempo. Cada transição é registrada
com o motivo. Pausa/parada são pedidas por ControlFlags (thread-safe) e
verificadas em todas as esperas; teclas são sempre liberadas em pausa,
erro e parada.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from .capture import CaptureError, validate_frame
from .captcha.detector import CaptchaDetector, CaptchaMatch, crop_box
from .captcha.ocr import OcrEngine, OcrResult
from .input_backend import InputBackend, InputError
from .items import ItemManager
from .skills import SkillManager
from .logging_setup import get_logger
from .navigation import PatrolPlanner, PositionEstimator
from .buffs import BuffManager
from .logging_setup import session_dir
from .vision.button import ButtonFinder
from .vision.debug import annotate
from .vision.hp import HPMonitor
from .vision.monsters import MonsterDetector
from .vision.motion import MotionEstimator, similarity
from .vision.target import TargetValidator
from .vision.tracker import CandidateTracker

log = get_logger("farm")


class State(str, Enum):
    INITIALIZING = "INITIALIZING"
    SEARCHING_TARGET = "SEARCHING_TARGET"
    SELECTING_TARGET = "SELECTING_TARGET"
    ATTACKING = "ATTACKING"
    CHECKING_HP = "CHECKING_HP"
    PATROLLING = "PATROLLING"
    PAUSED = "PAUSED"
    CAPTCHA_DETECTED = "CAPTCHA_DETECTED"
    DUNGEON_REENTER = "DUNGEON_REENTER"
    DUNGEON_LOADING = "DUNGEON_LOADING"
    ERROR = "ERROR"
    STOPPED = "STOPPED"


class PauseRequested(Exception):
    pass


class StopRequested(Exception):
    pass


class FatalCaptureError(RuntimeError):
    pass


class FocusLost(Exception):
    pass


class CaptchaDetected(Exception):
    pass


@dataclass
class CaptchaInfo:
    """Estado do desafio atual, lido pela interface."""
    detected_at: float
    detected_wall: str
    match: CaptchaMatch
    dialog: np.ndarray | None
    chars: np.ndarray | None
    ocr: OcrResult | None = None
    ocr_running: bool = False
    visible: bool = True
    ready: bool = False            # desafio fechado e estado do jogo validado
    message: str = "CAPTCHA aberto — responda no jogo"
    images: list = field(default_factory=list)
    capture_error: str = ""


class ControlFlags:
    """Sinais de controle compartilhados entre a interface/atalhos e o farm."""

    def __init__(self) -> None:
        self._pause = threading.Event()
        self._stop = threading.Event()
        self._captcha_ok = threading.Event()
        self.pause_reason = ""

    def pause(self, reason: str = "usuário") -> None:
        self.pause_reason = reason
        self._pause.set()

    def resume(self) -> None:
        self.pause_reason = ""
        self._pause.clear()

    def toggle_pause(self) -> bool:
        if self._pause.is_set():
            self.resume()
            return False
        self.pause("usuário")
        return True

    def stop(self) -> None:
        self._stop.set()

    def authorize_captcha_resume(self) -> None:
        """Autorização explícita do usuário para retomar depois de um CAPTCHA."""
        self._captcha_ok.set()

    def take_captcha_authorization(self) -> bool:
        ok = self._captcha_ok.is_set()
        self._captcha_ok.clear()
        return ok

    @property
    def paused(self) -> bool:
        return self._pause.is_set()

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()


class FarmBot:
    def __init__(self, cfg, source, inp: InputBackend, clock, control: ControlFlags | None = None,
                 on_init: Callable[[], None] | None = None, focus_fn: Callable[[], bool] | None = None):
        self.cfg = cfg
        self.source = source
        self.inp = inp
        self.clock = clock
        self.control = control or ControlFlags()
        self.on_init = on_init
        self.focus_fn = focus_fn
        self.waiting_focus = False
        self.unanswered_tabs = 0
        self.waiting_respawn = False
        self.last_activity_t = 0.0
        self.last_probe_t = -1e9
        self.keys = {k: str(v).upper() for k, v in cfg["keys"].items()}

        self.detector = MonsterDetector(cfg.monster_detection)
        self.tracker = CandidateTracker(cfg.tracker.max_match_dist_frac, cfg.tracker.min_hits, cfg.tracker.max_missed)
        self.validator = TargetValidator(cfg.target_panel, cfg.target_profiles)
        self.hp = HPMonitor(cfg.hp, cfg.bars.digimon_hp)
        self.items = ItemManager(cfg["items"], cfg.bars, inp, self.wait, cfg.input.get("key_press_duration_s", 0.05))
        self.buffs = BuffManager(cfg.get("buffs"), inp, self.wait, self.clock.now, self._grab_plain,
                                 cfg.input.get("key_press_duration_s", 0.05))
        self.last_buff_check = -1e9
        self.motion = MotionEstimator(cfg.motion.roi, cfg.motion.get("downscale", 0.35),
                                      cfg.motion.get("min_response", 0.08))
        self.estimator = PositionEstimator(cfg.navigation)
        self.planner = PatrolPlanner(cfg.navigation, self.estimator)

        self.state = State.INITIALIZING
        self.state_listeners: list[Callable[[State, State, str], None]] = []
        self.origin_frame: np.ndarray | None = None
        self.target_validated = False
        self.select_attempts = cfg.targeting.max_tab_attempts
        self.select_fail_state = State.PATROLLING
        self.no_candidate_frames = 0
        self.capture_failures = 0
        self.error_kind = ""
        self.error_recoveries = 0
        self.last_tab_t = -1e9
        self.last_attack_t = -1e9
        self.last_hp_check_t = -1e9
        self.combat_start_t = 0.0
        self.target_lost_frames = 0
        self.last_target_hp = 1.0
        self.last_target_conf = 1.0
        self.avoid_target_hp: float | None = None  # HP do alvo abandonado (troca por queda de HP)
        self.last_debug_save = -1e9
        self.last_frame: np.ndarray | None = None
        self.last_tracks = []
        self.stats = {"tabs": 0, "tab_valid": 0, "tab_invalid": 0, "attacks": 0, "combats": 0,
                      "combats_ended": 0, "target_switches_hp": 0, "patrol_steps": 0, "blocked_steps": 0,
                      "capture_failures": 0, "transitions": 0, "attack_without_target_blocked": 0,
                      "boundary_returns": 0, "items_used": 0, "focus_waits": 0,
                      "hitkill_switches": 0, "dying_skipped": 0, "no_hit_switches": 0,
                      "respawn_waits": 0, "respawn_probes": 0}
        self.hk_peak = 100.0
        self.hk_last = 100.0
        self.hk_streak = 0
        self.hk_attacks = 0
        self.kill_times: list[float] = []
        self.captcha_detector = CaptchaDetector(cfg.captcha)
        self.ocr = OcrEngine(cfg.captcha.ocr.get("charset", ""), cfg.captcha.ocr.get("upscale", 3.0),
                             beta=bool(cfg.captcha.ocr.get("beta", False)))
        self.captcha: CaptchaInfo | None = None
        self.captcha_history: list[CaptchaInfo] = []
        self._captcha_last_check = -1e9
        self._captcha_streak = 0
        self._captcha_gone = 0
        self.stats["captchas"] = 0
        self.stats["skills_used"] = 0
        self.skills = SkillManager(cfg.combat.get("skills"), self.keys["attack"])
        self.max_distance_seen = 0.0
        # dungeon
        self.dg_kills = 0
        self.dg_runs = 0
        self.dg_walk_steps = 0
        self.dg_tabbed = False
        self.dg_last_kill_t = -1e9
        self.dg_run_start_t = 0.0
        self.dg_last_btn_check = -1e9
        self.dg_btn: tuple[int, int] | None = None
        self.dg_clicks = 0
        self.dg_load_phase = ""
        self.dg_load_start = 0.0
        self.dg_run_times: list[float] = []
        self.dg_doubt_frames = 0
        self.debug_saved = 0
        self.dg_idle_since = 0.0
        self.last_valid_t = -1e9
        self._dg_finder = None
        self._dg_finder_key = None
        self.stats.update({"dungeon_bosses": 0, "dungeon_runs": 0, "dungeon_walk_steps": 0, "dungeon_clicks": 0})
        self._handlers = {
            State.INITIALIZING: self._st_initializing,
            State.SEARCHING_TARGET: self._st_searching,
            State.SELECTING_TARGET: self._st_selecting,
            State.ATTACKING: self._st_attacking,
            State.CHECKING_HP: self._st_checking_hp,
            State.PATROLLING: self._st_patrolling,
            State.PAUSED: self._st_paused,
            State.ERROR: self._st_error,
            State.DUNGEON_REENTER: self._st_dungeon_reenter,
            State.DUNGEON_LOADING: self._st_dungeon_loading,
        }

    @property
    def dungeon(self) -> bool:
        return bool((self.cfg.get("dungeon") or {}).get("enabled"))

    @property
    def hitkill(self) -> bool:
        # na dungeon os chefes têm muita vida: nunca troca de alvo no meio da luta
        return self.cfg.combat.mode == "hitkill" and not self.dungeon

    # ================================================================ infra
    # ================================================================ configuração ao vivo
    RESTART_SECTIONS = {"window": "janela/captura", "input": "método de envio de teclas",
                        "hotkeys": "atalhos do macro"}

    def request_config(self, cfg) -> None:
        """Pede para aplicar uma configuração nova. É aplicada pela própria thread do farm,
        no início do próximo passo (sem condição de corrida)."""
        self._pending_cfg = cfg

    def _apply_pending_config(self) -> None:
        cfg = getattr(self, "_pending_cfg", None)
        if cfg is None:
            return
        self._pending_cfg = None
        from .config import to_plain
        from .vision.bars import BarReader
        old = self.cfg
        restart = [lbl for sec, lbl in self.RESTART_SECTIONS.items()
                   if to_plain(old.get(sec)) != to_plain(cfg.get(sec))]
        self.cfg = cfg
        self.keys = {k: str(v).upper() for k, v in cfg["keys"].items()}
        self.detector = MonsterDetector(cfg.monster_detection)
        self.tracker.max_match_dist_frac = cfg.tracker.max_match_dist_frac
        self.tracker.min_hits, self.tracker.max_missed = cfg.tracker.min_hits, cfg.tracker.max_missed
        self.validator = TargetValidator(cfg.target_panel, cfg.target_profiles)
        self.hp.cfg = cfg.hp
        self.hp.reader = BarReader(cfg.bars.digimon_hp)
        self.motion.roi = cfg.motion.roi
        self.estimator.cfg = cfg.navigation
        self.planner.cfg = cfg.navigation
        self.planner.order = self.planner._build_order()
        self.captcha_detector = CaptchaDetector(cfg.captcha)
        oc = cfg.captcha.ocr
        if (oc.get("charset", ""), oc.get("upscale", 3.0), bool(oc.get("beta"))) != \
                (self.ocr.charset, self.ocr.upscale, self.ocr.beta):
            self.ocr = OcrEngine(oc.get("charset", ""), oc.get("upscale", 3.0), beta=bool(oc.get("beta", False)))
        # itens: preserva recarga/verificação de regras que continuam iguais (mesma barra e atalho)
        old_items = self.items
        self.items = ItemManager(cfg["items"], cfg.bars, self.inp, self.wait,
                                 cfg.input.get("key_press_duration_s", 0.05))
        self.items.last_global = old_items.last_global
        prev = {(r.get("bar"), str(r.get("key")).upper()): st for r, st in zip(old_items.rules, old_items.states)}
        for i, r in enumerate(self.items.rules):
            st = prev.get((r.get("bar"), str(r.get("key")).upper()))
            if st is not None:
                st.disabled = False  # regra editada/salva de novo: volta a valer
                st.ineffective = 0
                self.items.states[i] = st
        # habilidades: preserva a recarga em andamento de quem tem o mesmo atalho
        old_sk = self.skills
        ready = {str(s.get("key")).upper(): old_sk.ready_at[i] for i, s in enumerate(old_sk.skills)
                 if i in old_sk.ready_at}
        self.skills = SkillManager(cfg.combat.get("skills"), self.keys["attack"])
        self.skills.last_skill_t = old_sk.last_skill_t
        for i, s in enumerate(self.skills.skills):
            if str(s.get("key")).upper() in ready:
                self.skills.ready_at[i] = ready[str(s.get("key")).upper()]
        last = dict(self.buffs.last)
        self.buffs = BuffManager(cfg.get("buffs"), self.inp, self.wait, self.clock.now, self._grab_plain,
                                 cfg.input.get("key_press_duration_s", 0.05))
        self.buffs.last.update(last)
        self.stats["config_reloads"] = self.stats.get("config_reloads", 0) + 1
        rules = ", ".join(f"{r.get('name')}: {r.get('key')} abaixo de {float(r.get('below_pct', 0)):g}%"
                          for r in self.items.rules if r.get("enabled")) or "nenhum item ativo"
        log.info("configuração aplicada ao macro em execução (itens: %s)", rules)
        if restart:
            log.warning("estas mudanças só valem depois de Parar e Iniciar de novo: %s", ", ".join(restart))

    # ================================================================ buffs
    BUFF_SAFE = ("SEARCHING_TARGET", "SELECTING_TARGET", "ATTACKING", "PATROLLING", "CHECKING_HP")

    def _grab_plain(self):
        try:
            f = validate_frame(self.source.grab(), self.cfg.window.get("black_frame_threshold", 6.0))
            self.last_frame = f
            return f
        except CaptureError:
            return None

    def _maybe_buffs(self) -> bool:
        """Renova os buffs na hora certa, só em momentos seguros (nunca com CAPTCHA, pausa ou carregando)."""
        if self.state.value not in self.BUFF_SAFE or not self.buffs.cfg.get("enabled"):
            return False
        now = self.clock.now()
        if now - self.last_buff_check < float(self.buffs.cfg.get("check_every_s", 5.0)):
            return False
        self.last_buff_check = now
        if not self.buffs.due(now):
            return False
        if not self.buffs.finder().ready:
            if not getattr(self, "_buff_warned", False):
                self._buff_warned = True
                log.warning("buffs: imagem do aviso 'Same Buff is already effected' não encontrada (%s) — "
                            "buffs desligados (sem ela o Enter abriria o chat). Capture-a na aba Buffs",
                            self.buffs.cfg.get("confirm_template"))
            return False
        n = self.buffs.run_due()
        self.stats["buffs_used"] = self.buffs.used
        self.stats["buffs_renewed"] = self.buffs.confirmed
        if n:
            log.info("buffs: próxima renovação — %s", self.buffs.summary())
        return n > 0

    def _patrol_allowed(self) -> tuple[bool, str]:
        nav = self.cfg.navigation
        if not nav.get("enabled", True):
            return False, "patrulha desligada"
        wait = float(nav.get("patrol_after_idle_s", 0.0))
        idle = self.clock.now() - self.last_activity_t
        if idle < wait:
            return False, f"esperando respawn ({idle:.0f}/{wait:.0f}s sem monstros)"
        return True, ""

    def transition(self, new: State, reason: str, quiet: bool = False) -> None:
        if new == State.PATROLLING:
            ok, why = self._patrol_allowed()
            if not ok:
                new = State.SEARCHING_TARGET
                reason = f"{reason} — {why}: aguardando no lugar"
                if not self.waiting_respawn:
                    self.waiting_respawn = True
                    self.stats["respawn_waits"] += 1
                    log.info("sem monstros — %s; o personagem fica parado e faz um TAB a cada %.1fs",
                             why, float(self.cfg.navigation.get("respawn_probe_s", 1.5)))
                quiet = True
        old = self.state
        if new in (State.PAUSED, State.ERROR, State.STOPPED):
            self.inp.release_all()
        self.state = new
        self.stats["transitions"] += 1
        (log.debug if quiet else log.info)("estado %s → %s | %s", old.value, new.value, reason)
        for fn in self.state_listeners:
            try:
                fn(old, new, reason)
            except Exception:
                log.exception("erro em ouvinte de estado")

    def _focus_guard_on(self) -> bool:
        return bool(self.cfg.input.get("pause_when_unfocused")) and self.focus_fn is not None

    def _focused(self) -> bool:
        try:
            return bool(self.focus_fn())
        except Exception:
            return True

    def wait(self, seconds: float) -> None:
        """Espera interrompível por pausa/parada (e perda de foco, se configurado)."""
        end = self.clock.now() + max(0.0, seconds)
        while True:
            if self.control.stopped:
                raise StopRequested()
            if self.control.paused:
                raise PauseRequested()
            if self._focus_guard_on() and not self._focused():
                raise FocusLost()
            remaining = end - self.clock.now()
            if remaining <= 1e-6:
                return
            self.clock.sleep(min(0.05, remaining))

    def grab(self, detect: bool = True) -> np.ndarray:
        c = self.cfg
        while True:
            try:
                frame = validate_frame(self.source.grab(), c.window.get("black_frame_threshold", 6.0))
                if self.capture_failures:
                    log.info("captura restabelecida após %d falha(s)", self.capture_failures)
                self.capture_failures = 0
                self.last_frame = frame
                self._maybe_save_debug(frame)
                if detect:
                    self._check_captcha(frame)
                    self._use_items(frame)
                return frame
            except CaptureError as exc:
                self.capture_failures += 1
                self.stats["capture_failures"] += 1
                log.warning("falha de captura %d/%d: %s", self.capture_failures,
                            c.recovery.max_capture_failures, exc)
                self.inp.release_all()
                if self.capture_failures >= c.recovery.max_capture_failures:
                    raise FatalCaptureError(str(exc)) from exc
                self.wait(0.3)

    # ================================================================ CAPTCHA
    def _check_captcha(self, frame: np.ndarray) -> None:
        cc = self.cfg.captcha
        if not cc.get("enabled", True) or not self.captcha_detector.calibrated:
            return
        if self.state in (State.CAPTCHA_DETECTED, State.STOPPED):
            return
        now = self.clock.now()
        if now - self._captcha_last_check < float(cc.get("check_interval_s", 0.5)):
            return
        self._captcha_last_check = now
        m = self.captcha_detector.detect(frame)
        if not m.found:
            if self._captcha_streak:
                log.info("possível CAPTCHA não confirmado (%s)", m.detail)
            self._captcha_streak = 0
            return
        self._captcha_streak += 1
        log.info("CAPTCHA: sinais encontrados (%d/%d) — %s", self._captcha_streak,
                 int(cc.get("confirm_detections", 2)), m.detail)
        if self._captcha_streak >= int(cc.get("confirm_detections", 2)):
            self._captcha_streak = 0
            self._open_captcha(frame, m)
            raise CaptchaDetected()

    def _dialog_box(self, frame, m: CaptchaMatch):
        boxes = [h.box for h in m.hits] + ([m.char_box] if m.char_box else [])
        x1 = min(b[0] for b in boxes)
        y1 = min(b[1] for b in boxes)
        x2 = max(b[0] + b[2] for b in boxes)
        y2 = max(b[1] + b[3] for b in boxes)
        pad = int(20 * m.scale)
        return (max(0, x1 - pad), max(0, y1 - pad), min(frame.shape[1], x2 + pad) - max(0, x1 - pad),
                min(frame.shape[0], y2 + pad) - max(0, y1 - pad))

    def _open_captcha(self, frame: np.ndarray, m: CaptchaMatch) -> None:
        self.inp.release_all()  # 1) solta tudo imediatamente
        dialog = crop_box(frame, self._dialog_box(frame, m))
        chars = crop_box(frame, m.char_box) if m.char_box else None
        info = CaptchaInfo(self.clock.now(), time.strftime("%H:%M:%S"), m, dialog, chars)
        self.captcha = info
        self.captcha_history.append(info)
        self.stats["captchas"] += 1
        self._captcha_gone = 0
        log.warning("CAPTCHA DETECTADO — farm interrompido, teclas liberadas. %s", m.detail)
        if self.cfg.captcha.get("save_images", True):
            try:
                out = session_dir("captcha", self.cfg.logging.dir)
                stamp = time.strftime("%Y%m%d_%H%M%S")
                # o desafio inteiro vai em JPEG (só para conferir depois); os caracteres ficam em PNG,
                # pequenos e sem perdas (é o que o OCR lê)
                for name, img, ext, opts in (("desafio", dialog, "jpg", [cv2.IMWRITE_JPEG_QUALITY, 90]),
                                             ("caracteres", chars, "png", [])):
                    if img is not None and img.size:
                        p = out / f"{stamp}_{name}.{ext}"
                        cv2.imwrite(str(p), img, opts)  # só o recorte do desafio, não a tela inteira
                        info.images.append(str(p))
                log.info("imagens do desafio salvas: %s", ", ".join(info.images))
            except Exception as exc:
                log.error("não foi possível salvar as imagens do CAPTCHA: %s", exc)
        if chars is not None and self.cfg.captcha.ocr.get("enabled", True):
            info.ocr_running = True

            def run_ocr():
                try:
                    info.ocr = self.ocr.read(chars)
                    r = info.ocr
                    if r.available:
                        log.info("leitura sugerida do CAPTCHA (ddddocr): '%s' — %s", r.text, r.detail)
                    else:
                        log.warning("OCR não disponível: %s", r.detail)
                except Exception as exc:
                    info.ocr = OcrResult(False, "", 0.0, [], f"erro no OCR: {exc}")
                    log.error("erro no OCR: %s", exc)
                finally:
                    info.ocr_running = False
            threading.Thread(target=run_ocr, name="ocr", daemon=True).start()

    def _st_captcha(self) -> None:
        """Farm parado: nenhuma tecla é enviada. Acompanha o desafio, valida o jogo quando ele
        fecha e só retoma com autorização explícita do usuário."""
        info = self.captcha
        cc = self.cfg.captcha
        try:
            frame = validate_frame(self.source.grab(), self.cfg.window.get("black_frame_threshold", 6.0))
            if info.capture_error:
                log.info("captura restabelecida durante o CAPTCHA")
            info.capture_error = ""
        except CaptureError as exc:
            if not info.capture_error:
                log.error("falha de captura durante o CAPTCHA — permanecendo pausado: %s", exc)
            info.capture_error = str(exc)
            info.ready = False
            info.message = f"Falha de captura: {exc} — o macro continua pausado"
            self.control.take_captcha_authorization()
            self.clock.sleep(0.5)
            return
        m = self.captcha_detector.detect(frame)
        if m.found:
            self._captcha_gone = 0
            if not info.visible:
                log.warning("CAPTCHA visível novamente")
            info.visible, info.ready = True, False
            info.message = "CAPTCHA aberto — responda no jogo"
        else:
            self._captcha_gone += 1
            if info.visible and self._captcha_gone >= int(cc.get("disappear_confirm", 3)):
                info.visible = False
                log.info("CAPTCHA desapareceu da tela — aguardando validação e sua autorização para retomar")
            if not info.visible:
                hp = self.hp.reader.read(frame)
                if hp.ok:
                    if not info.ready:
                        log.info("estado do jogo validado (captura ok, HP do Digimon legível: %.0f%%)", hp.pct)
                    info.ready = True
                    info.message = "Desafio fechado e jogo validado — autorize a retomada"
                else:
                    info.ready = False
                    info.message = f"Desafio fechado, mas o estado do jogo não foi validado: {hp.detail}"
        if self.control.take_captcha_authorization():
            if info.ready:
                log.info("retomada AUTORIZADA pelo usuário após o CAPTCHA (%.0fs depois da detecção)",
                         self.clock.now() - info.detected_at)
                self.captcha = None
                self.target_validated = False
                self.unanswered_tabs = 0
                self.motion.reset()
                self.tracker.reset()
                self.hp.reset_baseline()
                self._captcha_last_check = self.clock.now()
                self.transition(State.SEARCHING_TARGET, "retomada autorizada pelo usuário após CAPTCHA")
                return
            log.warning("retomada recusada: %s", info.message)
        self.clock.sleep(0.25)

    def _use_items(self, frame: np.ndarray) -> None:
        if self.state in (State.PAUSED, State.ERROR, State.STOPPED, State.INITIALIZING,
                          State.DUNGEON_REENTER, State.DUNGEON_LOADING):
            return
        used = self.items.check(frame, self.clock.now())
        self.stats["items_used"] += len(used)

    def observe(self, frame: np.ndarray, shift=(0.0, 0.0)):
        dets = self.detector.detect(frame)
        tracks = self.tracker.update(dets, frame.shape, shift)
        self.last_tracks = tracks
        if tracks:
            log.debug("candidatos confirmados: %s",
                      ", ".join(f"#{t.track_id}({t.cx:.0f},{t.cy:.0f}) conf={t.confidence:.2f}" for t in tracks))
        return tracks

    def _maybe_save_debug(self, frame: np.ndarray) -> None:
        lc = self.cfg.logging
        if not lc.get("save_debug_frames"):
            return
        now = self.clock.now()
        if now - self.last_debug_save < lc.get("debug_frame_every_s", 5.0):
            return
        self.last_debug_save = now
        limit = int(lc.get("max_debug_frames", 300) or 0)
        if limit and self.debug_saved >= limit:
            if self.debug_saved == limit:
                log.info("capturas anotadas: limite de %d nesta sessão atingido — parei de salvar", limit)
                self.debug_saved += 1
            return
        out = session_dir("frames", lc.dir)
        img = annotate(frame, self.cfg, self.last_tracks, state=self.state.value)
        # JPEG: ~10x menor que PNG e suficiente para conferir o que aconteceu
        cv2.imwrite(str(out / f"{time.strftime('%Y%m%d_%H%M%S')}_{self.debug_saved:04d}_{self.state.value}.jpg"), img,
                    [cv2.IMWRITE_JPEG_QUALITY, int(lc.get("debug_jpeg_quality", 80))])
        self.debug_saved += 1

    # ================================================================ laço
    def step(self) -> None:
        """Executa um estado (um 'tick')."""
        self._apply_pending_config()
        if self.control.stopped:
            self.transition(State.STOPPED, "parada solicitada")
            return
        if self.control.paused and self.state not in (State.PAUSED, State.STOPPED, State.CAPTCHA_DETECTED):
            self.transition(State.PAUSED, f"pausa solicitada ({self.control.pause_reason})")
            return
        if self.state == State.CAPTCHA_DETECTED:
            try:
                self._st_captcha()
            except Exception as exc:  # nunca sair do estado de CAPTCHA por erro
                log.exception("erro durante o CAPTCHA (permanecendo pausado): %s", exc)
                self.clock.sleep(0.5)
            return
        if self._focus_guard_on() and self.state not in (State.PAUSED, State.STOPPED, State.INITIALIZING):
            if not self._focused():
                self._enter_focus_wait()
                self.clock.sleep(0.25)
                return
            if self.waiting_focus:
                self.waiting_focus = False
                self.target_validated = False
                self.motion.reset()
                self.tracker.reset()
                self.unanswered_tabs = 0
                self.transition(State.SEARCHING_TARGET, "jogo voltou ao primeiro plano — retomando")
                return
        if self._maybe_buffs():
            return
        try:
            self._handlers[self.state]()
        except CaptchaDetected:
            self.inp.release_all()
            self.transition(State.CAPTCHA_DETECTED, "CAPTCHA detectado — ataque e patrulha interrompidos")
        except FocusLost:
            self._enter_focus_wait()
        except PauseRequested:
            self.transition(State.PAUSED, f"pausa solicitada ({self.control.pause_reason})")
        except StopRequested:
            self.transition(State.STOPPED, "parada solicitada")
        except FatalCaptureError as exc:
            self.error_kind = "capture"
            self.transition(State.ERROR, f"captura falhou repetidamente: {exc}")
        except InputError as exc:
            self.error_kind = "focus" if "primeiro plano" in str(exc) else "input"
            self.transition(State.ERROR, f"falha de entrada: {exc}")
        except Exception as exc:  # erro inesperado: recuperação controlada
            log.exception("erro inesperado no estado %s", self.state.value)
            self.error_kind = "unexpected"
            self.transition(State.ERROR, f"erro inesperado: {exc!r}")

    def _enter_focus_wait(self) -> None:
        if not self.waiting_focus:
            self.waiting_focus = True
            self.stats["focus_waits"] += 1
            self.inp.release_all()
            log.info("jogo fora do primeiro plano: aguardando (nenhuma tecla é enviada até ele voltar)")

    def run(self, max_time: float | None = None, until: Callable[["FarmBot"], bool] | None = None) -> None:
        start = self.clock.now()
        log.info("farm iniciado (backend de entrada: %s)", type(self.inp).__name__)
        try:
            while self.state != State.STOPPED:
                if max_time is not None and self.clock.now() - start >= max_time:
                    self.transition(State.STOPPED, f"tempo limite de {max_time:.0f}s atingido")
                    break
                if until is not None and until(self):
                    self.transition(State.STOPPED, "condição de parada atingida")
                    break
                self.step()
        finally:
            released = self.inp.release_all()
            log.info("farm encerrado | teclas soltas no encerramento: %s | estatísticas: %s",
                     released or "nenhuma", self.stats)

    # ================================================================ estados
    def _st_initializing(self) -> None:
        if self.on_init:
            self.on_init()
        frame = self.grab()
        h, w = frame.shape[:2]
        c = self.cfg.window
        if w < c.get("min_width", 640) or h < c.get("min_height", 480):
            raise FatalCaptureError(f"resolução da captura {w}x{h} abaixo do mínimo configurado")
        self.origin_frame = frame.copy()
        self.last_activity_t = self.clock.now()
        self.dg_run_start_t = self.clock.now()
        self.dg_idle_since = self.clock.now()
        if self.dungeon:
            dg = self.cfg.dungeon
            log.info("modo DUNGEON: %d chefe(s) por entrada, Re-Enter por %s%s", int(dg.bosses),
                     "imagem do botão" if dg.reenter.get("method") != "posicao" else "posição fixa",
                     "" if dg.reenter.get("method") == "posicao" or self._reenter_finder().ready
                     else " — ATENÇÃO: imagem do botão Re-Enter ainda não cadastrada")
        self.estimator.reset_origin()
        self.motion.reset()
        self.tracker.reset()
        self.target_validated = False
        log.info("CAPTCHA: %s", self.captcha_detector.status())
        log.info("captura validada: %dx%d, brilho médio %.1f; ponto de referência do ninho definido",
                 w, h, float(frame.mean()))
        self.transition(State.SEARCHING_TARGET, "janela e captura validadas")

    def _st_searching(self) -> None:
        if self.dungeon:
            return self._st_dungeon_search()
        frame = self.grab()
        self.hp.read(frame, self.clock.now())
        tracks = self.observe(frame)
        if tracks:
            self.last_activity_t = self.clock.now()
            best = max(tracks, key=lambda t: t.confidence)
            self.no_candidate_frames = 0
            self.select_attempts = self.cfg.targeting.max_tab_attempts
            self.select_fail_state = State.PATROLLING
            self.transition(State.SELECTING_TARGET,
                            f"{len(tracks)} candidato(s) visual(is); melhor #{best.track_id} conf={best.confidence:.2f}")
            return
        self.no_candidate_frames += 1
        if self.no_candidate_frames >= self.cfg.timing.search_frames_before_patrol:
            self.no_candidate_frames = 0
            if self._patrol_allowed()[0]:
                self.transition(State.PATROLLING,
                                f"nenhum candidato em {self.cfg.timing.search_frames_before_patrol} capturas")
                return
            # sem patrulha: fica no lugar e testa com um TAB de vez em quando (monstro fora da tela/da detecção)
            now = self.clock.now()
            if not self.waiting_respawn:
                self.waiting_respawn = True
                self.stats["respawn_waits"] += 1
                log.info("sem monstros — %s; o personagem fica parado e faz um TAB a cada %.1fs",
                         self._patrol_allowed()[1], float(self.cfg.navigation.get("respawn_probe_s", 1.5)))
            if now - self.last_probe_t >= float(self.cfg.navigation.get("respawn_probe_s", 1.5)):
                self.last_probe_t = now
                self.stats["respawn_probes"] += 1
                self.select_attempts = max(1, int(self.cfg.targeting.max_tab_attempts_after_step))
                self.select_fail_state = State.SEARCHING_TARGET
                self.transition(State.SELECTING_TARGET, "aguardando respawn: TAB de verificação", quiet=True)
                return
        self.wait(self.cfg.timing.loop_interval_s)

    def _st_selecting(self) -> None:
        t = self.cfg.timing
        hitkill = self.hitkill
        hk = self.cfg.combat.hitkill
        attempts = max(1, int(self.select_attempts)) + (int(hk.get("extra_tab_attempts", 3)) if hitkill else 0)
        for i in range(1, attempts + 1):
            since = self.clock.now() - self.last_tab_t
            if since < t.tab_interval_s:
                self.wait(t.tab_interval_s - since)
            self.inp.tap(self.keys["target"], self.wait, self.cfg.input.get("key_press_duration_s", 0.05))
            self.last_tab_t = self.clock.now()
            self.stats["tabs"] += 1
            self.wait(t.after_tab_s)
            frame = self.grab()
            ts = self.validator.read(frame)
            log.info("TAB %d/%d → %s | presente=%s válido=%s conf=%.2f hp_alvo=%.0f%%",
                     i, attempts, ts.reason, ts.present, ts.valid, ts.confidence, ts.hp_fraction * 100)
            if ts.present:
                self.unanswered_tabs = 0
            elif self.last_tracks:
                self.unanswered_tabs += 1
                limit = int(self.cfg.targeting.get("max_unanswered_tabs", 0) or 0)
                if limit and self.unanswered_tabs >= limit:
                    reason = (f"o jogo não respondeu a {self.unanswered_tabs} TABs seguidos com monstros visíveis "
                              f"— provavelmente não está recebendo as teclas (sem foco?). Veja 'Diagnóstico de "
                              f"segundo plano' na aba Janela e entrada")
                    log.warning(reason)
                    self.control.pause(reason)
                    self.transition(State.PAUSED, reason)
                    return
            if (ts.valid and self.avoid_target_hp is not None and i < attempts
                    and abs(ts.hp_fraction - self.avoid_target_hp) < 0.03):
                log.info("TAB %d/%d parece ter selecionado o mesmo alvo abandonado (HP %.0f%%); tentando outro",
                         i, attempts, ts.hp_fraction * 100)
                continue
            if ts.valid and hitkill and ts.hp_fraction * 100 < float(hk.get("fresh_min_hp_pct", 95.0)):
                self.wait(float(hk.get("dying_check_s", 0.12)))
                ts2 = self.validator.read(self.grab())
                if not ts2.present or ts2.hp_fraction < ts.hp_fraction - 0.005:
                    self.stats["dying_skipped"] += 1
                    log.info("TAB %d/%d caiu num alvo morrendo (HP %.0f%% → %.0f%%); próximo", i, attempts,
                             ts.hp_fraction * 100, ts2.hp_fraction * 100)
                    continue
                ts = ts2  # ferido mas não morrendo: ataca normalmente
            accept = ts.valid or (self.dungeon and ts.present and
                                  ts.confidence >= float(self.cfg.dungeon.get("accept_min_conf", 0.3)))
            if accept:
                self.avoid_target_hp = None
                self.dg_walk_steps = 0
                self.dg_doubt_frames = 0
                self.last_valid_t = self.clock.now()
                self.dg_tabbed = False
                self.last_activity_t = self.clock.now()
                if self.waiting_respawn:
                    self.waiting_respawn = False
                    log.info("monstro de volta — fim da espera pelo respawn")
                self.stats["tab_valid"] += 1
                self.hk_peak = self.hk_last = ts.hp_fraction * 100
                self.hk_streak = 0
                self.hk_attacks = 0
                self.target_validated = True
                self.combat_start_t = self.clock.now()
                self.target_lost_frames = 0
                self.last_target_hp = ts.hp_fraction
                self.last_target_conf = ts.confidence
                self.last_attack_t = -1e9
                self.hp.reset_baseline()
                self.stats["combats"] += 1
                self.transition(State.ATTACKING, f"alvo validado (conf {ts.confidence:.2f})")
                return
            self.stats["tab_invalid"] += 1
        self.target_validated = False
        self.avoid_target_hp = None
        self.transition(self.select_fail_state, f"nenhum alvo válido após {attempts} TAB(s)")

    def _st_attacking(self) -> None:
        if self.hitkill and self.target_validated:
            return self._attack_hitkill()
        t = self.cfg.timing
        if not self.target_validated:
            self.stats["attack_without_target_blocked"] += 1
            self.select_attempts = self.cfg.targeting.max_tab_attempts
            self.select_fail_state = State.PATROLLING
            self.transition(State.SELECTING_TARGET, "ataque bloqueado: não há alvo validado")
            return
        now = self.clock.now()
        basic_due = now - self.last_attack_t >= t.attack_interval_s
        skill_ready = self.skills.enabled and self.skills.next_ready_in(now) <= 0
        if (basic_due or skill_ready) and self._attack_press(allow_basic=basic_due):
            self.last_attack_t = self.clock.now()

        self.wait(t.combat_poll_s)
        frame = self.grab()
        now = self.clock.now()
        self.hp.read(frame, now)
        self._verify_skills(frame, now)
        ts = self.validator.read(frame)
        if self.dungeon and self._dungeon_combat_checks(frame, now):
            return
        if ts.valid:
            self.target_lost_frames = 0
            self.dg_doubt_frames = 0
            self.last_valid_t = now
            self.last_target_hp = ts.hp_fraction
            self.last_target_conf = ts.confidence
        elif ts.present and self.dungeon and self.dg_doubt_frames < int(self.cfg.dungeon.get("doubt_frames", 30)):
            # painel do chefe na tela, mas a leitura deste quadro é duvidosa (efeito, número de dano, ícone
            # por cima da barra): continua no mesmo chefe. Apertar TAB aqui troca de alvo no DMO.
            self.target_lost_frames = 0
            self.dg_doubt_frames += 1
            self.last_target_conf = ts.confidence
        elif ts.present and not ts.valid:
            self.target_validated = False
            self.dg_doubt_frames = 0
            self.select_attempts = self.cfg.targeting.max_tab_attempts
            self.select_fail_state = State.SEARCHING_TARGET
            self.transition(State.SELECTING_TARGET, f"alvo deixou de ser válido: {ts.reason}")
            return
        else:
            self.target_lost_frames += 1
            if self.target_lost_frames >= self.cfg.targeting.target_lost_confirm_frames:
                self.target_validated = False
                self.stats["combats_ended"] += 1
                self._kill(now)
                self._dungeon_target_gone(now)
                self.tracker.reset()
                dur = now - self.combat_start_t
                self.transition(State.SEARCHING_TARGET,
                                f"combate encerrado: alvo sumiu por {self.target_lost_frames} capturas "
                                f"(último HP do alvo {self.last_target_hp * 100:.0f}%, duração {dur:.1f}s)")
                return
        timeout = float(self.cfg.dungeon.boss_timeout_s) if self.dungeon else t.combat_timeout_s
        if now - self.combat_start_t > timeout:
            self.target_validated = False
            self.select_attempts = self.cfg.targeting.max_tab_attempts
            self.select_fail_state = State.SEARCHING_TARGET if self.dungeon else State.PATROLLING
            self.transition(State.SELECTING_TARGET, f"combate excedeu {timeout:.0f}s — procurando o alvo de novo")
            return
        if now - self.last_hp_check_t >= t.hp_check_interval_s:
            self.transition(State.CHECKING_HP, "verificação periódica de HP", quiet=True)

    def _near_monsters(self, frame: np.ndarray) -> int:
        """Monstros (barrinhas de nome) perto do personagem, que fica no centro da tela."""
        h, w = frame.shape[:2]
        r = float(self.cfg.combat.skills.get("near_radius_frac", 0.2)) * float(np.hypot(w, h))
        cx, cy = w / 2.0, h / 2.0
        return sum(1 for d in self.detector.detect(frame) if np.hypot(d.center[0] - cx, d.center[1] - cy) <= r)

    def _attack_press(self, allow_basic: bool = True) -> bool:
        """Aperta a próxima habilidade pronta (ou o ataque básico). Retorna se apertou algo."""
        now = self.clock.now()
        ds = near = None
        if self.skills.enabled and self.last_frame is not None:
            if self.skills.needs_ds():
                r = self.items.readers["ds"].read(self.last_frame)
                ds = r.pct if r.ok else None
            if self.skills.needs_count() and not self.dungeon:
                near = self._near_monsters(self.last_frame)
        # na dungeon o alvo é um chefe: habilidades em área valem sempre (não há "monstros perto")
        if self.dungeon and not self._target_stable(now):
            # alvo recém-selecionado ou painel duvidoso: só o ataque básico (habilidade cara não é gasta
            # num alvo que some 0,3 s depois)
            if not allow_basic:
                return False
            self.inp.tap(self.keys["attack"], self.wait, self.cfg.input.get("key_press_duration_s", 0.05))
            self.stats["attacks"] += 1
            return True
        choice = self.skills.choose(now, ds, None if self.dungeon else near, allow_basic=allow_basic,
                                    ignore_area=self.dungeon)
        if choice is None:
            return False
        self.inp.tap(choice.key, self.wait, self.cfg.input.get("key_press_duration_s", 0.05))
        self.skills.used(choice, self.clock.now(), ds)
        if choice.is_skill:
            self.stats["skills_used"] += 1
            log.info("habilidade '%s' (%s) — %s", choice.name, choice.key, choice.reason)
        else:
            self.stats["attacks"] += 1
            log.debug("ataque básico (%s)", choice.key)
        return True

    def _target_stable(self, now: float) -> bool:
        dg = self.cfg.dungeon
        return (now - self.combat_start_t >= float(dg.get("skill_after_s", 0.5))
                and now - self.last_valid_t <= float(dg.get("skill_valid_within_s", 1.5)))

    def _verify_skills(self, frame: np.ndarray, now: float) -> None:
        if not self.skills.pending:
            return
        r = self.items.readers["ds"].read(frame)
        recent = any(rule.get("bar") == "ds" and now - st.last_use < 3.0
                     for rule, st in zip(self.items.rules, self.items.states))
        before = self.skills.not_fired
        self.skills.verify(now, r.pct if r.ok else None, recent)
        self.stats["skills_not_fired"] = self.skills.not_fired
        self.stats["skills_used"] -= self.skills.not_fired - before

    def _kill(self, now: float) -> None:
        self.kill_times.append(now)

    def _attack_hitkill(self) -> None:
        """Ataca e observa a barra do alvo em alta frequência. Barra descendo de forma
        contínua = golpe fatal → já seleciona o próximo, sem esperar a animação."""
        t = self.cfg.timing
        hk = self.cfg.combat.hitkill
        now = self.clock.now()
        basic_due = now - self.last_attack_t >= float(hk.get("reattack_s", 0.6))
        skill_ready = self.skills.enabled and self.skills.next_ready_in(now) <= 0
        if self.hk_streak == 0 and (basic_due or skill_ready):
            if self.hk_attacks >= int(hk.get("max_attacks_without_hit", 5)):
                self.stats["no_hit_switches"] += 1
                self._next_target(f"{self.hk_attacks} ataques sem acerto visível — alvo fora de alcance/bloqueado",
                                  State.PATROLLING)
                return
            if self._attack_press(allow_basic=basic_due):
                self.last_attack_t = self.clock.now()
                self.hk_attacks += 1
        self.wait(float(hk.get("poll_s", 0.05)))
        frame = self.grab()
        now = self.clock.now()
        self.hp.read(frame, now)
        self._verify_skills(frame, now)
        ts = self.validator.read(frame)
        if not ts.present:
            self.target_lost_frames += 1
            if self.target_lost_frames >= 2:
                self.stats["combats_ended"] += 1
                self._kill(now)
                self._next_target(f"barra do alvo sumiu ({now - self.combat_start_t:.1f}s)", State.PATROLLING)
            return
        self.target_lost_frames = 0
        if not ts.valid:
            self._next_target(f"alvo deixou de ser válido: {ts.reason}", State.SEARCHING_TARGET)
            return
        hp = ts.hp_fraction * 100
        if hp < self.hk_last - 0.3:
            self.hk_streak += 1
        elif hp > self.hk_last + 0.3:
            self.hk_streak = 0
            self.hk_peak = max(self.hk_peak, hp)
        else:
            self.hk_streak = 0  # barra parada: golpe comum (não fatal) ou ainda não acertou
        self.hk_last = hp
        self.last_target_hp = ts.hp_fraction
        if self.hk_streak >= int(hk.get("confirm_readings", 2)) and self.hk_peak - hp >= float(hk.get("hit_drop_pct", 4)):
            self.stats["hitkill_switches"] += 1
            self.stats["combats_ended"] += 1
            self._kill(now)
            log.info("golpe fatal confirmado (HP do alvo %.0f%% → %.0f%% e caindo, %.2fs) — próximo alvo",
                     self.hk_peak, hp, now - self.combat_start_t)
            self._next_target("hitkill", State.PATROLLING, quiet=True)
            return
        if now - self.combat_start_t > t.combat_timeout_s:
            self._next_target(f"combate excedeu {t.combat_timeout_s:.0f}s", State.PATROLLING)
            return
        if now - self.last_hp_check_t >= t.hp_check_interval_s:
            self.transition(State.CHECKING_HP, "verificação periódica de HP", quiet=True)

    def _next_target(self, reason: str, fail_state: State, quiet: bool = False) -> None:
        self.target_validated = False
        self.target_lost_frames = 0
        self.select_attempts = self.cfg.targeting.max_tab_attempts
        self.select_fail_state = fail_state
        self.transition(State.SELECTING_TARGET, reason, quiet=quiet)

    def _st_checking_hp(self) -> None:
        now = self.clock.now()
        self.last_hp_check_t = now
        ev = self.hp.evaluate(now)
        last = self.hp.last
        log.debug("HP bruto=%.1f%% suavizado=%.1f%% conf=%.2f queda=%.1f → %s",
                  last.raw_pct if last else -1, ev.smoothed_pct, last.confidence if last else 0, ev.drop_pct, ev.event)
        hc = self.cfg.hp
        if self.dungeon and (ev.event == "drop" or (ev.event == "low" and hc.on_low == "switch_target")):
            # trocar de alvo não faz sentido contra um chefe: os itens de HP cuidam disso
            self.transition(State.ATTACKING, f"dungeon: {ev.event} de HP ignorado ({ev.detail})", quiet=True)
            return
        if ev.event == "low" and hc.on_low != "ignore":
            if hc.on_low == "pause":
                self.control.pause(f"HP baixo: {ev.detail}")
                self.transition(State.PAUSED, f"HP baixo — {ev.detail}")
                return
            if hc.on_low == "stop":
                self.control.stop()
                self.transition(State.STOPPED, f"HP baixo — {ev.detail}")
                return
            self._switch_target(f"HP baixo — {ev.detail}")
            return
        if ev.event == "drop" and hc.on_drop == "switch_target":
            self._switch_target(f"queda de HP — {ev.detail}")
            return
        self.transition(State.ATTACKING, f"HP ok ({ev.smoothed_pct:.0f}%)", quiet=True)

    def _switch_target(self, reason: str) -> None:
        self.inp.release_all()
        self.target_validated = False
        self.stats["target_switches_hp"] += 1
        self.avoid_target_hp = self.last_target_hp
        self.hp.reset_baseline()
        self.select_attempts = self.cfg.targeting.max_tab_attempts
        self.select_fail_state = State.PATROLLING
        self.transition(State.SELECTING_TARGET, f"interrompendo ataque e trocando de alvo: {reason}")

    def _st_patrolling(self) -> None:
        c = self.cfg
        frame0 = self.grab()
        self.motion.update(frame0)
        plan = self.planner.plan_step(self.clock.now())
        if self.planner.returning:
            self.stats["boundary_returns"] += 1
        key = self.keys[plan.direction]
        log.info("passo de patrulha: %s (%s) por %.2fs | pos≈(%.2f, %.2f) dist=%.2f incerteza=%.2f | %s",
                 plan.direction, key, plan.duration, self.estimator.x, self.estimator.y,
                 self.estimator.distance, self.estimator.uncertainty, plan.reason)
        self.inp.key_down(key)
        try:
            self.wait(plan.duration)
        finally:
            self.inp.key_up(key)
        self.stats["patrol_steps"] += 1
        self.wait(0.10)  # deixa a câmera assentar
        frame = self.grab()
        m = self.motion.update(frame)
        reliable = self.motion.reliable(m)
        # px_per_unit é definido para uma captura de 1024 px de largura; normaliza
        norm = 1024.0 / frame.shape[1]
        shift = (m.dx * norm, m.dy * norm) if reliable else None
        res = self.estimator.apply_step(plan.direction, plan.duration, shift)
        self.planner.register_result(res)
        if res.blocked:
            self.stats["blocked_steps"] += 1
        self.max_distance_seen = max(self.max_distance_seen, self.estimator.distance)
        log.debug("movimento visual: %s | aplicado=(%.2f, %.2f) bloqueado=%s",
                  f"dx={m.dx:.1f} dy={m.dy:.1f} resp={m.response:.2f}" if m else "indisponível",
                  res.applied[0], res.applied[1], res.blocked)

        if self.origin_frame is not None and self.estimator.distance < 1.5 and self.estimator.uncertainty > 0.3:
            sim = similarity(frame, self.origin_frame, c.motion.roi)
            log.debug("semelhança com a origem: %.2f", sim)
            if sim >= c.navigation.get("origin_match_threshold", 0.55):
                self.estimator.origin_recognized()

        self.hp.read(frame, self.clock.now())
        ev = self.hp.evaluate(self.clock.now())
        if ev.event == "low" and c.hp.on_low in ("pause", "stop"):
            if c.hp.on_low == "pause":
                self.control.pause(f"HP baixo: {ev.detail}")
                self.transition(State.PAUSED, f"HP baixo durante patrulha — {ev.detail}")
            else:
                self.control.stop()
                self.transition(State.STOPPED, f"HP baixo durante patrulha — {ev.detail}")
            return

        shift_px = (m.dx, m.dy) if reliable else (0.0, 0.0)
        tracks = self.observe(frame, shift_px)
        if c.targeting.get("require_visual_candidate", False) and not tracks:
            return  # continua patrulhando
        self.select_attempts = c.targeting.max_tab_attempts if tracks else c.targeting.max_tab_attempts_after_step
        self.select_fail_state = State.PATROLLING
        self.transition(State.SELECTING_TARGET,
                        f"tentativa de TAB após passo ({len(tracks)} candidato(s) visível(is))")

    # ================================================================ dungeon
    def _dungeon_target_gone(self, now: float) -> None:
        """O chefe selecionado sumiu/morreu. Conta como vencido se a barra estava baixa."""
        if not self.dungeon:
            return
        dg = self.cfg.dungeon
        hp = self.last_target_hp * 100
        if hp > float(dg.kill_max_hp_pct):
            log.info("dungeon: o alvo saiu da seleção com %.0f%% de HP — não conta como chefe vencido", hp)
            return
        if now - self.dg_last_kill_t < 2.0:
            return
        self.dg_kills += 1
        self.dg_last_kill_t = now
        self.stats["dungeon_bosses"] += 1
        log.info("dungeon: chefe %d/%d vencido (%.0fs desde a entrada)", self.dg_kills, int(dg.bosses),
                 now - self.dg_run_start_t)

    def _reenter_finder(self) -> ButtonFinder:
        r = self.cfg.dungeon.reenter
        key = (r.get("template"), float(r.get("threshold", 0.8)), float(r.get("scale_min", 0.8)),
               float(r.get("scale_max", 1.25)))
        p = Path(str(key[0]))
        mtime = p.stat().st_mtime if p.is_file() else None
        if self._dg_finder is None or self._dg_finder_key != (key, mtime):
            self._dg_finder = ButtonFinder.from_file(*key)
            self._dg_finder_key = (key, mtime)
            self._seed_finder()
        return self._dg_finder

    def _seed_finder(self) -> None:
        """Começa a busca rápida na posição salva do botão (o centro da captura)."""
        from .vision.button import ButtonMatch
        f = self._dg_finder
        if not f.ready or self.last_frame is None:
            return
        H, W = self.last_frame.shape[:2]
        h, w = f.template.shape[:2]
        cx, cy = (float(v) for v in self.cfg.dungeon.reenter.pos)
        x, y = int(cx * W - w / 2), int(cy * H - h / 2)
        f.last = ButtonMatch(False, 0.0, (x + w // 2, y + h // 2), (x, y, w, h), 1.0, "posição salva")

    def _reenter_point(self, frame: np.ndarray, quiet: bool = False) -> tuple[int, int] | None:
        """Botão Re-Enter na tela? Devolve onde clicar (no botão, ou na posição fixa se o método for
        'posicao'), ou None. A imagem do botão é usada para DETECTAR em qualquer método."""
        r = self.cfg.dungeon.reenter
        f = self._reenter_finder()
        if not f.ready:
            return None
        m = f.find_fast(frame)
        if m.found:
            if not quiet:
                log.info("dungeon: botão Re-Enter encontrado em %s (%s)", m.center, m.detail)
            return self._fixed_point(frame) if r.get("method") == "posicao" else m.center
        return None

    def _click_mode(self) -> str:
        """Cursor real ou mensagem. Em 'auto' alterna a cada tentativa (o DMO costuma ler o cursor real)."""
        mode = self.cfg.dungeon.reenter.get("click_mode", "auto")
        if mode != "auto":
            return mode
        if not self.inp.game_has_focus():
            return "mensagem"
        good = getattr(self, "dg_good_mode", None)
        order = [good, "mensagem" if good == "cursor" else "cursor"] if good else ["cursor", "mensagem"]
        return order[self.dg_clicks % 2]

    def _fixed_point(self, frame: np.ndarray) -> tuple[int, int]:
        x, y = self.cfg.dungeon.reenter.pos
        return int(float(x) * frame.shape[1]), int(float(y) * frame.shape[0])

    def _engage_present_target(self, ts, why: str) -> None:
        """Já há um chefe selecionado na tela: entra em combate sem apertar TAB (o TAB trocaria de alvo)."""
        now = self.clock.now()
        self.target_validated = True
        self.combat_start_t = now
        self.last_valid_t = now
        self.target_lost_frames = 0
        self.dg_doubt_frames = 0
        self.dg_walk_steps = 0
        self.dg_tabbed = False
        self.last_target_hp = ts.hp_fraction
        self.last_target_conf = ts.confidence
        self.last_attack_t = -1e9
        self.last_activity_t = now
        self.hp.reset_baseline()
        self.stats["combats"] += 1
        self.transition(State.ATTACKING, why)

    def _dungeon_button(self, frame: np.ndarray, now: float, every: float, fast_only: bool = False) -> bool:
        """Procura o Re-Enter a cada `every` s. Se achar, vai clicar. A busca rápida (<1 ms) olha onde o
        botão apareceu da última vez; a completa (~50 ms) só fora do combate."""
        if now - self.dg_last_btn_check < every:
            return False
        self.dg_last_btn_check = now
        f = self._reenter_finder()
        if not f.ready:
            return False
        m = f.find_local(frame) if fast_only else f.find_fast(frame)
        if m is None or not m.found:
            return False
        log.info("dungeon: botão Re-Enter encontrado em %s (%s)", m.center, m.detail)
        self.dg_btn = self._fixed_point(frame) if self.cfg.dungeon.reenter.get("method") == "posicao" else m.center
        self.dg_clicks = 0
        self.target_validated = False
        self.transition(State.DUNGEON_REENTER, "dungeon concluída: botão Re-Enter na tela")
        return True

    def _dungeon_combat_checks(self, frame: np.ndarray, now: float) -> bool:
        """Durante a luta: o Re-Enter apareceu? (busca rápida, barata o bastante para todo quadro)."""
        self.dg_idle_since = now
        return self._dungeon_button(frame, now, float(self.cfg.dungeon.reenter.get("check_combat_every_s", 0.5)),
                                    fast_only=True)

    def _st_dungeon_search(self) -> None:
        """Procura o próximo chefe até o botão Re-Enter aparecer. O fim da dungeon é decidido SÓ pelo
        botão (a contagem de chefes é informativa e só guia quando andar)."""
        dg = self.cfg.dungeon
        r = dg.reenter
        frame = self.grab()
        now = self.clock.now()
        self.hp.read(frame, now)
        if self._dungeon_button(frame, now, float(r.get("check_every_s", 0.5))):
            return
        has_img = self._reenter_finder().ready
        bosses = int(dg.bosses)
        done = self.dg_kills >= bosses
        # sem imagem do botão: único jeito é a contagem + posição fixa
        if done and not has_img and r.get("method") == "posicao" and \
                now - self.dg_last_kill_t >= float(r.get("wait_after_last_s", 7.0)):
            self.dg_btn = self._fixed_point(frame)
            self.dg_clicks = 0
            self.transition(State.DUNGEON_REENTER, f"{bosses} chefes vencidos — clicando na posição fixa do Re-Enter")
            return
        # chefe já selecionado (ex.: o TAB anterior pegou, ou o jogo mantém a seleção): luta sem novo TAB
        ts = self.validator.read(frame)
        if ts.present and (ts.valid or ts.confidence >= float(dg.get("accept_min_conf", 0.3))):
            self._engage_present_target(ts, "dungeon: chefe já selecionado na tela")
            return
        # parado sem chefe e sem botão por muito tempo: aí sim pausa e avisa
        idle = now - self.dg_idle_since
        if idle >= float(dg.get("idle_pause_s", 180.0)):
            reason = (f"dungeon: {idle:.0f}s sem chefe e sem o botão Re-Enter. Confira se a dungeon acabou "
                      f"(tempo esgotado, Digimon caído) e retome")
            log.warning(reason)
            self.dg_idle_since = now
            self.control.pause(reason)
            self.transition(State.PAUSED, reason)
            return
        since_kill = now - self.dg_last_kill_t
        if done:
            # provavelmente acabou: o resultado aparece 5–9 s depois. Só TAB de verificação, sem andar,
            # até wait_result_s; depois volta a procurar normalmente (a contagem pode ter errado)
            may_walk = since_kill >= float(r.get("wait_result_s", 25.0))
        else:
            may_walk = self.dg_kills == 0 or since_kill >= float(dg.next_boss_wait_s)
        if self.dg_walk_steps >= int(dg.max_walk_steps):
            may_walk = False   # já andou o máximo: fica no lugar fazendo TAB (sem pausar)
        if not self.dg_tabbed or not may_walk:
            if now - self.last_probe_t < float(dg.probe_s) and (self.dg_tabbed or not may_walk):
                self.wait(self.cfg.timing.loop_interval_s)
                return
            self.last_probe_t = now
            self.dg_tabbed = True
            self.select_attempts = max(1, int(dg.tabs_per_try))
            self.select_fail_state = State.SEARCHING_TARGET
            self.transition(State.SELECTING_TARGET,
                            f"dungeon: procurando o chefe {min(self.dg_kills + 1, bosses)}/{bosses}", quiet=True)
            return
        self.dg_tabbed = False
        key = self.keys["forward"]
        self.dg_walk_steps += 1
        self.stats["dungeon_walk_steps"] += 1
        log.info("dungeon: chefe fora do alcance do TAB — andando para frente (%s) por %.1fs (passo %d/%d)",
                 key, float(dg.walk_step_s), self.dg_walk_steps, int(dg.max_walk_steps))
        self.inp.key_down(key)
        try:
            self.wait(float(dg.walk_step_s))
        finally:
            self.inp.key_up(key)
        self.wait(0.15)

    def _st_dungeon_reenter(self) -> None:
        dg = self.cfg.dungeon
        r = dg.reenter
        if self.dg_runs + 1 >= int(dg.max_runs or 0) > 0:
            self.dg_runs += 1
            self.stats["dungeon_runs"] += 1
            self.control.stop()
            self.transition(State.STOPPED, f"dungeon: {self.dg_runs} entrada(s) concluída(s) — limite atingido")
            return
        if self.dg_clicks >= int(r.get("click_retries", 3)):
            reason = (f"dungeon: cliquei {self.dg_clicks}x em Re-Enter e o jogo não começou a carregar. "
                      f"Teste o clique na aba Dungeon (o método de envio pode não aceitar cliques)")
            log.warning(reason)
            self.control.pause(reason)
            self.transition(State.PAUSED, reason)
            return
        self.inp.release_all()
        x, y = self.dg_btn
        mode = self._click_mode()
        self.dg_clicks += 1
        self.stats["dungeon_clicks"] += 1
        log.info("dungeon: clicando em Re-Enter em (%d, %d) por %s — tentativa %d/%d", x, y,
                 "cursor do mouse" if mode == "cursor" else "mensagem para a janela", self.dg_clicks,
                 int(r.get("click_retries", 3)))
        try:
            self.inp.click(x, y, mode)
        except InputError as exc:
            log.warning("dungeon: clique por %s falhou: %s", mode, exc)
        self.dg_click_mode = mode
        self._dg_mode_logged = False
        self.dg_load_phase = "aguardando"
        self.dg_load_start = self.clock.now()
        self.transition(State.DUNGEON_LOADING, "aguardando o carregamento da dungeon")

    def _st_dungeon_loading(self) -> None:
        """Sem teclas: espera a tela de carregamento aparecer e sumir (HUD do Digimon de volta)."""
        dg = self.cfg.dungeon
        now = self.clock.now()
        try:
            frame = validate_frame(self.source.grab(), self.cfg.window.get("black_frame_threshold", 6.0))
            self.last_frame = frame
            hud = self.hp.reader.read(frame).ok
        except CaptureError:
            frame, hud = None, False     # tela preta na transição: conta como carregando
        el = now - self.dg_load_start
        if self.dg_load_phase == "aguardando":
            if not hud:
                self.dg_load_phase = "carregando"
                log.info("dungeon: carregando…")
            elif el >= 1.2:
                by_image = self._reenter_finder().ready
                still = by_image and frame is not None and self._reenter_point(frame, quiet=True) is not None
                if still or (not by_image and el >= 4.0):
                    log.info("dungeon: o clique por %s não fez efeito — tentando de novo",
                             getattr(self, "dg_click_mode", "?"))
                    self.dg_btn = (self._reenter_point(frame, quiet=True) if still else None) or self.dg_btn
                    self.transition(State.DUNGEON_REENTER, "o botão continua na tela — clicando de novo")
                    return
                if by_image and el >= 4.0:
                    log.info("dungeon: o botão sumiu sem tela de carregamento visível — seguindo")
                    self.dg_load_phase = "pronto"
        if self.dg_load_phase == "carregando" and getattr(self, "dg_click_mode", None) and \
                not getattr(self, "_dg_mode_logged", False):
            self._dg_mode_logged = True
            self.dg_good_mode = self.dg_click_mode
            log.info("dungeon: o jogo aceitou o clique por %s (fica como primeira opção)",
                     "cursor do mouse" if self.dg_click_mode == "cursor" else "mensagem para a janela")
        if self.dg_load_phase == "carregando" and hud:
            self.dg_load_phase = "pronto"
        if self.dg_load_phase == "pronto":
            self.wait(float(dg.settle_s))
            self.dg_runs += 1
            self.stats["dungeon_runs"] += 1
            if self.dg_run_start_t > 0:
                self.dg_run_times.append(now - self.dg_run_start_t)
            self.dg_kills = 0
            self.dg_walk_steps = 0
            self.dg_tabbed = False
            self.dg_last_kill_t = -1e9
            self.dg_run_start_t = self.clock.now()
            self.dg_idle_since = self.clock.now()
            self.target_validated = False
            self.motion.reset()
            self.tracker.reset()
            self.hp.reset_baseline()
            avg = (sum(self.dg_run_times) / len(self.dg_run_times)) if self.dg_run_times else 0
            log.info("dungeon: entrada %d iniciada%s", self.dg_runs + 1,
                     f" (média {avg:.0f}s por dungeon)" if avg else "")
            self.transition(State.SEARCHING_TARGET, "dungeon carregada — procurando o primeiro chefe")
            return
        if el > float(dg.loading_timeout_s):
            reason = f"dungeon: o carregamento passou de {float(dg.loading_timeout_s):.0f}s"
            log.warning(reason)
            self.control.pause(reason)
            self.transition(State.PAUSED, reason)
            return
        self.wait(0.25)

    def _st_paused(self) -> None:
        # espera passiva: não envia nenhuma tecla
        if self.control.paused and not self.control.stopped:
            self.clock.sleep(0.1)  # devolve o controle ao laço principal a cada 100 ms
            return
        if self.control.stopped:
            self.transition(State.STOPPED, "parada solicitada durante a pausa")
            return
        self.target_validated = False
        self.unanswered_tabs = 0
        self.motion.reset()
        self.tracker.reset()
        self.hp.reset_baseline()
        self.transition(State.SEARCHING_TARGET, "retomado pelo usuário — revalidando alvo")

    def _st_error(self) -> None:
        rc = self.cfg.recovery
        self.inp.release_all()
        if self.error_kind == "focus":
            log.warning("aguardando o jogo voltar ao primeiro plano (backend sendinput não envia teclas "
                        "para outra janela e não rouba o foco)")
            self.wait(rc.error_retry_s)
            self.transition(State.SEARCHING_TARGET, "nova tentativa após aguardar foco")
            return
        self.error_recoveries += 1
        if self.error_recoveries > rc.max_error_recoveries:
            self.transition(State.STOPPED, f"limite de {rc.max_error_recoveries} recuperações de erro excedido")
            return
        log.warning("recuperação de erro %d/%d (tipo: %s) em %.1fs",
                    self.error_recoveries, rc.max_error_recoveries, self.error_kind, rc.error_retry_s)
        self.wait(rc.error_retry_s)
        self.capture_failures = 0
        self.transition(State.INITIALIZING, "tentando recuperar: reinicializando captura")
