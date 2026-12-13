"""Janela principal do Macro DMO: todas as configurações + controle do farm."""
from __future__ import annotations

import copy
import logging
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .. import win32
from ..config import ConfigError, load_config, save_config
from ..diagnostics import summarize
from ..input_backend import BACKENDS
from ..farm import State
from ..logging_setup import setup_logging
from .captcha_ui import CaptchaAlert, CaptchaTab, alert_sound
from .buffs_ui import BuffsTab
from .dungeon_ui import DungeonTab
from .picker import RegionPicker
from .services import (STATE_LABELS, FarmRunner, GameLink, QueueLogHandler, analyze_bar, analyze_monsters,
                       analyze_profile, analyze_target)
from .widgets import (BG, BG2, FG, MUTED, Binder, ColorRegionEditor, ImagePane, ScrollFrame, apply_dark_theme,
                      combo, make_icon, row_label, spin)

KEY_CHOICES = ["TAB"] + win32.GAME_SHORTCUTS + ["SPACE", "Q", "E", "R"]
MOVE_CHOICES = list("WASDQEZXC") + ["UP", "DOWN", "LEFT", "RIGHT"]
HOTKEY_CHOICES = ["F11", "F12", "PAUSE", "INSERT", "HOME", "END", "DELETE", "PAGEUP", "PAGEDOWN"]
DIRECTION_LABELS = {"frente": [0, 1], "trás": [0, -1], "esquerda": [-1, 0], "direita": [1, 0]}


