"""Aba Buffs: renovar itens de buff (ex.: Alt+8, Alt+9, Alt+0) antes de acabarem."""
from __future__ import annotations

from pathlib import Path
from tkinter import ttk

import cv2

from .. import win32
from ..vision.button import ButtonFinder
from ..vision.roi import roi_to_px
from .widgets import Binder, ImagePane, combo, row_label, spin


class BuffsTab:
    def __init__(self, app, parent):
        self.app = app
        sec = app.sec("buffs")
        ttk.Label(parent, text="O macro aperta o atalho de cada buff no intervalo escolhido. Se o buff ainda estiver "
                               "ativo, o jogo pergunta 'Same Buff is already effected… Yes / No' e o macro confirma "
                               "com Enter. O Enter só é apertado depois de o aviso aparecer na tela — sem aviso, o "
                               "Enter abriria o chat. Ex.: buff de 2 h → renovar a cada 90 min.",
                  style="Muted.TLabel", wraplength=800, justify="left").pack(anchor="w", padx=12, pady=(8, 2))
        top = app.lf(parent, "Buffs")
        app.check(top, 0, "Renovar buffs automaticamente (durante o farm e a dungeon)", sec, "enabled")

        lst = app.lf(parent, "Lista de buffs")
        cols = ("ativo", "nome", "atalho", "intervalo", "tipo")
        self.tv = ttk.Treeview(lst, columns=cols, show="headings", height=5, selectmode="browse")
        for c, w, lab in zip(cols, (60, 220, 100, 120, 170), ("Ativo", "Nome", "Atalho", "Renovar a cada", "Tipo")):
            self.tv.heading(c, text=lab)
            self.tv.column(c, width=w, anchor="w")
        self.tv.grid(row=0, column=0, columnspan=4, sticky="we", padx=8, pady=4)
        self.tv.bind("<<TreeviewSelect>>", lambda e: self.binder.reload())
        ttk.Button(lst, text="Novo buff", command=self.add).grid(row=1, column=0, padx=8, pady=2, sticky="w")
        ttk.Button(lst, text="Excluir buff", command=self.delete).grid(row=1, column=1, padx=2, pady=2, sticky="w")
        ttk.Button(lst, text="Testar o buff selecionado (em 3 s)", command=self.test_buff).grid(
            row=1, column=2, padx=6, pady=2, sticky="w")

        form = app.lf(parent, "Buff selecionado")
        self.binder = Binder()
        self.binder.on_change = self.changed
        ttk.Checkbutton(form, text="Ativo", variable=self.binder.var(self.selected, "enabled", bool, False)).grid(
            row=0, column=0, sticky="w", padx=8)
        row_label(form, "Nome:", 1)
        ttk.Entry(form, textvariable=self.binder.var(self.selected, "name", str, "")).grid(
            row=1, column=1, sticky="we", padx=4, pady=3)
        row_label(form, "Atalho do buff:", 2)
        combo(form, self.binder.var(self.selected, "key", str, "ALT+8"), win32.GAME_SHORTCUTS, 2, readonly=False)
        row_label(form, "Renovar a cada (min):", 3)
        spin(form, self.binder.var(self.selected, "interval_min", float, 90.0), 1, 1440, 5, 3)
        row_label(form, "Tipo:", 4)
        combo(form, self.binder.var(self.selected, "tipo", str, "aviso"), ["aviso", "simples"], 4)
        ttk.Label(form, text="aviso = item de buff que, ainda ativo, mostra 'Same Buff is already effected' (o macro "
                             "confirma com Enter e confere). simples = só aperta a tecla (habilidade do Tamer ou "
                             "buff sem esse aviso) — não trava o farm.", style="Muted.TLabel", wraplength=520,
                  justify="left").grid(row=5, column=0, columnspan=2, sticky="w", padx=8, pady=4)

        av = app.lf(parent, "Aviso 'Same Buff is already effected'")
        b = ttk.Frame(av)
        b.grid(row=0, column=0, columnspan=3, sticky="w", padx=8, pady=4)
        ttk.Button(b, text="Capturar imagem do aviso…", command=self.capture).pack(side="left")
        ttk.Button(b, text="Procurar o aviso na tela agora", command=self.test_find).pack(side="left", padx=6)
        self.preview = ImagePane(av, width=300, height=50)
        self.preview.grid(row=1, column=0, columnspan=3, sticky="w", padx=8, pady=4)
        self.status = ttk.Label(av, text="", style="Muted.TLabel", wraplength=780, justify="left")
        self.status.grid(row=2, column=0, columnspan=3, sticky="w", padx=8)
        app.num(av, 3, "Semelhança mínima com a imagem:", sec, "threshold", 0.5, 0.99, 0.01)
        app.num(av, 4, "Esperar o aviso por até (s):", sec, "dialog_wait_s", 0.3, 5, 0.1)
        ttk.Label(av, text="Já vem uma imagem do aviso recortada da sua gravação. Se o macro não reconhecer o aviso, "
                           "use um buff ativo no jogo, deixe o aviso aberto, clique em 'Capturar imagem do aviso' e "
                           "arraste em volta das duas primeiras linhas de texto verde.",
                  style="Muted.TLabel", wraplength=780, justify="left").grid(row=5, column=0, columnspan=3,
                                                                             sticky="w", padx=8, pady=4)
        self.run_lbl = ttk.Label(parent, text="", style="Ok.TLabel", wraplength=800, justify="left")
        self.run_lbl.pack(anchor="w", padx=12, pady=4)
        self.refresh()
        self.refresh_preview()

    # ------------------------------------------------------------ lista
    def items(self):
        return self.app.cfg["buffs"]["list"]

    def selected(self):
        sel = self.tv.selection() if hasattr(self, "tv") else ()
        if not sel:
            return None
        i = int(sel[0])
        lst = self.items()
        return lst[i] if 0 <= i < len(lst) else None

    @staticmethod
    def row(b):
        return ("✔" if b.get("enabled") else "—", b.get("name", ""), b.get("key", ""),
                f"{float(b.get('interval_min', 0)):g} min",
                "com aviso (confere)" if b.get("tipo", "aviso") == "aviso" else "simples (só aperta)")

    def refresh(self, select=None):
        keep = select if select is not None else (int(self.tv.selection()[0]) if self.tv.selection() else None)
        self.tv.delete(*self.tv.get_children())
        for i, b in enumerate(self.items()):
            self.tv.insert("", "end", iid=str(i), values=self.row(b))
        if keep is not None and 0 <= keep < len(self.items()):
            self.tv.selection_set(str(keep))
        self.binder.reload()

    def changed(self):
        self.app.mark_dirty()
        sel = self.tv.selection()
        b = self.selected()
        if sel and b is not None:
            self.tv.item(sel[0], values=self.row(b))

    def add(self):
        lst = self.items()
        lst.append({"name": f"Buff {len(lst) + 1}", "enabled": False, "key": "ALT+8", "interval_min": 90.0,
                    "tipo": "aviso"})
        self.app.log("Buff novo: use o tipo 'simples' para habilidades do Tamer (sem o aviso 'Same Buff').")
        self.refresh(select=len(lst) - 1)
        self.app.mark_dirty()

    def delete(self):
        sel = self.tv.selection()
        if not sel:
            return
        self.items().pop(int(sel[0]))
        self.refresh(select=None)
        self.app.mark_dirty()

    # ------------------------------------------------------------ imagem do aviso
    def template_path(self) -> Path:
        return Path(str(self.app.cfg.buffs.confirm_template))

    def refresh_preview(self):
        p = self.template_path()
        img = cv2.imread(str(p)) if p.is_file() else None
        self.preview.show(img)
        if img is None:
            self.status.configure(text="Imagem do aviso não cadastrada — os buffs ficam desligados sem ela.",
                                  style="Bad.TLabel")
        else:
            self.status.configure(text=f"Imagem do aviso: {p} ({img.shape[1]}x{img.shape[0]} px)",
                                  style="Muted.TLabel")

    def capture(self):
        frame = self.app.get_frame()
        if frame is None:
            return

        def done(roi):
            x1, y1, x2, y2 = roi_to_px(roi, frame.shape)
            crop = frame[y1:y2, x1:x2]
            if crop.size == 0:
                return
            p = self.template_path()
            p.parent.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(p), crop)
            self.app.log(f"Imagem do aviso de buff salva em {p} ({x2 - x1}x{y2 - y1} px)")
            self.refresh_preview()
        self.app.open_picker("region", done, frame=frame)

    def test_find(self):
        try:
            frame = self.app.link.capture(self.app.cfg)
        except Exception as exc:
            self.status.configure(text=f"Falha ao capturar: {exc}", style="Bad.TLabel")
            return
        b = self.app.cfg.buffs
        m = ButtonFinder.from_file(b.confirm_template, b.threshold, 0.75, 1.35).find(frame)
        if m.found:
            x, y, w, h = m.box
            self.preview.show(frame[y:y + h, x:x + w])
            self.status.configure(text=f"Aviso encontrado — {m.detail}", style="Ok.TLabel")
        else:
            self.status.configure(text=f"Aviso não está na tela — {m.detail}", style="Bad.TLabel")

    def test_buff(self):
        import threading
        b = self.selected()
        if b is None:
            self.app.log("Selecione um buff na lista para testar.")
            return
        self.app.log(f"Teste do buff '{b.get('name')}' em 3 s — deixe o jogo como vai ficar durante o farm "
                     f"(em primeiro plano ou não).")

        def run():
            def work():
                try:
                    msg = self.app.link.test_buff(self.app.cfg, dict(b))
                except Exception as exc:
                    msg = f"Teste de buff falhou: {exc}"
                self.app.log(msg)
            threading.Thread(target=work, daemon=True).start()
        self.app.root.after(3000, run)

    def update_run(self, bot):
        if bot is None or not bot.buffs.cfg.get("enabled"):
            return
        s = bot.buffs.summary()
        self.run_lbl.configure(text=f"Próximas renovações: {s}  ·  usados {bot.buffs.used}, renovados com aviso "
                                    f"{bot.buffs.confirmed}" if s else "")
