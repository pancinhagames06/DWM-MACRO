"""Serviços usados pela interface — sem nenhuma dependência de tkinter.

Tudo aqui é testável sem tela: captura, análise de regiões para as
pré-visualizações, execução do farm em thread, testes de entrada e
medição de velocidade.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from .. import win32
from ..clock import RealClock, SimClock
from ..config import Section, load_config
from ..farm import ControlFlags, FarmBot, State
from ..diagnostics import DiagResult, run_background_diagnosis
from ..input_backend import BACKENDS, RecordingInput, make_backend
from ..logging_setup import get_logger
from ..vision.bars import BarReader
from ..vision.color import mask_preview
from ..vision.debug import annotate
from ..vision.monsters import MonsterDetector
from ..vision.motion import MotionEstimator
from ..vision.roi import crop
from ..vision.target import TargetValidator, check_profile

log = get_logger("gui")


# ----------------------------------------------------------------- análise
@dataclass
class RegionResult:
    ok: bool
    text: str
    crop: np.ndarray | None = None
    mask_view: np.ndarray | None = None


def analyze_bar(frame: np.ndarray, bar_cfg) -> RegionResult:
    r, region, mask = BarReader(bar_cfg).analyze(frame)
    txt = (f"{r.pct:.0f}% · confiança {r.confidence:.2f} · {r.pixel_pct:.1f}% dos pixels com a cor"
           if r.ok else f"FALHOU: {r.detail}")
    return RegionResult(r.ok, txt, region, mask_preview(region, mask))


def analyze_profile(frame: np.ndarray, prof) -> RegionResult:
    res, region, mask = check_profile(frame, prof)
    txt = ("CORRESPONDE · " if res.matched else "NÃO corresponde · ") + res.detail
    return RegionResult(res.matched, txt, region, mask_preview(region, mask))


def analyze_target(frame: np.ndarray, cfg) -> RegionResult:
    base = analyze_bar(frame, cfg.target_panel)
    ts = TargetValidator(cfg.target_panel, cfg.target_profiles).read(frame)
    txt = f"{'ALVO VÁLIDO' if ts.valid else 'sem alvo válido'}: {ts.reason} · HP do alvo {ts.hp_fraction * 100:.0f}%"
    return RegionResult(ts.valid, txt, base.crop, base.mask_view)


def analyze_monsters(frame: np.ndarray, cfg) -> RegionResult:
    det, mask = MonsterDetector(cfg.monster_detection).analyze(frame)
    img = annotate(frame, cfg, detections=det)
    region, _ = crop(frame, cfg.monster_detection.roi)
    confs = ", ".join(f"{d.confidence:.2f}" for d in det[:12])
    txt = f"{len(det)} monstro(s) detectado(s)" + (f" · confianças: {confs}" if det else "")
    return RegionResult(bool(det), txt, img, mask_preview(region, mask))


# ----------------------------------------------------------------- jogo
class GameLink:
    """Acesso à janela do jogo (Windows). Em modo simulador usa o jogo sintético."""

    def __init__(self, simulate: bool = False):
        self.simulate = simulate or not win32.IS_WINDOWS
        self._sim = None
        self._sim_clock = None
        self.image_override: np.ndarray | None = None  # imagem salva escolhida pelo usuário

    def list_windows(self) -> list[str]:
        if self.simulate:
            return ["[simulador]"]
        return sorted({t for _, t in win32.find_windows("")})

    def _sim_game(self, cfg):
        from ..sim.game import SimConfig, SimGame
        if self._sim is None:
            self._sim_clock = SimClock()
            self._sim = SimGame(cfg, SimConfig(seed=7, n_monsters=6, obstacles=[(2.5, -1.0, 3.2, 1.0)]),
                                self._sim_clock)
            self._sim.on_key("TAB", True)
        return self._sim

    def capture(self, cfg) -> np.ndarray:
        if self.image_override is not None:
            return self.image_override.copy()
        if self.simulate:
            return self._sim_game(cfg).grab()
        from ..capture import WindowCapture
        cap = WindowCapture(cfg.window.title_contains, cfg.window.capture_method,
                            cfg.window.get("black_frame_threshold", 6.0), (64, 64))
        return cap.grab()

    def load_image(self, path: str) -> np.ndarray:
        img = cv2.imread(str(path))
        if img is None:
            raise ValueError(f"não foi possível abrir a imagem: {path}")
        self.image_override = img
        return img

    def clear_image(self) -> None:
        self.image_override = None

    # ---------------------------------------------------- testes de entrada
    def _backend(self, cfg, hwnd: int, name: str | None = None):
        return make_backend(name or cfg.input.backend, lambda: hwnd, cfg.input.get("postmessage_send_char", True))

    def diagnose_background(self, cfg) -> list[DiagResult]:
        """Testa os métodos de mensagem com o jogo SEM foco (chame depois de o usuário
        clicar em outra janela). Para no primeiro que funcionar."""
        v = TargetValidator(cfg.target_panel)
        names = ["postmessage", "postmessage_ativacao", "sendmessage_ativacao"]
        press = cfg.input.get("key_press_duration_s", 0.05)
        key = cfg["keys"]["target"]
        if self.simulate:
            from ..sim.game import SimMessageInput
            game = self._sim_game(cfg)
            game.target = None
            game.set_focus(False)
            game.accepts_fake_activation = True  # demonstração: no simulador a ativação simulada funciona
            clock = self._sim_clock

            def sender(n):
                b = SimMessageInput.make(game, fake_activation=n != "postmessage")
                return lambda: b.tap(key, clock.sleep, press)
            try:
                return run_background_diagnosis([(n, BACKENDS[n], sender(n)) for n in names], game.grab, v,
                                                cfg.target_panel.roi, lambda: game.focused, clock.sleep)
            finally:
                game.set_focus(True)
        hwnd = self._hwnd(cfg)

        def sender(n):
            b = self._backend(cfg, hwnd, n)

            def send():
                try:
                    b.tap(key, time.sleep, press)
                finally:
                    b.release_all()
            return send
        return run_background_diagnosis([(n, BACKENDS[n], sender(n)) for n in names], lambda: self.capture(cfg),
                                        v, cfg.target_panel.roi, lambda: win32.foreground_window() == hwnd,
                                        time.sleep)

    def _hwnd(self, cfg) -> int:
        wins = win32.find_windows(cfg.window.title_contains)
        if not wins:
            raise RuntimeError(f"janela '{cfg.window.title_contains}' não encontrada")
        return wins[0][0]

    def test_buff(self, cfg, buff: dict) -> str:
        """Usa um buff agora, como o macro faria, conferindo pelo aviso do jogo qual jeito de enviar funciona."""
        import logging as _lg
        from ..buffs import BuffManager
        if self.simulate:
            return "simulador: teste de buff só no jogo"
        hwnd = self._hwnd(cfg)
        inp = self._backend(cfg, hwnd)
        bc = dict(cfg.buffs)
        bm = BuffManager(bc, inp, time.sleep, time.monotonic, lambda: self.capture(cfg),
                         cfg.input.get("key_press_duration_s", 0.05))
        records = []

        class _H(_lg.Handler):
            def emit(self, r):
                records.append(r.getMessage())
        h = _H()
        lg = _lg.getLogger("dmo.buffs")
        lg.addHandler(h)
        try:
            result = bm.renew(dict(buff, enabled=True))
        finally:
            lg.removeHandler(h)
            inp.release_all()
        mode = bm.MODE_NAMES.get(bm.good_mode or "", "nenhum")
        head = {"renovado": "RENOVADO (aviso confirmado)", "aplicado": "ATIVADO e conferido",
                "falhou": "NÃO ativou"}[result]
        return f"buff '{buff.get('name')}' ({buff.get('key')}): {head}. Jeito de enviar que funcionou: {mode}." + \
            ("" if result != "falhou" else " " + " | ".join(records[-3:]))

    def test_tab(self, cfg) -> str:
        """Envia TAB pelo backend escolhido e diz se o painel do alvo mudou."""
        if self.simulate:
            return "simulador: teste de entrada só faz sentido no Windows com o jogo aberto"
        hwnd = self._hwnd(cfg)
        focused = win32.foreground_window() == hwnd
        v = TargetValidator(cfg.target_panel)
        before = v.read(self.capture(cfg))
        inp = self._backend(cfg, hwnd)
        try:
            inp.tap(cfg["keys"]["target"], time.sleep, cfg.input.get("key_press_duration_s", 0.05))
        except Exception as exc:
            return f"envio falhou: {exc}"
        finally:
            inp.release_all()
        time.sleep(0.6)
        after = v.read(self.capture(cfg))
        changed = (before.present != after.present or before.valid != after.valid
                   or abs(before.hp_fraction - after.hp_fraction) > 0.05)
        where = "COM o jogo em foco" if focused else "SEM o jogo em foco (segundo plano)"
        verdict = "o jogo RECEBEU o TAB" if changed else "sem efeito visível no painel do alvo"
        return (f"TAB por {cfg.input.backend} {where}: {verdict} "
                f"(antes: {before.reason}; depois: {after.reason})")

    def find_reenter(self, cfg, frame=None):
        """Procura o botão Re-Enter na tela atual. Retorna (ButtonMatch, frame)."""
        from ..vision.button import ButtonFinder
        r = cfg.dungeon.reenter
        frame = self.capture(cfg) if frame is None else frame
        f = ButtonFinder.from_file(r.template, r.threshold, r.scale_min, r.scale_max)
        return f.find(frame), frame

    def test_click(self, cfg) -> str:
        """Clica no Re-Enter como o macro faria e confere, pela imagem do botão, se o jogo aceitou.
        No modo 'auto' tenta o cursor real (com o jogo em foco) e depois a mensagem."""
        if self.simulate:
            game = self._sim_game(cfg)
            m, frame = self.find_reenter(cfg)
            game.on_click(*(m.center if m.found else (0, 0)))
            return "simulador: clique enviado" if m.found else "simulador: botão não está na tela"
        hwnd = self._hwnd(cfg)
        r = cfg.dungeon.reenter
        m, frame = self.find_reenter(cfg)
        if not m.found:
            return (f"o botão Re-Enter não está na tela ({m.detail}). Faça o teste com a tela 'Dungeon Result' "
                    f"aberta — lembre que o jogo tira você da dungeon em ~10 s")
        pt = (int(float(r.pos[0]) * frame.shape[1]), int(float(r.pos[1]) * frame.shape[0])) \
            if r.method == "posicao" else m.center
        focused = win32.foreground_window() == hwnd
        mode = r.get("click_mode", "auto")
        modes = (["cursor", "mensagem"] if focused else ["mensagem"]) if mode == "auto" else [mode]
        inp = self._backend(cfg, hwnd)
        tried = []
        for md in modes:
            try:
                inp.click(*pt, md)
            except Exception as exc:
                tried.append(f"{md}: falhou ({exc})")
                continue
            time.sleep(1.2)
            after, _ = self.find_reenter(cfg)
            if not after.found:
                return (f"clique em {pt} por {'CURSOR do mouse' if md == 'cursor' else 'MENSAGEM'} funcionou: "
                        f"o botão sumiu (a dungeon deve estar carregando). {'; '.join(tried)}")
            tried.append(f"{md}: o botão continuou na tela")
        hint = "" if focused else " Deixe o jogo em primeiro plano para o macro poder usar o cursor do mouse."
        return f"clique em {pt}: nenhum método funcionou ({'; '.join(tried)}).{hint}"

    def measure_movement(self, cfg, duration: float = 1.0) -> tuple[str, float | None]:
        """Segura cada tecla de movimento e mede o deslocamento do cenário.
        Retorna (relatório, px_per_unit sugerido ou None)."""
        if self.simulate:
            game = self._sim_game(cfg)
            inp = RecordingInput(sink=game.on_key)
            grab, sleep = game.grab, self._sim_clock.sleep
        else:
            hwnd = self._hwnd(cfg)
            inp = self._backend(cfg, hwnd)
            grab, sleep = (lambda: self.capture(cfg)), time.sleep
        me = MotionEstimator(cfg.motion.roi, cfg.motion.get("downscale", 0.35), 0.0)
        lines, mags = [], []
        try:
            for d in ("forward", "backward", "left", "right"):
                f0 = grab()
                me.reset()
                me.update(f0)
                inp.key_down(cfg["keys"][d])
                try:
                    sleep(duration)
                finally:
                    inp.key_up(cfg["keys"][d])
                sleep(0.3)
                m = me.update(grab())
                norm = 1024.0 / f0.shape[1]
                dx, dy = m.dx * norm, m.dy * norm
                lines.append(f"{d} ({cfg['keys'][d]}): cenário dx={dx:.0f} dy={dy:.0f} px · qualidade {m.response:.2f}")
                if m.response > 0.05 and np.hypot(dx, dy) > 5:
                    mags.append(np.hypot(dx, dy) / duration)
                sleep(0.4)
        finally:
            inp.release_all()
        if not mags:
            return "\n".join(lines + ["Nenhum movimento confiável: o jogo pode não ter recebido as teclas."]), None
        ppu = float(np.median(mags))
        return "\n".join(lines + [f"Sugestão: {ppu:.0f} px por unidade (1 unidade = 1 s andando)"]), ppu


# ----------------------------------------------------------------- logs
class QueueLogHandler(logging.Handler):
    def __init__(self, q: queue.Queue):
        super().__init__()
        self.q = q
        self.setFormatter(logging.Formatter("[%(asctime)s] %(message)s", "%H:%M:%S"))

    def emit(self, record):
        try:
            self.q.put_nowait((record.levelno, self.format(record)))
        except Exception:
            pass


# ----------------------------------------------------------------- execução
STATE_LABELS = {
    State.INITIALIZING: ("Iniciando", "#5c6bc0"),
    State.SEARCHING_TARGET: ("Procurando alvo", "#00897b"),
    State.SELECTING_TARGET: ("Selecionando alvo (TAB)", "#00897b"),
    State.ATTACKING: ("Atacando", "#2e7d32"),
    State.CHECKING_HP: ("Atacando", "#2e7d32"),
    State.PATROLLING: ("Patrulhando o ninho", "#1565c0"),
    State.PAUSED: ("Pausado", "#ef8f00"),
    State.CAPTCHA_DETECTED: ("CAPTCHA — responda no jogo e autorize a retomada", "#c62828"),
    State.ERROR: ("Erro — tentando recuperar", "#c62828"),
    State.STOPPED: ("Parado", "#616161"),
    State.DUNGEON_REENTER: ("Dungeon concluída — clicando em Re-Enter", "#6a1b9a"),
    State.DUNGEON_LOADING: ("Dungeon carregando", "#6a1b9a"),
}


class FarmRunner:
    """Executa o FarmBot numa thread, com contagem regressiva, pausa e parada."""

    def __init__(self, link: GameLink):
        self.link = link
        self.sim_game = None
        self.bot: FarmBot | None = None
        self.control: ControlFlags | None = None
        self.inp = None
        self.thread: threading.Thread | None = None
        self.countdown_left = 0.0
        self.hotkeys = None
        self.on_finished: Callable[[], None] | None = None

    @property
    def running(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    @property
    def waiting_focus(self) -> bool:
        return bool(self.running and self.bot is not None and self.bot.waiting_focus)

    def state(self) -> State:
        if self.running and self.countdown_left > 0:
            return State.INITIALIZING
        return self.bot.state if self.bot else State.STOPPED

    def start(self, cfg_path: str | Path, sim_seconds: float | None = None) -> None:
        if self.running:
            raise RuntimeError("o macro já está em execução")
        cfg = load_config(cfg_path)
        # cada Iniciar é uma sessão de registro nova; só ficam a última e a penúltima
        from ..logging_setup import start_session
        start_session(cfg.logging.dir)
        self.control = ControlFlags()
        if self.link.simulate:
            from ..sim.game import SimConfig, SimGame
            clock = SimClock()
            game = SimGame(cfg, SimConfig(seed=11, n_monsters=6, obstacles=[(2.5, -1.0, 3.2, 1.0)],
                                          normal_dps=2.0), clock)
            self.sim_game = game
            self.inp = RecordingInput(sink=game.on_key)
            focus_fn = lambda: game.focused  # noqa: E731
            real_sleep = clock.sleep

            def paced_sleep(dt, _s=real_sleep):  # simulação em tempo ~real para acompanhar na tela
                time.sleep(min(dt, 0.05) * 0.5)
                _s(dt)
            clock.sleep = paced_sleep
            source, on_init = game, None
        else:
            from ..capture import WindowCapture
            win32.set_dpi_aware()
            cap = WindowCapture(cfg.window.title_contains, cfg.window.capture_method,
                                cfg.window.get("black_frame_threshold", 6.0),
                                (cfg.window.get("min_width", 640), cfg.window.get("min_height", 480)))
            cap.locate()
            self.inp = make_backend(cfg.input.backend, lambda: cap.hwnd, cfg.input.get("postmessage_send_char", True))
            focus_fn = lambda: win32.foreground_window() == cap.hwnd  # noqa: E731
            focused = {"done": False}

            def on_init():
                cap.locate()
                if cfg.input.focus_policy == "once_at_start" and not focused["done"]:
                    win32.bring_to_front(cap.hwnd)
                    focused["done"] = True
                    time.sleep(0.5)
            source, clock = cap, RealClock()
        self.bot = FarmBot(cfg, source, self.inp, clock, self.control, on_init, focus_fn)
        from ..controller import HotkeyListener
        self.hotkeys = HotkeyListener(cfg.hotkeys, self.control, self.inp) if win32.IS_WINDOWS else None
        countdown = float(cfg.timing.get("start_countdown_s", 3.0))

        def work():
            try:
                self.countdown_left = countdown
                while self.countdown_left > 0 and not self.control.stopped:
                    log.info("iniciando em %.0f s…", self.countdown_left)
                    step = min(1.0, self.countdown_left)
                    time.sleep(step)
                    self.countdown_left -= step
                self.countdown_left = 0
                if self.control.stopped:
                    log.info("início cancelado")
                    return
                self.bot.run(max_time=sim_seconds)
            except Exception:
                log.exception("o macro terminou com erro")
            finally:
                if self.inp is not None:
                    self.inp.release_all()
                if self.on_finished:
                    self.on_finished()

        self.thread = threading.Thread(target=work, name="farm", daemon=True)
        self.thread.start()

    def apply_config(self, cfg_path) -> bool:
        """Aplica a configuração salva ao macro em execução. Retorna se havia um macro rodando."""
        if not self.running or self.bot is None:
            return False
        self.bot.request_config(load_config(cfg_path))
        return True

    def authorize_captcha(self) -> None:
        if self.control is not None:
            self.control.authorize_captcha_resume()
            log.info("retomada após CAPTCHA solicitada pelo usuário na interface")

    def poll_hotkeys(self) -> None:
        if self.running and self.hotkeys is not None:
            self.hotkeys.poll()

    def toggle_pause(self) -> bool:
        if not self.control:
            return False
        paused = self.control.toggle_pause()
        if paused and self.inp is not None:
            self.inp.release_all()
        log.info("macro %s pela interface", "PAUSADO" if paused else "RETOMADO")
        return paused

    def stop(self, emergency: bool = False) -> None:
        if self.control:
            self.control.stop()
        if self.inp is not None:
            self.inp.release_all()
        if emergency:
            log.warning("parada de emergência pela interface")

    def join(self, timeout: float = 5.0) -> None:
        if self.thread:
            self.thread.join(timeout)