class App:
    def __init__(self, root: tk.Tk, cfg_path: str | Path = "config/config.yaml", simulate: bool = False):
        self.root = root
        self.cfg_path = Path(cfg_path)
        self.cfg = load_config(self.cfg_path, create_if_missing=True)
        notes = self.cfg.pop("_notes", [])
        self.link = GameLink(simulate)
        self.runner = FarmRunner(self.link)
        self.last_frame_shape = None
        self.dirty = not self.cfg_path.exists()
        self.binder = Binder()
        self.binder.on_change = self.mark_dirty
        self.log_q: queue.Queue = queue.Queue()
        self._setup_logging()

        root.title("Macro DMO — farm, dungeon, HP/DS e CAPTCHA" + ("  [SIMULADOR]" if self.link.simulate else ""))
        sh = root.winfo_screenheight()
        root.geometry(f"920x{max(700, min(1000, sh - 90))}+40+10")
        root.minsize(820, 640)
        from ..paths import icon_path
        ico = icon_path()
        if ico is not None:
            try:
                root.iconbitmap(default=str(ico))  # ícone da janela e da barra de tarefas
            except tk.TclError:
                pass
        apply_dark_theme(root)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        # O rodapé (botões, estado, registro) é montado ANTES das abas e ancorado embaixo:
        # assim ele nunca é empurrado para fora da janela.
        self.bottom = ttk.Frame(root)
        self.bottom.pack(side="bottom", fill="x")
        self._controls()
        self.groups = {}
        self.nb = ttk.Notebook(root)
        self.nb.pack(side="top", fill="both", expand=True, padx=6, pady=(6, 2))
        # Abas agrupadas: cada grupo tem suas sub-abas (como "HP / DS e itens")
        game = self.group("Janela e teclas")
        self._tab_window(game)
        self._tab_keys(game)
        self._tab_hp_items()
        farm = self.group("Farm")
        self._tab_combat(farm)
        self._tab_skills(farm)
        self._tab_target(farm)
        self._tab_monsters(farm)
        self._tab_patrol(farm)
        self.dungeon_tab = DungeonTab(self, self.frame_tab(self.nb, "Dungeon"))
        self._tab_captcha()
        self._tab_timing()
        for n in notes:
            self.log(f"Aviso: {n}")
        if self.link.simulate:
            self.log("Modo SIMULADOR: capturas e farm usam o jogo sintético (nenhuma tecla vai para o Windows).")
        self.log(f"Configuração: {self.cfg_path.resolve()}")
        self.root.after(100, self._poll)
        self.root.after(30, self._poll_hotkeys)

    # ================================================================ utilidades
    def _setup_logging(self):
        # o arquivo de registro só nasce ao clicar em Iniciar (uma sessão por Iniciar → Parar)
        setup_logging(self.cfg.logging.level, self.cfg.logging.dir, console=False, to_file=False)
        logger = logging.getLogger("dmo")
        self.qh = QueueLogHandler(self.log_q)
        self.qh.setLevel(logging.INFO)
        logger.addHandler(self.qh)

    def log(self, text: str):
        logging.getLogger("dmo.gui").info(text)

    def mark_dirty(self):
        self.dirty = True
        if hasattr(self, "dirty_lbl"):
            self.dirty_lbl.configure(text="● alterações não salvas", style="Bad.TLabel")

    def sec(self, *path):
        """Função que devolve a seção cfg[path...] atual (para o Binder)."""
        def get():
            s = self.cfg
            for p in path:
                s = s[p]
            return s
        return get

    def frame_tab(self, parent, title, scroll=True):
        """Nova aba. Com scroll=True o conteúdo ganha barra de rolagem se não couber."""
        if not scroll:
            f = ttk.Frame(parent)
            parent.add(f, text=title)
            return f
        sf = ScrollFrame(parent)
        parent.add(sf, text=title)
        return sf.inner

    def lf(self, parent, title, **grid):
        box = ttk.LabelFrame(parent, text=title)
        box.pack(fill="x", padx=8, pady=6, **grid)
        box.columnconfigure(1, weight=1)
        return box

    def num(self, parent, row, label, section, key, frm, to, inc, kind=float, col=0):
        row_label(parent, label, row, col)
        return spin(parent, self.binder.var(section, key, kind), frm, to, inc, row, col + 1,
                    fmt="%.0f" if kind is int else None)

    def check(self, parent, row, text, section, key, col=0, colspan=2):
        cb = ttk.Checkbutton(parent, text=text, variable=self.binder.var(section, key, bool))
        cb.grid(row=row, column=col, columnspan=colspan, sticky="w", padx=8, pady=3)
        return cb

    def choice(self, parent, row, label, section, key, options, width=30):
        """Combobox com rótulos em português para valores internos."""
        row_label(parent, label, row)
        labels = [lab for _, lab in options]
        to_label = dict(options)
        to_value = {lab: v for v, lab in options}
        var = tk.StringVar(value=to_label.get(section().get(key), labels[0]))

        def write(*_):
            if var.get() in to_value:
                section()[key] = to_value[var.get()]
                self.mark_dirty()
        var.trace_add("write", write)
        combo(parent, var, labels, row, width=width)
        return var

    def get_frame(self):
        try:
            frame = self.link.capture(self.cfg)
            self.last_frame_shape = frame.shape
            return frame
        except Exception as exc:
            if messagebox.askyesno("Captura falhou",
                                   f"Não foi possível capturar a janela do jogo:\n{exc}\n\n"
                                   "Deseja usar uma imagem salva (ex.: calibracao/capturas)?"):
                return self.choose_image()
            return None

    def choose_image(self):
        path = filedialog.askopenfilename(title="Escolha uma captura do jogo",
                                          filetypes=[("Imagens", "*.png *.jpg *.bmp"), ("Todos", "*.*")])
        if not path:
            return None
        try:
            frame = self.link.load_image(path)
        except ValueError as exc:
            messagebox.showerror("Imagem", str(exc))
            return None
        self.last_frame_shape = frame.shape
        self.log(f"Usando imagem salva para calibração: {path}")
        self.src_lbl.configure(text=f"Fonte: imagem salva ({Path(path).name})")
        return frame

    def open_picker(self, mode, on_done, frame=None):
        frame = frame if frame is not None else self.get_frame()
        if frame is not None:
            self.last_frame_shape = frame.shape
            RegionPicker(self.root, frame, mode, on_done)

    def ocr_engine(self):
        from ..captcha.ocr import OcrEngine
        oc = self.cfg.captcha.ocr
        key = (oc.get("charset", ""), oc.get("upscale", 3.0), bool(oc.get("beta", False)))
        if getattr(self, "_ocr_key", None) != key:
            self._ocr = OcrEngine(key[0], key[1], beta=key[2])
            self._ocr_key = key
        return self._ocr

    def group(self, title):
        """Aba principal que contém sub-abas."""
        f = self.frame_tab(self.nb, title, scroll=False)
        sub = ttk.Notebook(f)
        sub.pack(fill="both", expand=True, padx=4, pady=4)
        self.groups[title] = sub
        return sub

    def _tab_captcha(self):
        t = self.frame_tab(self.nb, "CAPTCHA")
        self.captcha_tab = CaptchaTab(self, t)
        self.captcha_alert = None

    # ================================================================ abas
    def _tab_window(self, parent):
        t = self.frame_tab(parent, "Janela e entrada")
        b = self.lf(t, "Janela do jogo")
        row_label(b, "Título contém:", 0)
        self.title_var = self.binder.var(self.sec("window"), "title_contains", str)
        self.title_cb = combo(b, self.title_var, self.link.list_windows(), 0, width=40, readonly=False)
        ttk.Button(b, text="Atualizar lista", command=self.refresh_windows).grid(row=0, column=2, padx=6)
        self.choice(b, 1, "Captura:", self.sec("window"), "capture_method",
                    [("printwindow", "PrintWindow (pode funcionar com o jogo coberto)"),
                     ("screen", "Cópia da tela (o jogo precisa estar visível)")], width=44)
        bb = ttk.Frame(b)
        bb.grid(row=2, column=0, columnspan=3, sticky="w", padx=6, pady=4)
        ttk.Button(bb, text="Capturar agora", command=self.capture_preview).pack(side="left", padx=2)
        ttk.Button(bb, text="Usar imagem salva…", command=self.choose_image).pack(side="left", padx=2)
        ttk.Button(bb, text="Voltar à captura ao vivo", command=self.live_source).pack(side="left", padx=2)
        self.src_lbl = ttk.Label(b, text="Fonte: captura ao vivo", style="Muted.TLabel")
        self.src_lbl.grid(row=3, column=0, columnspan=3, sticky="w", padx=8)
        self.preview = ImagePane(b, 640, 330)
        self.preview.grid(row=4, column=0, columnspan=3, padx=8, pady=6)

        e = self.lf(t, "Envio de teclas")
        self.backend_options = list(BACKENDS.items())
        self.backend_var = self.choice(e, 0, "Método:", self.sec("input"), "backend", self.backend_options, width=44)
        self.choice(e, 1, "Foco:", self.sec("input"), "focus_policy",
                    [("never", "Nunca trazer o jogo para frente"),
                     ("once_at_start", "Trazer o jogo para frente uma vez ao iniciar")], width=44)
        self.check(e, 2, "Enviar também WM_CHAR para teclas de caractere", self.sec("input"),
                   "postmessage_send_char")
        self.unfocused_var = self.binder.var(self.sec("input"), "pause_when_unfocused", bool)
        ttk.Checkbutton(e, text="Aguardar quando o jogo sair do primeiro plano (pausa sozinho e retoma quando "
                                "você voltar ao jogo)", variable=self.unfocused_var).grid(
            row=3, column=0, columnspan=3, sticky="w", padx=8, pady=3)
        d = ttk.Frame(e)
        d.grid(row=4, column=0, columnspan=3, sticky="we", padx=6, pady=4)
        self.diag_btn = ttk.Button(d, text="Diagnóstico de segundo plano…", command=self.diagnose)
        self.diag_btn.pack(side="left", padx=2)
        ttk.Button(d, text="Testar TAB (em 3 s)", command=self.test_tab).pack(side="left", padx=2)
        ttk.Label(e, text="O diagnóstico testa, com o jogo SEM foco, cada método de envio e diz qual o jogo aceita. "
                          "Se nenhum funcionar, o jogo só recebe comandos em primeiro plano.",
                  style="Muted.TLabel", wraplength=760).grid(row=5, column=0, columnspan=3, sticky="w", padx=8)
        self._diag_result = None

    def _tab_keys(self, parent):
        t = self.frame_tab(parent, "Teclas")
        g = self.lf(t, "Teclas do jogo")
        names = [("target", "Selecionar/trocar alvo"), ("attack", "Atacar")]
        for i, (k, lab) in enumerate(names):
            row_label(g, lab + ":", i)
            combo(g, self.binder.var(self.sec("keys"), k, str), KEY_CHOICES, i, readonly=False)
        mv = [("forward", "Mover para frente"), ("backward", "Mover para trás"), ("left", "Mover para esquerda"),
              ("right", "Mover para direita")]
        for i, (k, lab) in enumerate(mv, start=2):
            row_label(g, lab + ":", i)
            combo(g, self.binder.var(self.sec("keys"), k, str), MOVE_CHOICES, i, readonly=False)
        self.num(g, 6, "Duração de um toque (s):", self.sec("input"), "key_press_duration_s", 0.01, 0.5, 0.01)
        ttk.Label(g, text="Combinações aceitas: ALT+1, CTRL+F2, SHIFT+Q…", style="Muted.TLabel").grid(
            row=7, column=0, columnspan=2, sticky="w", padx=8)
        h = self.lf(t, "Atalhos do macro (funcionam com qualquer janela em foco)")
        for i, (k, lab) in enumerate([("pause_resume", "Pausar / retomar"), ("stop", "Parar"),
                                      ("emergency_stop", "Parada de emergência")]):
            row_label(h, lab + ":", i)
            combo(h, self.binder.var(self.sec("hotkeys"), k, str), HOTKEY_CHOICES, i, readonly=False)
        ttk.Label(h, text="Não use F1–F10 nem números: são atalhos da barra do jogo.", style="Muted.TLabel").grid(
            row=3, column=0, columnspan=2, sticky="w", padx=8)

    def _tab_hp_items(self):
        t = self.frame_tab(self.nb, "HP / DS e itens", scroll=False)
        sub = ttk.Notebook(t)
        sub.pack(fill="both", expand=True, padx=4, pady=4)

        f = self.frame_tab(sub, "Barra de HP do Digimon")
        self.hp_editor = ColorRegionEditor(f, self, "Barra vermelha (HP) do Digimon — canto superior esquerdo",
                                           self.sec("bars", "digimon_hp"), analyze_bar,
                                           "Mín. de pixels com cor de vida (%):")
        self.hp_editor.pack(fill="x", padx=8, pady=6)
        ttk.Label(f, text="Selecione só a barra do Digimon (a segunda, abaixo do nome dele), sem a do Tamer. "
                          "Use o conta-gotas em 2–4 pontos da barra (ela tem degradê).",
                  style="Muted.TLabel", wraplength=800).pack(anchor="w", padx=10)

        f = self.frame_tab(sub, "Barra de DS do Digimon")
        self.ds_editor = ColorRegionEditor(f, self, "Barra azul (DS) do Digimon — canto superior esquerdo",
                                           self.sec("bars", "digimon_ds"), analyze_bar,
                                           "Mín. de pixels com cor de DS (%):")
        self.ds_editor.pack(fill="x", padx=8, pady=6)

        f = self.frame_tab(sub, "Itens")
        self._items_ui(f)

        self.buffs_tab = BuffsTab(self, self.frame_tab(sub, "Buffs"))

        f = self.frame_tab(sub, "Regras de HP em combate")
        r = self.lf(f, "Quando o HP do Digimon cair durante o combate")
        self.num(r, 0, "HP mínimo (%):", self.sec("hp"), "min_hp_pct", 0, 100, 1)
        self.num(r, 1, "Margem de segurança (%):", self.sec("hp"), "safety_margin_pct", 0, 50, 1)
        self.choice(r, 2, "Ao ficar abaixo do mínimo:", self.sec("hp"), "on_low",
                    [("pause", "Pausar o macro"), ("stop", "Parar o macro"),
                     ("switch_target", "Trocar de alvo"), ("ignore", "Ignorar")])
        self.num(r, 3, "Queda que dispara troca (pontos %):", self.sec("hp"), "drop_threshold_pct", 1, 100, 1)
        self.num(r, 4, "…dentro de (s):", self.sec("hp"), "drop_window_s", 0.5, 30, 0.5)
        self.choice(r, 5, "Ao detectar a queda:", self.sec("hp"), "on_drop",
                    [("switch_target", "Interromper e trocar de alvo (TAB)"), ("ignore", "Ignorar")])
        self.num(r, 6, "Leituras para confirmar:", self.sec("hp"), "confirm_frames", 1, 10, 1, int)
        self.num(r, 7, "Suavização (0–1, maior = mais rápido):", self.sec("hp"), "ema_alpha", 0.05, 1, 0.05)
        ttk.Label(f, text="Os itens (aba Itens) são usados antes destas regras. O macro não foge: com HP baixo "
                          "ele pausa, para ou troca de alvo, conforme escolhido.", style="Muted.TLabel",
                  wraplength=800).pack(anchor="w", padx=10)

    def _items_ui(self, f):
        top = self.lf(f, "Uso automático de itens")
        self.check(top, 0, "Usar itens automaticamente", self.sec("items"), "enabled")
        self.num(top, 1, "Leituras abaixo do limite para usar:", self.sec("items"), "confirm_readings", 1, 10, 1, int)
        self.num(top, 2, "Intervalo mínimo entre itens (s):", self.sec("items"), "global_cooldown_s", 0, 30, 0.1)
        self.num(top, 3, "Verificar efeito após (s):", self.sec("items"), "verify_after_s", 0.5, 30, 0.5)
        self.num(top, 4, "Ganho mínimo esperado (%):", self.sec("items"), "min_gain_pct", 0, 100, 0.5)
        self.num(top, 5, "Desativar regra após N usos sem efeito:", self.sec("items"), "max_ineffective", 1, 20, 1, int)

        lst = self.lf(f, "Regras (o menor limite tem prioridade)")
        cols = ("ativa", "nome", "barra", "abaixo", "atalho", "recarga")
        self.rules_tv = ttk.Treeview(lst, columns=cols, show="headings", height=5, selectmode="browse")
        for c, w, lab in zip(cols, (50, 180, 60, 90, 90, 80),
                             ("Ativa", "Nome", "Barra", "Abaixo de", "Atalho", "Recarga")):
            self.rules_tv.heading(c, text=lab)
            self.rules_tv.column(c, width=w, anchor="w")
        self.rules_tv.grid(row=0, column=0, columnspan=4, sticky="we", padx=8, pady=4)
        self.rules_tv.bind("<<TreeviewSelect>>", lambda e: self._rule_selected())
        ttk.Button(lst, text="Nova regra", command=self.add_rule).grid(row=1, column=0, padx=8, pady=2, sticky="w")
        ttk.Button(lst, text="Excluir regra", command=self.del_rule).grid(row=1, column=1, padx=2, pady=2, sticky="w")

        form = self.lf(f, "Regra selecionada")
        self.rule_binder = Binder()
        self.rule_binder.on_change = self._rule_changed
        sel = self._selected_rule
        ttk.Checkbutton(form, text="Ativa", variable=self.rule_binder.var(sel, "enabled", bool, False)).grid(
            row=0, column=0, sticky="w", padx=8)
        row_label(form, "Nome:", 1)
        ttk.Entry(form, textvariable=self.rule_binder.var(sel, "name", str, "")).grid(row=1, column=1, sticky="we",
                                                                                     padx=4, pady=3)
        row_label(form, "Barra:", 2)
        combo(form, self.rule_binder.var(sel, "bar", str, "hp"), ["hp", "ds"], 2)
        row_label(form, "Usar quando abaixo de (%):", 3)
        spin(form, self.rule_binder.var(sel, "below_pct", float, 50.0), 1, 100, 1, 3)
        row_label(form, "Atalho do item:", 4)
        combo(form, self.rule_binder.var(sel, "key", str, "8"), win32.GAME_SHORTCUTS, 4, readonly=False)
        row_label(form, "Recarga do item (s):", 5)
        spin(form, self.rule_binder.var(sel, "cooldown_s", float, 5.0), 0, 600, 0.5, 5)
        self.items_status = ttk.Label(f, text="", style="Muted.TLabel", wraplength=800)
        self.items_status.pack(anchor="w", padx=10)
        self.refresh_rules()

    def _selected_rule(self):
        sel = self.rules_tv.selection() if hasattr(self, "rules_tv") else ()
        if not sel:
            return None
        i = int(sel[0])
        rules = self.cfg["items"]["rules"]
        return rules[i] if 0 <= i < len(rules) else None

    def refresh_rules(self, select: int | None = None):
        tv = self.rules_tv
        keep = select if select is not None else (int(tv.selection()[0]) if tv.selection() else None)
        tv.delete(*tv.get_children())
        for i, r in enumerate(self.cfg["items"]["rules"]):
            tv.insert("", "end", iid=str(i), values=("✔" if r.get("enabled") else "—", r.get("name", ""),
                                                     str(r.get("bar", "")).upper(), f"{float(r.get('below_pct', 0)):g}%",
                                                     r.get("key", ""), f"{float(r.get('cooldown_s', 0)):g} s"))
        if keep is not None and 0 <= keep < len(self.cfg["items"]["rules"]):
            tv.selection_set(str(keep))
        self.rule_binder.reload()

    def _rule_selected(self):
        self.rule_binder.reload()

    def _rule_changed(self):
        self.mark_dirty()
        sel = self.rules_tv.selection()
        r = self._selected_rule()
        if sel and r is not None:
            self.rules_tv.item(sel[0], values=("✔" if r.get("enabled") else "—", r.get("name", ""),
                                               str(r.get("bar", "")).upper(), f"{float(r.get('below_pct', 0)):g}%",
                                               r.get("key", ""), f"{float(r.get('cooldown_s', 0)):g} s"))

    def add_rule(self):
        rules = self.cfg["items"]["rules"]
        rules.append({"name": f"Item {len(rules) + 1}", "enabled": False, "bar": "hp", "below_pct": 50.0,
                      "key": "8", "cooldown_s": 5.0})
        self.refresh_rules(select=len(rules) - 1)
        self.mark_dirty()

    def del_rule(self):
        sel = self.rules_tv.selection()
        if not sel:
            return
        self.cfg["items"]["rules"].pop(int(sel[0]))
        self.refresh_rules(select=None)
        self.mark_dirty()

    def _tab_combat(self, parent):
        t = self.frame_tab(parent, "Combate")
        m = self.lf(t, "Modo de combate")
        self.combat_mode_var = self.choice(m, 0, "Modo:", self.sec("combat"), "mode",
                    [("normal", "Normal — espera a barra do alvo sumir"),
                     ("hitkill", "Hitkill — troca de alvo assim que o golpe fatal acerta")], width=52)
        self.num(m, 1, "Intervalo entre ataques no modo normal (s):", self.sec("timing"), "attack_interval_s",
                 0.05, 30, 0.05)
        ttk.Label(m, text="Hitkill: para monstros que morrem num golpe. Quando a barra do alvo começa a descer "
                          "de forma contínua (animação do golpe), o macro já seleciona e ataca o próximo, sem "
                          "esperar a animação. Monstros que não morrem num golpe (barra cai um degrau e para) "
                          "continuam sendo atacados normalmente.", style="Muted.TLabel", wraplength=780,
                  justify="left").grid(row=2, column=0, columnspan=3, sticky="w", padx=8, pady=4)
        h = self.lf(t, "Ajustes do modo hitkill")
        hk = self.sec("combat", "hitkill")
        self.num(h, 0, "Leitura da barra do alvo a cada (s):", hk, "poll_s", 0.02, 1.0, 0.01)
        self.num(h, 1, "Queda mínima para considerar golpe fatal (%):", hk, "hit_drop_pct", 0.5, 100, 0.5)
        self.num(h, 2, "Leituras seguidas em queda para confirmar:", hk, "confirm_readings", 1, 10, 1, int)
        self.num(h, 3, "Alvo novo abaixo deste HP é verificado (%):", hk, "fresh_min_hp_pct", 10, 100, 1)
        self.num(h, 4, "Intervalo da verificação de alvo morrendo (s):", hk, "dying_check_s", 0.03, 1.0, 0.01)
        self.num(h, 5, "Repetir o ataque se o golpe não acertou após (s):", hk, "reattack_s", 0.1, 10, 0.05)
        self.num(h, 6, "Trocar de alvo após N ataques sem acerto:", hk, "max_attacks_without_hit", 1, 50, 1, int)
        self.num(h, 7, "TABs extras para pular alvos morrendo:", hk, "extra_tab_attempts", 0, 20, 1, int)
        ttk.Label(t, text="Se você notar monstros ficando vivos com pouca vida depois da troca, o golpe pode ser "
                          "cancelado ao trocar cedo demais: aumente a 'Queda mínima' (ex.: 30–50%) para trocar "
                          "mais perto do fim da animação.", style="Muted.TLabel", wraplength=800,
                  justify="left").pack(anchor="w", padx=12, pady=4)
        self.kpm_lbl = ttk.Label(t, text="", style="Ok.TLabel")
        self.kpm_lbl.pack(anchor="w", padx=12)

    # ------------------------------------------------------------ habilidades
    SKILL_COLS = ("ativa", "nome", "atalho", "recarga", "area", "ds")

    def _tab_skills(self, parent):
        t = self.frame_tab(parent, "Habilidades")
        sk = self.sec("combat", "skills")
        top = self.lf(t, "Uso de habilidades do Digimon")
        self.check(top, 0, "Usar habilidades no combate (respeitando a recarga de cada uma)", sk, "enabled")
        self.check(top, 1, "Farm SÓ com habilidades (nunca usa o ataque básico; espera a próxima ficar pronta)",
                   sk, "only_skills")
        self.num(top, 2, "Intervalo mínimo entre habilidades (s):", sk, "gap_s", 0.0, 10, 0.1)
        self.num(top, 3, "Folga somada à recarga (s):", sk, "cooldown_margin_s", 0.0, 10, 0.1)
        self.num(top, 4, "\"Perto do personagem\" (fração da tela):", sk, "near_radius_frac", 0.05, 1.0, 0.05)
        ttk.Label(top, text="A primeira habilidade pronta da lista é usada (ordem = prioridade). Habilidades só são "
                            "usadas com um monstro validado no painel do alvo. Para repor o DS gasto, ative uma "
                            "regra de DS em HP / DS e itens → Itens.", style="Muted.TLabel", wraplength=780,
                  justify="left").grid(row=5, column=0, columnspan=3, sticky="w", padx=8, pady=4)

        lst = self.lf(t, "Habilidades (de cima para baixo = prioridade)")
        self.skills_tv = ttk.Treeview(lst, columns=self.SKILL_COLS, show="headings", height=6, selectmode="browse")
        for c, w, lab in zip(self.SKILL_COLS, (50, 190, 70, 80, 130, 80),
                             ("Ativa", "Nome", "Atalho", "Recarga", "Em área", "DS mín.")):
            self.skills_tv.heading(c, text=lab)
            self.skills_tv.column(c, width=w, anchor="w")
        self.skills_tv.grid(row=0, column=0, columnspan=5, sticky="we", padx=8, pady=4)
        self.skills_tv.bind("<<TreeviewSelect>>", lambda e: self.skill_binder.reload())
        for i, (txt, cmd) in enumerate((("Nova", self.add_skill), ("Excluir", self.del_skill),
                                        ("▲ Subir", lambda: self.move_skill(-1)),
                                        ("▼ Descer", lambda: self.move_skill(1)))):
            ttk.Button(lst, text=txt, command=cmd).grid(row=1, column=i, padx=(8 if i == 0 else 2, 2), pady=2,
                                                        sticky="w")

        form = self.lf(t, "Habilidade selecionada")
        self.skill_binder = Binder()
        self.skill_binder.on_change = self._skill_changed
        sel = self._selected_skill
        ttk.Checkbutton(form, text="Ativa", variable=self.skill_binder.var(sel, "enabled", bool, False)).grid(
            row=0, column=0, sticky="w", padx=8)
        row_label(form, "Nome:", 1)
        ttk.Entry(form, textvariable=self.skill_binder.var(sel, "name", str, "")).grid(row=1, column=1,
                                                                                      sticky="we", padx=4, pady=3)
        row_label(form, "Atalho:", 2)
        combo(form, self.skill_binder.var(sel, "key", str, "F1"), win32.GAME_SHORTCUTS, 2, readonly=False)
        row_label(form, "Recarga (s):", 3)
        spin(form, self.skill_binder.var(sel, "cooldown_s", float, 5.0), 0, 600, 0.5, 3)
        ttk.Checkbutton(form, text="Em área (só usar com vários monstros perto)",
                        variable=self.skill_binder.var(sel, "area", bool, False)).grid(row=4, column=0, columnspan=2,
                                                                                       sticky="w", padx=8)
        row_label(form, "Mínimo de monstros perto:", 5)
        spin(form, self.skill_binder.var(sel, "min_monsters", int, 1), 1, 50, 1, 5, fmt="%.0f")
        row_label(form, "DS mínimo para usar (%):", 6)
        spin(form, self.skill_binder.var(sel, "min_ds_pct", float, 0.0), 0, 100, 1, 6)
        ttk.Label(form, text="Com DS mínimo > 0 o macro confere se a habilidade saiu: se o DS não cair ~1 s depois "
                             "(o jogo ignorou a tecla), a recarga é cancelada e ela é usada de novo na hora. "
                             "Deixe 0 em habilidades que não gastam DS do Digimon (ex.: do Tamer).",
                  style="Muted.TLabel", wraplength=420, justify="left").grid(row=7, column=0, columnspan=2,
                                                                             sticky="w", padx=8, pady=4)
        self.skills_status = ttk.Label(t, text="", style="Muted.TLabel", wraplength=800)
        self.skills_status.pack(anchor="w", padx=10)
        self.refresh_skills()

    def _skill_list(self):
        return self.cfg.combat.skills.setdefault("list", [])

    def _selected_skill(self):
        sel = self.skills_tv.selection() if hasattr(self, "skills_tv") else ()
        if not sel:
            return None
        i = int(sel[0])
        lst = self._skill_list()
        return lst[i] if 0 <= i < len(lst) else None

    def _skill_row(self, s):
        return ("✔" if s.get("enabled") else "—", s.get("name", ""), s.get("key", ""),
                f"{float(s.get('cooldown_s', 0)):g} s",
                f"sim, ≥{int(s.get('min_monsters', 1))} monstros" if s.get("area") else "não",
                f"{float(s.get('min_ds_pct', 0)):g}%")

    def _skills_warning(self):
        low = [s.get("name", s.get("key")) for s in self._skill_list()
               if s.get("enabled") and float(s.get("cooldown_s", 0)) < 1.0]
        if low and hasattr(self, "skills_status"):
            self.skills_status.configure(
                text=f"⚠ Recarga abaixo de 1 s em: {', '.join(low)}. O macro aperta a tecla a cada intervalo e o jogo "
                     f"ignora enquanto ela recarrega. Informe a recarga real (o número que aparece no ícone da barra "
                     f"de atalhos ao usar).", style="Bad.TLabel")
        elif hasattr(self, "skills_status"):
            self.skills_status.configure(text="", style="Muted.TLabel")

    def refresh_skills(self, select: int | None = None):
        tv = self.skills_tv
        keep = select if select is not None else (int(tv.selection()[0]) if tv.selection() else None)
        tv.delete(*tv.get_children())
        for i, s in enumerate(self._skill_list()):
            tv.insert("", "end", iid=str(i), values=self._skill_row(s))
        if keep is not None and 0 <= keep < len(self._skill_list()):
            tv.selection_set(str(keep))
        self.skill_binder.reload()
        self._skills_warning()

    def _skill_changed(self):
        self.mark_dirty()
        sel = self.skills_tv.selection()
        s = self._selected_skill()
        if sel and s is not None:
            self.skills_tv.item(sel[0], values=self._skill_row(s))
        self._skills_warning()

    def add_skill(self):
        lst = self._skill_list()
        lst.append({"name": f"Habilidade {len(lst) + 1}", "enabled": False, "key": "F1", "cooldown_s": 5.0,
                    "area": False, "min_monsters": 1, "min_ds_pct": 0.0})
        self.refresh_skills(select=len(lst) - 1)
        self.mark_dirty()

    def del_skill(self):
        sel = self.skills_tv.selection()
        if not sel:
            return
        self._skill_list().pop(int(sel[0]))
        self.refresh_skills(select=None)
        self.mark_dirty()

    def move_skill(self, delta: int):
        sel = self.skills_tv.selection()
        if not sel:
            return
        i, lst = int(sel[0]), self._skill_list()
        j = i + delta
        if 0 <= j < len(lst):
            lst[i], lst[j] = lst[j], lst[i]
            self.refresh_skills(select=j)
            self.mark_dirty()

    def _tab_target(self, parent):
        sub = parent
        f = self.frame_tab(sub, "Alvo")
        self.target_editor = ColorRegionEditor(
            f, self, "Barra de HP do alvo selecionado (topo da tela, aparece após o TAB)",
            self.sec("target_panel"), lambda fr, s: analyze_target(fr, self.cfg), "Mín. de pixels com a cor (%):")
        self.target_editor.pack(fill="x", padx=8, pady=6)
        ttk.Label(f, text="Teste com um monstro selecionado (deve dar ALVO VÁLIDO) e sem alvo (deve falhar). "
                          "Enquanto a barra existir o alvo é considerado vivo.", style="Muted.TLabel",
                  wraplength=800).pack(anchor="w", padx=10)
        inv = self.lf(f, "Alvos que NÃO são monstros (opcional)")
        self.inv_editor = ColorRegionEditor(inv, self, "Cores da barra de jogadores/NPC (se forem diferentes)",
                                            self.sec("target_panel"), lambda fr, s: analyze_target(fr, self.cfg),
                                            color_key="invalid_colors", tol_key="invalid_tolerance", show_min=False,
                                            preview_h=40)
        self.inv_editor.pack(fill="x", padx=4, pady=4)

        f = self.frame_tab(sub, "Perfis de monstro")
        self.check(f, 0, "Atacar somente alvos que correspondam a um perfil ativo", self.sec("target_profiles"),
                   "only_matching").grid(padx=10, pady=6)
        ttk.Label(f, text="A cor é só um filtro: escolha uma região pequena do painel do alvo (ex.: retrato) e "
                          "teste com o monstro certo e com outro. O perfil é verificado uma vez por alvo, logo "
                          "após o TAB.", style="Muted.TLabel", wraplength=820).grid(row=1, column=0, columnspan=2,
                                                                                    sticky="w", padx=10)
        left = ttk.Frame(f)
        left.grid(row=2, column=0, sticky="nsw", padx=8, pady=4)
        self.prof_tv = ttk.Treeview(left, columns=("ativo", "nome"), show="headings", height=14, selectmode="browse")
        self.prof_tv.heading("ativo", text="Ativo")
        self.prof_tv.heading("nome", text="Nome")
        self.prof_tv.column("ativo", width=50)
        self.prof_tv.column("nome", width=170)
        self.prof_tv.pack(fill="y", expand=True)
        self.prof_tv.bind("<<TreeviewSelect>>", lambda e: self._profile_selected())
        btns = ttk.Frame(left)
        btns.pack(fill="x", pady=4)
        ttk.Button(btns, text="Novo", command=self.add_profile).pack(side="left", padx=2)
        ttk.Button(btns, text="Duplicar", command=self.dup_profile).pack(side="left", padx=2)
        ttk.Button(btns, text="Excluir", command=self.del_profile).pack(side="left", padx=2)
        right = ttk.Frame(f)
        right.grid(row=2, column=1, sticky="nsew", padx=4, pady=4)
        f.columnconfigure(1, weight=1)
        self.prof_binder = Binder()
        self.prof_binder.on_change = self._profile_changed
        top = ttk.Frame(right)
        top.pack(fill="x")
        ttk.Label(top, text="Nome:").pack(side="left", padx=4)
        ttk.Entry(top, textvariable=self.prof_binder.var(self._selected_profile, "name", str, ""), width=28).pack(
            side="left", padx=4)
        ttk.Checkbutton(top, text="Ativo", variable=self.prof_binder.var(self._selected_profile, "active", bool,
                                                                         False)).pack(side="left", padx=8)
        self.prof_editor = ColorRegionEditor(right, self, "Perfil selecionado", self._selected_profile,
                                             analyze_profile, "Mín. de pixels coincidentes (%):", preview_h=70)
        self.prof_editor.pack(fill="x", pady=4)
        self.refresh_profiles()

    def _selected_profile(self):
        sel = self.prof_tv.selection() if hasattr(self, "prof_tv") else ()
        if not sel:
            return None
        i = int(sel[0])
        profs = self.cfg["target_profiles"]["profiles"]
        return profs[i] if 0 <= i < len(profs) else None

    def refresh_profiles(self, select: int | None = None):
        tv = self.prof_tv
        tv.delete(*tv.get_children())
        for i, p in enumerate(self.cfg["target_profiles"]["profiles"]):
            tv.insert("", "end", iid=str(i), values=("✔" if p.get("active") else "—", p.get("name", "")))
        if select is not None and 0 <= select < len(self.cfg["target_profiles"]["profiles"]):
            tv.selection_set(str(select))
        self._profile_selected()

    def _profile_selected(self):
        self.prof_binder.reload()
        self.prof_editor.reload()

    def _profile_changed(self):
        self.mark_dirty()
        sel = self.prof_tv.selection()
        p = self._selected_profile()
        if sel and p is not None:
            self.prof_tv.item(sel[0], values=("✔" if p.get("active") else "—", p.get("name", "")))

    def add_profile(self):
        profs = self.cfg["target_profiles"]["profiles"]
        profs.append({"name": f"Perfil {len(profs) + 1}", "active": True,
                      "roi": list(self.cfg.target_panel.roi), "colors": [], "tolerance": 20, "min_pixels_pct": 1.0})
        self.refresh_profiles(select=len(profs) - 1)
        self.mark_dirty()

    def dup_profile(self):
        p = self._selected_profile()
        if p is None:
            return
        profs = self.cfg["target_profiles"]["profiles"]
        q = copy.deepcopy(p)
        q["name"] = f"{p.get('name', 'Perfil')} (cópia)"
        profs.append(q)
        self.refresh_profiles(select=len(profs) - 1)
        self.mark_dirty()

    def del_profile(self):
        sel = self.prof_tv.selection()
        if not sel:
            return
        self.cfg["target_profiles"]["profiles"].pop(int(sel[0]))
        self.refresh_profiles()
        self.mark_dirty()

    def _tab_monsters(self, parent):
        t = self.frame_tab(parent, "Monstros")
        md = self.sec("monster_detection")
        top = self.lf(t, "Como reconhecer monstros na tela")
        self.choice(top, 0, "Modo:", md, "mode",
                    [("barra", "Barrinha de HP sob o nome (recomendado no DMO)"),
                     ("mancha", "Cor do corpo do monstro")], width=46)
        self.num(top, 1, "Confiança mínima (0–1):", md, "min_confidence", 0.05, 1.0, 0.05)
        exc = ttk.Frame(top)
        exc.grid(row=2, column=0, columnspan=3, sticky="we", padx=8, pady=4)
        ttk.Label(exc, text="Regiões ignoradas (UI, chat…):").pack(side="left")
        self.exc_lbl = ttk.Label(exc, text="", style="Muted.TLabel")
        self.exc_lbl.pack(side="left", padx=6)
        ttk.Button(exc, text="Adicionar…", command=self.add_exclusion).pack(side="left", padx=2)
        ttk.Button(exc, text="Limpar", command=self.clear_exclusions).pack(side="left", padx=2)
        self._update_exc_label()

        self.mon_editor = ColorRegionEditor(t, self, "Área de busca e cores (região = onde procurar monstros)",
                                            md, lambda fr, s: analyze_monsters(fr, self.cfg), show_min=False,
                                            preview_h=200)
        self.mon_editor.test_btn.configure(text="Testar detecção")
        self.mon_editor.pack(fill="x", padx=8, pady=4)

        sz = self.lf(t, "Tamanhos (modo barrinha, em pixels da captura)")
        b = self.sec("monster_detection", "bar")
        self.num(sz, 0, "Largura mín.:", b, "min_w_px", 1, 400, 1, int)
        self.num(sz, 0, "Largura máx.:", b, "max_w_px", 1, 600, 1, int, col=2)
        self.num(sz, 1, "Altura mín.:", b, "min_h_px", 1, 50, 1, int)
        self.num(sz, 1, "Altura máx.:", b, "max_h_px", 1, 80, 1, int, col=2)
        self.num(sz, 2, "Trecho horizontal mín. (px):", b, "open_len_px", 3, 200, 1, int)
        bl = self.lf(t, "Tamanhos (modo cor do corpo, fração da tela)")
        b2 = self.sec("monster_detection", "blob")
        self.num(bl, 0, "Área mín.:", b2, "min_area_frac", 0.00001, 0.5, 0.0001)
        self.num(bl, 0, "Área máx.:", b2, "max_area_frac", 0.0001, 1.0, 0.001, col=2)
        self.num(bl, 1, "Solidez mín.:", b2, "min_solidity", 0.0, 1.0, 0.05)

    def _update_exc_label(self):
        n = len(self.cfg.monster_detection.get("exclude_rois", []) or [])
        self.exc_lbl.configure(text=f"{n} região(ões)")

    def add_exclusion(self):
        def done(roi):
            self.cfg.monster_detection.setdefault("exclude_rois", []).append(roi)
            self._update_exc_label()
            self.mark_dirty()
        self.open_picker("region", done)

    def clear_exclusions(self):
        self.cfg.monster_detection["exclude_rois"] = []
        self._update_exc_label()
        self.mark_dirty()

    def _tab_patrol(self, parent):
        t = self.frame_tab(parent, "Patrulha")
        nv = self.sec("navigation")
        on = self.lf(t, "Quando não houver monstros por perto")
        self.patrol_var = self.binder.var(nv, "enabled", bool)
        ttk.Checkbutton(on, text="Patrulhar o ninho (andar com W/A/S/D procurando monstros)",
                        variable=self.patrol_var).grid(row=0, column=0, columnspan=3, sticky="w", padx=8, pady=3)
        self.num(on, 1, "Só patrulhar depois de (s) sem monstros:", nv, "patrol_after_idle_s", 0, 600, 1)
        self.num(on, 2, "Parado: TAB de verificação a cada (s):", nv, "respawn_probe_s", 0.3, 30, 0.1)
        ttk.Label(on, text="Desligada (ou durante a espera), o personagem fica no lugar aguardando o respawn — "
                           "ideal quando as habilidades em área limpam o ninho e os monstros voltam ali mesmo. "
                           "Com espera > 0, ele só sai andando se ninguém reaparecer nesse tempo.",
                  style="Muted.TLabel", wraplength=780, justify="left").grid(row=3, column=0, columnspan=3,
                                                                             sticky="w", padx=8, pady=4)
        a = self.lf(t, "Ninho e passos")
        self.num(a, 0, "Raio do ninho (unidades ≈ s andando):", nv, "nest_radius", 0.5, 60, 0.5)
        self.num(a, 1, "Duração de um passo (s):", nv, "step_duration_s", 0.05, 3, 0.05)
        self.num(a, 2, "Passo curto quando incerto (s):", nv, "min_step_duration_s", 0.05, 3, 0.05)
        self.choice(a, 3, "Padrão:", nv, "pattern", [("spiral", "Espiral a partir do centro"),
                                                     ("sweep", "Varredura em linhas")])
        self.num(a, 4, "Revisitar área após (s):", nv, "revisit_after_s", 5, 3600, 5)
        self.num(a, 5, "Incerteza máxima antes de voltar:", nv, "max_uncertainty", 0.2, 20, 0.1)
        self.num(a, 6, "Margem até o limite:", nv, "boundary_margin", 0, 10, 0.1)
        m = self.lf(t, "Movimento (calibrar com o personagem em área aberta)")
        self.ppu_var = self.binder.var(nv, "px_per_unit", float)
        row_label(m, "Pixels por unidade:", 0)
        spin(m, self.ppu_var, 1, 5000, 1, 0)
        ttk.Button(m, text="Medir agora (envia W/S/A/D)", command=self.measure_movement).grid(row=0, column=2, padx=6)
        self.num(m, 1, "Bloqueio: movimento visual < (fração do esperado):", nv, "blocked_ratio", 0.0, 1.0, 0.05)
        self.check(m, 2, "Usar o deslocamento visual do cenário", nv, "use_visual_motion")
        row_label(m, "Direção de cada tecla:", 3)
        dirs = ttk.Frame(m)
        dirs.grid(row=3, column=1, columnspan=2, sticky="w")
        inv = {tuple(v): k for k, v in DIRECTION_LABELS.items()}
        self.dir_vars = {}
        for i, d in enumerate(("forward", "backward", "left", "right")):
            ttk.Label(dirs, text=f"{self.cfg['keys'][d]} →").grid(row=0, column=2 * i, padx=(6, 2))
            var = tk.StringVar(value=inv.get(tuple(self.cfg.navigation.direction_vectors[d]), "frente"))

            def write(*_, d=d, var=var):
                self.cfg.navigation.direction_vectors[d] = list(DIRECTION_LABELS[var.get()])
                self.mark_dirty()
            var.trace_add("write", write)
            ttk.Combobox(dirs, textvariable=var, values=list(DIRECTION_LABELS), width=9, state="readonly").grid(
                row=0, column=2 * i + 1)
            self.dir_vars[d] = var
        self.move_result = ttk.Label(t, text="", style="Muted.TLabel", justify="left")
        self.move_result.pack(anchor="w", padx=12, pady=4)
        ttk.Label(t, text="Deixe o personagem no CENTRO do ninho ao clicar em Iniciar: esse ponto vira a referência.",
                  style="Muted.TLabel").pack(anchor="w", padx=12)

    def _tab_timing(self):
        t = self.frame_tab(self.nb, "Temporização e segurança")
        tm = self.sec("timing")
        a = self.lf(t, "Temporização")
        fields = [("start_countdown_s", "Contagem antes de iniciar (s):", 0, 60, 0.5),
                  ("loop_interval_s", "Intervalo entre verificações (s):", 0.01, 5, 0.01),
                  ("after_tab_s", "Atraso após TAB (s):", 0.01, 5, 0.01),
                  ("tab_interval_s", "Intervalo mínimo entre TABs (s):", 0.05, 10, 0.05),
                  ("attack_interval_s", "Intervalo entre ataques (s):", 0.05, 30, 0.05),
                  ("combat_poll_s", "Verificação durante o combate (s):", 0.02, 5, 0.01),
                  ("hp_check_interval_s", "Verificação de HP (s):", 0.05, 10, 0.05),
                  ("combat_timeout_s", "Tempo máximo de um combate (s):", 1, 600, 1)]
        for i, (k, lab, lo, hi, inc) in enumerate(fields):
            self.num(a, i, lab, tm, k, lo, hi, inc)
        self.num(a, len(fields), "Capturas sem monstro antes de patrulhar:", tm, "search_frames_before_patrol",
                 1, 100, 1, int)
        s = self.lf(t, "Seleção e segurança")
        tg = self.sec("targeting")
        self.num(s, 0, "TABs por tentativa de seleção:", tg, "max_tab_attempts", 1, 50, 1, int)
        self.num(s, 1, "TABs após cada passo de patrulha:", tg, "max_tab_attempts_after_step", 0, 20, 1, int)
        self.num(s, 2, "Capturas sem alvo para encerrar combate:", tg, "target_lost_confirm_frames", 1, 20, 1, int)
        self.check(s, 3, "Só apertar TAB se um monstro estiver visível na tela", tg, "require_visual_candidate")
        self.num(s, 6, "Pausar após N TABs sem resposta do jogo (0 = nunca):", tg, "max_unanswered_tabs", 0, 500, 1,
                 int)
        rc = self.sec("recovery")
        self.num(s, 4, "Máx. falhas de captura seguidas:", rc, "max_capture_failures", 1, 100, 1, int)
        self.num(s, 5, "Máx. recuperações de erro:", rc, "max_error_recoveries", 0, 100, 1, int)
        lg = self.lf(t, "Registro")
        self.choice(lg, 0, "Nível do log:", self.sec("logging"), "level",
                    [("INFO", "Normal"), ("DEBUG", "Detalhado (diagnóstico)")])
        self.check(lg, 1, "Salvar capturas anotadas em logs/frames (por sessão, em JPEG)", self.sec("logging"),
                   "save_debug_frames")
        self.num(lg, 2, "Máximo de capturas por sessão (0 = sem limite):", self.sec("logging"), "max_debug_frames",
                 0, 100000, 50, int)
        ttk.Label(lg, text="Cada Iniciar → Parar é uma sessão (registro + capturas). Ao iniciar, o macro apaga "
                           "as sessões antigas e mantém só a última e a penúltima.", style="Muted.TLabel",
                  wraplength=700, justify="left").grid(row=3, column=0, columnspan=3, sticky="w", padx=8, pady=4)

    # ================================================================ controle
    def _controls(self):
        root = self.bottom
        self.icons = {k: make_icon(k, 18) for k in ("play", "pause", "stop")}
        bar = ttk.Frame(root)
        bar.pack(fill="x", padx=9, pady=(6, 0))
        ttk.Button(bar, text="Salvar configuração", command=self.save).pack(side="left")
        self.dirty_lbl = ttk.Label(bar, text="" if not self.dirty else "● alterações não salvas",
                                   style="Bad.TLabel")
        self.dirty_lbl.pack(side="left", padx=8)
        ttk.Label(bar, text=f"Atalhos: {self.cfg.hotkeys.pause_resume} pausa/retoma · {self.cfg.hotkeys.stop} "
                            f"para · {self.cfg.hotkeys.emergency_stop} emergência", style="Muted.TLabel").pack(
            side="right")
        btns = ttk.Frame(root)
        btns.pack(fill="x", padx=6, pady=6)
        for i in range(3):
            btns.columnconfigure(i, weight=1, uniform="b")
        self.start_btn = ttk.Button(btns, text="  Iniciar", image=self.icons["play"], compound="left",
                                    style="Start.TButton", command=self.start)
        self.pause_btn = ttk.Button(btns, text="  Pausar", image=self.icons["pause"], compound="left",
                                    style="Pause.TButton", command=self.pause)
        self.stop_btn = ttk.Button(btns, text="  Parar", image=self.icons["stop"], compound="left",
                                   style="Stop.TButton", command=self.stop)
        self.start_btn.grid(row=0, column=0, sticky="we", padx=3)
        self.pause_btn.grid(row=0, column=1, sticky="we", padx=3)
        self.stop_btn.grid(row=0, column=2, sticky="we", padx=3)
        self.banner = tk.Label(root, text="Parado", bg="#616161", fg="white", font=("Segoe UI", 15, "bold"),
                               pady=6)
        self.banner.pack(fill="x", padx=9, pady=(0, 4))
        logf = ttk.Frame(root)
        logf.pack(fill="x", padx=9, pady=(0, 8))
        self.log_txt = tk.Text(logf, height=8, bg=BG2, fg=FG, insertbackground=FG, relief="flat",
                               font=("Consolas", 9), wrap="word", highlightthickness=1,
                               highlightbackground="#3a3a3a", highlightcolor="#3a3a3a")
        sb = ttk.Scrollbar(logf, orient="vertical", command=self.log_txt.yview)
        self.log_txt.configure(yscrollcommand=sb.set)
        self.log_txt.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.log_txt.tag_configure("warn", foreground="#ffb74d")
        self.log_txt.tag_configure("err", foreground="#e57373")
        self.log_txt.tag_configure("muted", foreground=MUTED)
        self._update_buttons()

    def _set_pause_look(self, paused: bool):
        if paused:
            self.pause_btn.configure(text="  Retomar", image=self.icons["play"])
        else:
            self.pause_btn.configure(text="  Pausar", image=self.icons["pause"])

    def save(self) -> bool:
        try:
            save_config(self.cfg, self.cfg_path)
        except ConfigError as exc:
            messagebox.showerror("Configuração inválida", str(exc))
            return False
        self.dirty = False
        self.dirty_lbl.configure(text="✔ salvo", style="Ok.TLabel")
        self.log(f"Configuração salva em {self.cfg_path}")
        if self.runner.apply_config(self.cfg_path):
            self.dirty_lbl.configure(text="✔ salvo e aplicado ao macro em execução", style="Ok.TLabel")
        return True

    def start(self):
        if self.runner.running:
            return
        if not self.save():
            return
        self.link.clear_image()
        try:
            self.runner.start(self.cfg_path)
        except Exception as exc:
            messagebox.showerror("Não foi possível iniciar", str(exc))
            return
        self.log("Macro iniciado. Atalhos: "
                 f"{self.cfg.hotkeys.pause_resume} pausa/retoma · {self.cfg.hotkeys.stop} para · "
                 f"{self.cfg.hotkeys.emergency_stop} emergência")
        self._update_buttons()

    def pause(self):
        if self.runner.running:
            self._set_pause_look(self.runner.toggle_pause())

    def stop(self):
        self.runner.stop()

    def _update_buttons(self):
        running = self.runner.running
        self.start_btn.state(["disabled"] if running else ["!disabled"])
        self.pause_btn.state(["!disabled"] if running else ["disabled"])
        self.stop_btn.state(["!disabled"] if running else ["disabled"])
        if not running:
            self._set_pause_look(False)

    def _poll(self):
        try:
            for _ in range(200):
                level, msg = self.log_q.get_nowait()
                tag = "err" if level >= logging.ERROR else "warn" if level >= logging.WARNING else ""
                self.log_txt.insert("end", msg + "\n", tag)
                self.log_txt.see("end")
        except queue.Empty:
            pass
        lines = int(self.log_txt.index("end-1c").split(".")[0])
        if lines > 3000:
            self.log_txt.delete("1.0", f"{lines - 2500}.0")
        st = self.runner.state()
        text, color = STATE_LABELS.get(st, (st.value, "#616161"))
        if self.runner.running and self.runner.countdown_left > 0:
            text = f"Iniciando em {self.runner.countdown_left:.0f} s"
        if st == State.PAUSED and self.runner.control and self.runner.control.pause_reason:
            text = f"Pausado — {self.runner.control.pause_reason}"[:80]
        if self.runner.waiting_focus:
            text, color = "Aguardando o jogo em primeiro plano", "#8d6e00"
        self.banner.configure(text=text, bg=color)
        if self.runner.control is not None and self.runner.running:
            self._set_pause_look(self.runner.control.paused)
        self._poll_captcha()
        if self.runner.bot is not None and hasattr(self, "kpm_lbl"):
            kt = self.runner.bot.kill_times
            if kt:
                now = self.runner.bot.clock.now()
                recent = [x for x in kt if now - x <= 60]
                self.kpm_lbl.configure(text=f"Nesta execução: {len(kt)} abates · {len(recent)} no último minuto · "
                                            f"trocas hitkill {self.runner.bot.stats['hitkill_switches']} · "
                                            f"habilidades {self.runner.bot.stats['skills_used']}")
        if self.runner.bot is not None and hasattr(self, "skills_status"):
            used = self.runner.bot.skills.summary()
            if used and "⚠" not in str(self.skills_status.cget("text")):
                self.skills_status.configure(text="Nesta execução: " + ", ".join(f"{k}: {v}x" for k, v in used.items()))
        if self.runner.bot is not None and hasattr(self, "items_status"):
            self.items_status.configure(text="Itens nesta execução: " + ", ".join(
                f"{k}: {v['usos']} uso(s){' (desativada)' if v['desativada'] else ''}"
                for k, v in self.runner.bot.items.summary().items()))
        if self.runner.bot is not None:
            self.dungeon_tab.update_run(self.runner.bot)
            self.buffs_tab.update_run(self.runner.bot)
        self._update_buttons()
        self.root.after(150, self._poll)

    def _window_handle(self) -> int:
        try:
            return int(str(self.root.wm_frame()), 16)
        except Exception:
            return 0

    def _taskbar_alert(self, on: bool):
        """Barra de tarefas: botão piscando + ícone com barra amarela enquanto o CAPTCHA estiver pendente."""
        res = win32.taskbar_attention(self._window_handle(), on)
        if res:
            self.log(f"Barra de tarefas: {res}")

    def _poll_captcha(self):
        bot = self.runner.bot
        info = bot.captcha if (bot is not None and self.runner.running) else None
        if info is None:
            if self.captcha_alert is not None:
                self.captcha_alert.destroy()
                self.captcha_alert = None
                self._taskbar_alert(False)
            return
        if self.captcha_alert is None or self.captcha_alert.info is not info:
            if self.captcha_alert is not None:
                self.captcha_alert.destroy()
            self.captcha_alert = CaptchaAlert(self, info)
            if self.cfg.captcha.get("alert_sound", True):
                alert_sound(self.root)
            if self.cfg.captcha.get("taskbar_alert", True):
                self._taskbar_alert(True)
            self.log("CAPTCHA detectado: farm parado. Responda no jogo e autorize a retomada na janela de alerta.")
        else:
            self.captcha_alert.update_view()

    def _poll_hotkeys(self):
        try:
            self.runner.poll_hotkeys()
        finally:
            self.root.after(30, self._poll_hotkeys)

    # ================================================================ ações
    def refresh_windows(self):
        self.title_cb.configure(values=self.link.list_windows())

    def capture_preview(self):
        frame = self.get_frame()
        if frame is not None:
            self.preview.show(frame)
            h, w = frame.shape[:2]
            self.log(f"Captura: {w}x{h} px, brilho médio {frame.mean():.0f}")
            for ed in (self.hp_editor, self.ds_editor, self.target_editor, self.mon_editor):
                ed.update_region_label()

    def live_source(self):
        self.link.clear_image()
        self.src_lbl.configure(text="Fonte: captura ao vivo")

    def diagnose(self, delay_s: float = 5.0):
        if self.runner.running:
            messagebox.showerror("Diagnóstico", "Pare o macro antes de rodar o diagnóstico.")
            return
        if not messagebox.askokcancel(
                "Diagnóstico de segundo plano",
                "Deixe o personagem perto de monstros.\n\nDepois de clicar em OK você terá 5 segundos para clicar "
                "em OUTRA janela (não minimize o jogo). O macro vai enviar TAB ao jogo por cada método e verificar "
                "se o painel do alvo mudou."):
            return
        self.diag_btn.state(["disabled"])
        self.log("Diagnóstico em 5 s — clique agora em outra janela (sem minimizar o jogo).")
        cfg = copy.deepcopy(self.cfg)

        def work():
            import time as _t
            if not self.link.simulate:
                _t.sleep(delay_s)
            try:
                self._diag_result = ("ok", self.link.diagnose_background(cfg))
            except Exception as exc:
                self._diag_result = ("erro", str(exc))
        threading.Thread(target=work, daemon=True).start()
        self.root.after(200, self._diag_check)

    def _diag_check(self):
        if self._diag_result is None:
            self.root.after(200, self._diag_check)
            return
        kind, res = self._diag_result
        self._diag_result = None
        self.diag_btn.state(["!disabled"])
        if kind == "erro":
            self.log(f"Diagnóstico falhou: {res}")
            return
        for r in res:
            status = {True: "FUNCIONOU", False: "sem efeito", None: "inválido"}[r.worked]
            self.log(f"  • {r.label}: {status} — {r.detail}")
        summary = summarize(res)
        self.log(summary)
        ok = next((r for r in res if r.worked), None)
        if ok is not None:
            if messagebox.askyesno("Diagnóstico", f"{summary}\n\nUsar '{ok.label}' agora?"):
                self.backend_var.set(BACKENDS[ok.method])
                self.save()
        elif any(r.worked is False for r in res):
            if messagebox.askyesno("Diagnóstico", f"{summary}\n\nAtivar 'Aguardar quando o jogo sair do primeiro "
                                                  f"plano'?"):
                self.unfocused_var.set(True)
                self.save()
        else:
            messagebox.showinfo("Diagnóstico", summary)

    def test_tab(self, delay_ms: int = 3000):
        self.log("Teste de TAB em 3 s — para testar em segundo plano, clique agora em outra janela.")

        def run():
            try:
                self.log(self.link.test_tab(self.cfg))
            except Exception as exc:
                self.log(f"Teste de TAB falhou: {exc}")
        self.root.after(delay_ms, run)

    def measure_movement(self):
        if not messagebox.askokcancel("Medir movimento", "O macro vai segurar W, S, A e D por 1 s cada no jogo. "
                                                         "Deixe o personagem em área aberta. Continuar?"):
            return
        try:
            report, ppu = self.link.measure_movement(self.cfg)
        except Exception as exc:
            self.move_result.configure(text=f"Medição falhou: {exc}")
            return
        self.move_result.configure(text=report)
        self.log(report.replace("\n", " | "))
        if ppu:
            self.ppu_var.set(f"{ppu:.0f}")

    def on_close(self):
        if self.runner.running:
            self.runner.stop()
            self.runner.join(3)
        if self.dirty and messagebox.askyesno("Sair", "Salvar as alterações antes de sair?"):
            if not self.save():
                return
        self.root.destroy()


def run(cfg_path="config/config.yaml", simulate=False):
    win32.set_dpi_aware()
    if win32.IS_WINDOWS:
        try:  # agrupa a janela sob o ícone do Macro DMO na barra de tarefas (e não sob o do Python)
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MacroDMO.Farm")
        except Exception:
            pass
    root = tk.Tk()
    App(root, cfg_path, simulate)
    root.mainloop()
