"""Componentes reutilizáveis da interface (tkinter/ttk)."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from ..vision.color import fit_image, hex_to_bgr, png_base64
from ..vision.roi import roi_to_px

BG = "#2b2b2b"
BG2 = "#232323"
FIELD = "#3a3a3a"
HOVER = "#474747"
PRESS = "#555555"
BORDER = "#555555"
FG = "#e6e6e6"
MUTED = "#9a9a9a"
ACCENT = "#3d7bd9"
GREEN, GREEN_H, GREEN_P = "#2e7d32", "#388e3c", "#1b5e20"
RED, RED_H, RED_P = "#c62828", "#d32f2f", "#8e0000"
GRAY, GRAY_H, GRAY_P = "#3a3a3a", "#4a4a4a", "#2a2a2a"


def _flat(st, style, bg, hover, press, fg="#ffffff", disabled_bg="#2f2f2f", disabled_fg="#777777", **kw):
    """Botão plano: mesma cor nas bordas (clam desenha bisel claro por padrão)."""
    st.configure(style, background=bg, foreground=fg, bordercolor=bg, lightcolor=bg, darkcolor=bg,
                 focuscolor=bg, relief="flat", **kw)
    states = [("disabled", disabled_bg), ("pressed", press), ("active", hover)]
    st.map(style, background=states, lightcolor=states, darkcolor=states, bordercolor=states,
           focuscolor=states, foreground=[("disabled", disabled_fg)], relief=[("pressed", "flat")])


def apply_dark_theme(root: tk.Tk) -> ttk.Style:
    """Tema escuro com cores definidas para TODOS os estados (normal, hover,
    pressionado, selecionado, somente leitura, desabilitado). O tema 'clam'
    usa fundos claros por padrão nesses estados, o que deixava texto branco
    sobre branco ao passar o mouse."""
    st = ttk.Style(root)
    try:
        st.theme_use("clam")
    except tk.TclError:
        pass
    root.configure(bg=BG)
    st.configure(".", background=BG, foreground=FG, fieldbackground=FIELD, bordercolor=BORDER,
                 lightcolor=BG, darkcolor=BG, troughcolor=BG2, selectbackground=ACCENT,
                 selectforeground="#ffffff", insertcolor=FG, arrowcolor=FG, focuscolor=BG,
                 font=("Segoe UI", 9))
    st.map(".", background=[("disabled", BG)], foreground=[("disabled", "#777777")])

    st.configure("TFrame", background=BG)
    st.configure("TLabel", background=BG, foreground=FG)
    st.configure("Muted.TLabel", foreground=MUTED)
    st.configure("Ok.TLabel", foreground="#81c784")
    st.configure("Bad.TLabel", foreground="#e57373")
    st.configure("TLabelframe", background=BG, bordercolor=BORDER, lightcolor=BG, darkcolor=BG)
    st.configure("TLabelframe.Label", background=BG, foreground=FG, font=("Segoe UI", 9, "bold"))

    # abas
    st.configure("TNotebook", background=BG, borderwidth=0, bordercolor=BORDER, lightcolor=BG, darkcolor=BG,
                 tabmargins=(2, 4, 2, 0))
    st.configure("TNotebook.Tab", background="#333333", foreground=MUTED, padding=(12, 5), bordercolor=BORDER,
                 lightcolor="#333333", darkcolor="#333333", focuscolor="#333333")
    tab_bg = [("selected", "#454545"), ("active", "#3d3d3d")]
    st.map("TNotebook.Tab", background=tab_bg, lightcolor=tab_bg, darkcolor=tab_bg, focuscolor=tab_bg,
           foreground=[("selected", "#ffffff"), ("active", FG)], expand=[("selected", (1, 1, 1, 0))])

    # botões
    _flat(st, "TButton", GRAY, GRAY_H, PRESS, fg=FG, padding=(10, 4))
    _flat(st, "Start.TButton", GREEN, GREEN_H, GREEN_P, disabled_bg="#25332a", padding=(10, 8),
          font=("Segoe UI", 11, "bold"))
    _flat(st, "Pause.TButton", "#33373d", "#40454d", "#262a2f", disabled_bg="#2a2a2a", padding=(10, 8),
          font=("Segoe UI", 11, "bold"))
    _flat(st, "Stop.TButton", RED, RED_H, RED_P, disabled_bg="#3a2a2a", padding=(10, 8),
          font=("Segoe UI", 11, "bold"))

    # campos
    field_map = dict(fieldbackground=[("readonly", FIELD), ("disabled", "#2f2f2f")],
                     foreground=[("disabled", "#777777"), ("readonly", FG)],
                     bordercolor=[("focus", ACCENT), ("active", "#6a6a6a")],
                     lightcolor=[("focus", ACCENT)], darkcolor=[("focus", ACCENT)])
    for w in ("TEntry", "TCombobox", "TSpinbox"):
        st.configure(w, fieldbackground=FIELD, foreground=FG, background=GRAY, bordercolor=BORDER,
                     lightcolor=FIELD, darkcolor=FIELD, arrowcolor=FG, insertcolor=FG,
                     selectbackground=ACCENT, selectforeground="#ffffff", padding=(4, 2))
        st.map(w, **field_map)
    arrow_bg = [("disabled", "#2f2f2f"), ("pressed", PRESS), ("active", HOVER)]
    st.map("TCombobox", background=arrow_bg, arrowcolor=[("disabled", "#777777")],
           selectbackground=[("readonly", FIELD)], selectforeground=[("readonly", FG)], **field_map)
    st.map("TSpinbox", background=arrow_bg, arrowcolor=[("disabled", "#777777")], **field_map)
    root.option_add("*TCombobox*Listbox.background", "#333333")
    root.option_add("*TCombobox*Listbox.foreground", FG)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
    root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")

    # caixas de seleção / opções
    for w in ("TCheckbutton", "TRadiobutton"):
        st.configure(w, background=BG, foreground=FG, indicatorbackground=FIELD, indicatorforeground="#ffffff",
                     indicatorcolor=FIELD, focuscolor=BG, upperbordercolor=BORDER, lowerbordercolor=BORDER)
        st.map(w, background=[("active", BG)], foreground=[("disabled", "#777777"), ("active", "#ffffff")],
               indicatorbackground=[("selected", ACCENT), ("pressed", PRESS), ("active", HOVER)],
               indicatorcolor=[("selected", ACCENT), ("pressed", PRESS), ("active", HOVER)])

    # tabelas
    st.configure("Treeview", background="#313131", fieldbackground="#313131", foreground=FG, rowheight=24,
                 bordercolor=BORDER, lightcolor="#313131", darkcolor="#313131")
    st.map("Treeview", background=[("selected", ACCENT)], foreground=[("selected", "#ffffff")])
    st.configure("Treeview.Heading", background="#3a3a3a", foreground=FG, bordercolor=BORDER,
                 lightcolor="#3a3a3a", darkcolor="#3a3a3a", relief="flat", font=("Segoe UI", 9, "bold"))
    head = [("pressed", PRESS), ("active", HOVER)]
    st.map("Treeview.Heading", background=head, lightcolor=head, darkcolor=head,
           foreground=[("active", "#ffffff")], relief=[("pressed", "flat")])

    # barras de rolagem
    for w in ("Vertical.TScrollbar", "Horizontal.TScrollbar"):
        st.configure(w, background="#444444", troughcolor=BG2, bordercolor=BG2, lightcolor="#444444",
                     darkcolor="#444444", arrowcolor=FG, gripcount=0)
        sb = [("pressed", "#666666"), ("active", "#555555")]
        st.map(w, background=sb, lightcolor=sb, darkcolor=sb)
    return st


def make_icon(kind: str, size: int = 16, color=(255, 255, 255)) -> tk.PhotoImage:
    """Ícones desenhados (não dependem de fontes com símbolos): play, pause, stop."""
    import cv2
    import numpy as np
    s = size * 4  # desenha grande e reduz (antisserrilhado)
    img = np.zeros((s, s, 4), np.uint8)
    b, g, r = color[2], color[1], color[0]
    col = (b, g, r, 255)
    if kind == "play":
        pts = np.array([[int(s * .22), int(s * .12)], [int(s * .22), int(s * .88)], [int(s * .88), s // 2]], np.int32)
        cv2.fillPoly(img, [pts], col, lineType=cv2.LINE_AA)
    elif kind == "pause":
        cv2.rectangle(img, (int(s * .18), int(s * .12)), (int(s * .40), int(s * .88)), col, -1)
        cv2.rectangle(img, (int(s * .60), int(s * .12)), (int(s * .82), int(s * .88)), col, -1)
    elif kind == "stop":
        cv2.rectangle(img, (int(s * .16), int(s * .16)), (int(s * .84), int(s * .84)), col, -1)
    else:
        raise ValueError(kind)
    small = cv2.resize(img, (size, size), interpolation=cv2.INTER_AREA)
    return tk.PhotoImage(data=png_base64(small))


class ScrollFrame(ttk.Frame):
    """Área com rolagem vertical (roda do mouse quando o cursor está sobre ela).
    Use .inner como pai dos widgets."""

    def __init__(self, parent):
        super().__init__(parent)
        self.canvas = tk.Canvas(self, bg=BG, highlightthickness=0, borderwidth=0)
        self.vsb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.inner = ttk.Frame(self.canvas)
        self._win = self.canvas.create_window(0, 0, window=self.inner, anchor="nw")
        self.vsb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner.bind("<Configure>", self._on_inner)
        self.canvas.bind("<Configure>", self._on_canvas)
        self.canvas.bind("<Enter>", lambda e: self.canvas.bind_all("<MouseWheel>", self._on_wheel))
        self.canvas.bind("<Leave>", lambda e: self.canvas.unbind_all("<MouseWheel>"))

    def _on_inner(self, _e=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas(self, e):
        self.canvas.itemconfigure(self._win, width=e.width)

    def _on_wheel(self, e):
        if self.inner.winfo_height() > self.canvas.winfo_height():
            self.canvas.yview_scroll(int(-e.delta / 120), "units")


# --------------------------------------------------------------- ligação
class Binder:
    """Liga variáveis tk a chaves de um dicionário da configuração.

    get_section é chamado a cada escrita, então o mesmo campo pode
    apontar para outra seção (ex.: perfil selecionado) após reload()."""

    def __init__(self):
        self.items: list[tuple] = []
        self.loading = False
        self.on_change = None

    def var(self, get_section, key, kind=float, default=None):
        sec = get_section()
        val = sec.get(key, default) if sec is not None else default
        if kind is bool:
            v = tk.BooleanVar(value=bool(val))
        elif kind is str:
            v = tk.StringVar(value="" if val is None else str(val))
        else:
            v = tk.StringVar(value=_fmt(val, kind))

        def write(*_):
            if self.loading:
                return
            s = get_section()
            if s is None:
                return
            try:
                raw = v.get()
                if kind is int:
                    s[key] = int(round(float(str(raw).replace(",", "."))))
                elif kind is float:
                    s[key] = float(str(raw).replace(",", "."))
                elif kind is str:
                    s[key] = str(raw).strip()
                else:
                    s[key] = raw
            except (ValueError, tk.TclError):
                return  # valor incompleto enquanto digita
            if self.on_change:
                self.on_change()

        v.trace_add("write", write)
        self.items.append((v, get_section, key, kind, default))
        return v

    def reload(self):
        self.loading = True
        try:
            for v, get_section, key, kind, default in self.items:
                s = get_section()
                val = s.get(key, default) if s is not None else default
                if kind is bool:
                    v.set(bool(val))
                elif kind is str:
                    v.set("" if val is None else str(val))
                else:
                    v.set(_fmt(val, kind))
        finally:
            self.loading = False


def _fmt(val, kind) -> str:
    if val is None:
        return ""
    if kind is int:
        return str(int(val))
    return f"{float(val):g}"


def row_label(parent, text, row, col=0, **kw):
    lbl = ttk.Label(parent, text=text, **kw)
    lbl.grid(row=row, column=col, sticky="w", padx=(8, 6), pady=3)
    return lbl


def spin(parent, var, frm, to, inc, row, col=1, width=10, fmt=None):
    kw = {"format": fmt} if fmt else {}
    sp = ttk.Spinbox(parent, from_=frm, to=to, increment=inc, textvariable=var, width=width, **kw)
    sp.grid(row=row, column=col, sticky="we", padx=4, pady=3)
    return sp


def combo(parent, var, values, row, col=1, width=14, readonly=True):
    cb = ttk.Combobox(parent, textvariable=var, values=list(values), width=width,
                      state="readonly" if readonly else "normal")
    cb.grid(row=row, column=col, sticky="we", padx=4, pady=3)
    return cb


class ImagePane(ttk.Frame):
    """Mostra uma imagem BGR (numpy) redimensionada para caber."""

    def __init__(self, parent, width=380, height=100):
        super().__init__(parent)
        self.w, self.h = width, height
        self.canvas = tk.Canvas(self, width=width, height=height, bg=BG2, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self._img = None

    def show(self, bgr):
        self.canvas.delete("all")
        if bgr is None or getattr(bgr, "size", 0) == 0:
            self._img = None
            return
        fitted, _ = fit_image(bgr, self.w, self.h)
        self._img = tk.PhotoImage(data=png_base64(fitted))
        self.canvas.create_image(self.w // 2, self.h // 2, image=self._img, anchor="center")


class ColorList(ttk.Frame):
    """Lista de amostras de cor com quadradinho colorido."""

    def __init__(self, parent, height=4):
        super().__init__(parent)
        self.lb = tk.Listbox(self, height=height, bg="#333", fg=FG, selectbackground=ACCENT,
                             highlightthickness=0, borderwidth=1, activestyle="none", font=("Consolas", 9))
        self.lb.pack(fill="both", expand=True)
        self.colors: list[str] = []

    def set(self, colors):
        self.colors = list(colors or [])
        self.lb.delete(0, "end")
        for i, c in enumerate(self.colors):
            b, g, r = hex_to_bgr(c)
            self.lb.insert("end", f"  ■  {c}  ({r},{g},{b})")
            self.lb.itemconfig(i, foreground=c, selectforeground=c)

    def selected_index(self):
        sel = self.lb.curselection()
        return int(sel[0]) if sel else None


class ColorRegionEditor(ttk.LabelFrame):
    """Região + amostras de cor (conta-gotas) + tolerância + mínimo de pixels
    + testar com pré-visualização. Opera sobre o dicionário devolvido por
    get_section() (barra de HP, DS, alvo, perfil...)."""

    def __init__(self, parent, app, title, get_section, analyzer, min_label="Mín. de pixels com a cor:",
                 color_key="colors", tol_key="tolerance", show_min=True, preview_h=60):
        super().__init__(parent, text=title)
        self.app = app
        self.get_section = get_section
        self.analyzer = analyzer
        self.color_key = color_key
        self.binder = Binder()
        self.binder.on_change = app.mark_dirty
        self.columnconfigure(1, weight=1)

        row_label(self, "Região:", 0)
        self.region_lbl = ttk.Label(self, text="—")
        self.region_lbl.grid(row=0, column=1, sticky="w", padx=4)
        ttk.Button(self, text="Selecionar região…", command=self.pick_region).grid(row=0, column=2, sticky="we",
                                                                                   padx=6, pady=2)
        row_label(self, "Cores:", 1).grid(sticky="nw")
        self.colors = ColorList(self, height=3)
        self.colors.grid(row=1, column=1, sticky="nsew", padx=4, pady=2, rowspan=2)
        ttk.Button(self, text="Conta-gotas (+ amostra)", command=self.pick_color).grid(row=1, column=2, sticky="we",
                                                                                       padx=6, pady=2)
        ttk.Button(self, text="Remover amostra", command=self.remove_color).grid(row=2, column=2, sticky="nwe",
                                                                                 padx=6, pady=2)
        row_label(self, "Tolerância (0-255):", 3)
        spin(self, self.binder.var(get_section, tol_key, int, 30), 0, 255, 1, 3, fmt="%.0f")
        r = 4
        if show_min:
            row_label(self, min_label, r)
            spin(self, self.binder.var(get_section, "min_pixels_pct", float, 5.0), 0.0, 100.0, 0.1, r)
            r += 1
        self.test_btn = ttk.Button(self, text="Testar leitura agora", command=self.test)
        self.test_btn.grid(row=r, column=0, sticky="we", padx=8, pady=4)
        self.result = ttk.Label(self, text="—", wraplength=420)
        self.result.grid(row=r, column=1, columnspan=2, sticky="w", padx=4)
        r += 1
        row_label(self, "Captura:", r)
        self.cap_pane = ImagePane(self, 420, preview_h)
        self.cap_pane.grid(row=r, column=1, columnspan=2, sticky="we", padx=4, pady=2)
        row_label(self, "Pixels aceitos:", r + 1)
        self.mask_pane = ImagePane(self, 420, preview_h)
        self.mask_pane.grid(row=r + 1, column=1, columnspan=2, sticky="we", padx=4, pady=(2, 6))
        self.reload()

    def reload(self):
        self.binder.reload()
        sec = self.get_section()
        enabled = sec is not None
        if not enabled:
            self.region_lbl.configure(text="—")
            self.colors.set([])
            return
        self.colors.set(sec.get(self.color_key, []))
        self.update_region_label()

    def update_region_label(self):
        sec = self.get_section()
        if sec is None or not sec.get("roi"):
            self.region_lbl.configure(text="—")
            return
        shape = self.app.last_frame_shape
        if shape is not None:
            x1, y1, x2, y2 = roi_to_px(sec["roi"], shape)
            self.region_lbl.configure(text=f"x={x1}, y={y1}, {x2 - x1}×{y2 - y1} px")
        else:
            self.region_lbl.configure(text="[" + ", ".join(f"{v:.3f}" for v in sec["roi"]) + "] (relativa)")

    def pick_region(self):
        if self.get_section() is None:
            return

        def done(roi):
            self.get_section()["roi"] = roi
            self.update_region_label()
            self.app.mark_dirty()
            self.test()
        self.app.open_picker("region", done)

    def pick_color(self):
        if self.get_section() is None:
            return

        def done(hex_color):
            lst = self.get_section().setdefault(self.color_key, [])
            if hex_color not in lst:
                lst.append(hex_color)
            self.colors.set(lst)
            self.app.mark_dirty()
            self.test()
        self.app.open_picker("color", done)

    def remove_color(self):
        sec = self.get_section()
        i = self.colors.selected_index()
        if sec is None or i is None:
            return
        lst = sec.get(self.color_key, [])
        if 0 <= i < len(lst):
            lst.pop(i)
        self.colors.set(lst)
        self.app.mark_dirty()

    def test(self):
        sec = self.get_section()
        if sec is None:
            return
        frame = self.app.get_frame()
        if frame is None:
            return
        self.update_region_label()
        try:
            res = self.analyzer(frame, sec)
        except Exception as exc:
            self.result.configure(text=f"erro: {exc}", style="Bad.TLabel")
            return
        self.result.configure(text=res.text, style="Ok.TLabel" if res.ok else "Bad.TLabel")
        self.cap_pane.show(res.crop)
        self.mask_pane.show(res.mask_view)
