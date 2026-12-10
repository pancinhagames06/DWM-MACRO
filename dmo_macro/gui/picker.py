"""Janela de seleção sobre uma captura do jogo: arrastar para região, clicar para cor."""
from __future__ import annotations

import tkinter as tk

from ..vision.color import bgr_to_hex, fit_image, png_base64
from ..vision.roi import px_to_roi


class RegionPicker(tk.Toplevel):
    """mode='region': arraste um retângulo (solte para confirmar).
    mode='color' : clique num pixel para adicionar a amostra.
    ESC ou botão direito cancela."""

    def __init__(self, master, frame, mode: str, on_done):
        super().__init__(master)
        self.frame = frame
        self.mode = mode
        self.on_done = on_done
        self.title("Selecione a região" if mode == "region" else "Conta-gotas: clique na cor")
        self.configure(bg="#111")
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        img, self.scale = fit_image(frame, sw - 40, sh - 140, upscale=False)
        self.ih, self.iw = img.shape[:2]
        self.geometry(f"{self.iw + 20}x{self.ih + 70}+10+10")
        tip = ("Arraste para marcar a região e solte para confirmar. ESC cancela." if mode == "region"
               else "Clique no pixel com a cor desejada. ESC cancela.")
        self.info = tk.Label(self, text=tip, bg="#111", fg="#ddd", font=("Segoe UI", 10))
        self.info.pack(fill="x", pady=(6, 2))
        self.canvas = tk.Canvas(self, width=self.iw, height=self.ih, bg="#000", highlightthickness=0,
                                cursor="crosshair")
        self.canvas.pack(padx=10, pady=4)
        self._img = tk.PhotoImage(data=png_base64(img))
        self.canvas.create_image(0, 0, image=self._img, anchor="nw")
        self.rect = None
        self.start = None
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.canvas.bind("<Motion>", self._hover)
        self.canvas.bind("<Button-3>", lambda e: self.destroy())
        self.bind("<Escape>", lambda e: self.destroy())
        self.transient(master)
        self.focus_set()
        try:
            self.grab_set()
        except tk.TclError:
            pass

    def _orig(self, x, y):
        ox = int(min(max(x, 0), self.iw - 1) / self.scale)
        oy = int(min(max(y, 0), self.ih - 1) / self.scale)
        return min(ox, self.frame.shape[1] - 1), min(oy, self.frame.shape[0] - 1)

    def _hover(self, e):
        ox, oy = self._orig(e.x, e.y)
        b, g, r = (int(v) for v in self.frame[oy, ox])
        self.info.configure(text=f"x={ox} y={oy}   cor {bgr_to_hex((b, g, r))} ({r},{g},{b})   "
                                 + ("— arraste e solte" if self.mode == "region" else "— clique para adicionar"))

    def _press(self, e):
        if self.mode == "color":
            ox, oy = self._orig(e.x, e.y)
            color = bgr_to_hex(self.frame[oy, ox])
            self.destroy()
            self.on_done(color)
            return
        self.start = (e.x, e.y)
        self.rect = self.canvas.create_rectangle(e.x, e.y, e.x, e.y, outline="#00ff66", width=2)

    def _drag(self, e):
        if self.rect is not None and self.start:
            self.canvas.coords(self.rect, self.start[0], self.start[1], e.x, e.y)

    def _release(self, e):
        if self.mode != "region" or not self.start:
            return
        x1, y1 = self._orig(*self.start)
        x2, y2 = self._orig(e.x, e.y)
        if abs(x2 - x1) < 2 or abs(y2 - y1) < 2:
            self.start = None
            if self.rect is not None:
                self.canvas.delete(self.rect)
            return
        roi = px_to_roi(x1, y1, x2 + 1, y2 + 1, self.frame.shape)
        self.destroy()
        self.on_done(roi)
