"""Interface da Etapa 2: aba CAPTCHA (calibração/teste) e janela de alerta."""
from __future__ import annotations

import importlib.util
import sys
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from ..captcha.detector import CaptchaDetector, crop_box, save_signal
from ..captcha.ocr import OcrEngine, preprocess_variants
from ..vision.roi import roi_to_px
from .widgets import BG, BG2, FG, ImagePane, row_label

INSTRUCTIONS = ("Responda no jogo: clique no campo \"Please respond to question below\", digite a resposta e "
                "clique em \"Confirm\". Confira a leitura sugerida com a imagem — o OCR pode errar, "
                "principalmente com % $ @.")


def ddddocr_installed() -> bool:
    return importlib.util.find_spec("ddddocr") is not None


def alert_sound(root) -> None:
    try:
        if sys.platform == "win32":
            import winsound
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        else:
            root.bell()
    except Exception:
        pass


class CaptchaTab:
    """Aba de calibração e teste. Usa app.get_frame(), app.open_picker(), app.binder, app.cfg."""

    def __init__(self, app, parent):
        self.app = app
        self.cfg = app.cfg
        self.frame = None          # captura usada na calibração (todas as marcações na mesma imagem)
        self._test_result = None
        cc = app.sec("captcha")

        st = app.lf(parent, "Situação")
        self.status_lbl = ttk.Label(st, text="", wraplength=780)
        self.status_lbl.grid(row=0, column=0, columnspan=3, sticky="w", padx=8, pady=2)
        self.ocr_lbl = ttk.Label(st, text="", style="Muted.TLabel", wraplength=780)
        self.ocr_lbl.grid(row=1, column=0, columnspan=3, sticky="w", padx=8, pady=2)
        app.check(st, 2, "Detectar CAPTCHA e pausar o farm automaticamente", cc, "enabled")

        cal = app.lf(parent, "Calibração — abra um CAPTCHA no jogo (ou use uma imagem salva dele)")
        b = ttk.Frame(cal)
        b.grid(row=0, column=0, columnspan=3, sticky="w", padx=6, pady=4)
        ttk.Button(b, text="1. Capturar a tela com o desafio", command=self.capture).pack(side="left", padx=2)
        ttk.Button(b, text="Usar imagem salva…", command=self.use_image).pack(side="left", padx=2)
        b2 = ttk.Frame(cal)
        b2.grid(row=1, column=0, columnspan=3, sticky="w", padx=6, pady=2)
        ttk.Button(b2, text="2. Marcar texto \"Please respond…\" (âncora)",
                   command=lambda: self.mark_signal("texto_pergunta", anchor=True)).pack(side="left", padx=2)
        ttk.Button(b2, text="3. Marcar botão \"Confirm\"",
                   command=lambda: self.mark_signal("botao_confirm")).pack(side="left", padx=2)
        ttk.Button(b2, text="Sinal extra (opcional)",
                   command=lambda: self.mark_signal(f"extra_{len(self.cfg.captcha.signals)}")).pack(side="left",
                                                                                                padx=2)
        b3 = ttk.Frame(cal)
        b3.grid(row=2, column=0, columnspan=3, sticky="w", padx=6, pady=2)
        ttk.Button(b3, text="4. Marcar área dos caracteres", command=self.mark_chars).pack(side="left", padx=2)
        ttk.Button(b3, text="Limpar calibração", command=self.clear).pack(side="left", padx=2)
        self.cal_lbl = ttk.Label(cal, text="", style="Muted.TLabel", wraplength=780)
        self.cal_lbl.grid(row=3, column=0, columnspan=3, sticky="w", padx=8)
        self.cal_preview = ImagePane(cal, 640, 220)
        self.cal_preview.grid(row=4, column=0, columnspan=3, padx=8, pady=4)

        det = app.lf(parent, "Detecção")
        row_label(det, "Região de busca:", 0)
        self.roi_lbl = ttk.Label(det, text="")
        self.roi_lbl.grid(row=0, column=1, sticky="w")
        ttk.Button(det, text="Selecionar…", command=self.pick_search_roi).grid(row=0, column=2, padx=6)
        app.num(det, 1, "Semelhança mínima (0–1):", cc, "match_threshold", 0.5, 0.99, 0.01)
        app.num(det, 2, "Sinais concordantes exigidos:", cc, "min_signals", 1, 10, 1, int)
        app.num(det, 3, "Verificar a cada (s):", cc, "check_interval_s", 0.1, 10, 0.1)
        app.num(det, 4, "Verificações para confirmar que apareceu:", cc, "confirm_detections", 1, 10, 1, int)
        app.num(det, 5, "Verificações sem o desafio para considerar fechado:", cc, "disappear_confirm", 1, 20, 1, int)
        app.num(det, 6, "Escala mínima do diálogo:", cc, "scale_min", 0.3, 1.0, 0.05)
        app.num(det, 7, "Escala máxima do diálogo:", cc, "scale_max", 1.0, 3.0, 0.05)

        oc = app.lf(parent, "Leitura assistida (ddddocr) e alerta")
        ocs = app.sec("captcha", "ocr")
        app.check(oc, 0, "Ler os caracteres com ddddocr e mostrar a sugestão", ocs, "enabled")
        row_label(oc, "Caracteres possíveis:", 1)
        self.charset_var = app.binder.var(ocs, "charset", str)
        ttk.Entry(oc, textvariable=self.charset_var).grid(row=1, column=1, sticky="we", padx=4, pady=3)
        pr = ttk.Frame(oc)
        pr.grid(row=1, column=2, sticky="w", padx=4)
        from ..config import CHARSET_MIXED, CHARSET_UPPER
        ttk.Button(pr, text="Só maiúsculas", command=lambda: self.charset_var.set(CHARSET_UPPER)).pack(side="left")
        ttk.Button(pr, text="Maiúsc. e minúsc.", command=lambda: self.charset_var.set(CHARSET_MIXED)).pack(
            side="left", padx=2)
        app.num(oc, 2, "Ampliação para o OCR:", ocs, "upscale", 1, 8, 0.5)
        app.check(oc, 5, "Usar o segundo modelo do ddddocr (beta) — compare as leituras", ocs, "beta")
        app.check(oc, 3, "Salvar o recorte do desafio em logs/captcha (só o desafio, não a tela)", cc, "save_images")
        app.check(oc, 4, "Tocar som de alerta", cc, "alert_sound")
        app.check(oc, 6, "Alerta na barra de tarefas (botão piscando e ícone amarelo)", cc, "taskbar_alert")

        tst = app.lf(parent, "Teste")
        ttk.Button(tst, text="Testar detecção e leitura agora", command=self.test).grid(row=0, column=0, padx=8,
                                                                                      pady=4, sticky="w")
        self.test_lbl = ttk.Label(tst, text="—", wraplength=600)
        self.test_lbl.grid(row=0, column=1, columnspan=2, sticky="w")
        row_label(tst, "Caracteres:", 1)
        self.chars_pane = ImagePane(tst, 420, 90)
        self.chars_pane.grid(row=1, column=1, sticky="w", padx=4, pady=2)
        row_label(tst, "Pré-processado:", 2)
        self.pre_pane = ImagePane(tst, 420, 90)
        self.pre_pane.grid(row=2, column=1, sticky="w", padx=4, pady=2)
        self.ocr_test_lbl = ttk.Label(tst, text="", font=("Consolas", 14, "bold"))
        self.ocr_test_lbl.grid(row=3, column=0, columnspan=3, sticky="w", padx=8, pady=4)
        ttk.Label(parent, text="O macro NÃO responde o CAPTCHA: ele para o farm, solta as teclas, avisa você e "
                               "mostra a leitura sugerida. Você responde no jogo e autoriza a retomada.",
                  style="Muted.TLabel", wraplength=800).pack(anchor="w", padx=12, pady=6)
        self.refresh()
        prev = app.binder.on_change

        def on_change():
            prev()
            self.refresh()
        app.binder.on_change = on_change

    # ------------------------------------------------------------ estado
    def refresh(self):
        d = CaptchaDetector(self.cfg.captcha)
        ok = d.calibrated and self.cfg.captcha.get("enabled", True)
        text = d.status()
        if ok and int(self.cfg.captcha.get("min_signals", 2)) < 2:
            ok = False
            text += (" — ATENÇÃO: com 1 sinal basta o texto da pergunta para pausar o farm; recomendado 2 "
                     "(evita pausas falsas)")
        self.status_lbl.configure(text=text, style="Ok.TLabel" if ok else "Bad.TLabel")
        self.ocr_lbl.configure(text=("ddddocr instalado." if ddddocr_installed() else
                                     "ddddocr NÃO instalado — a detecção e a pausa funcionam, mas sem leitura "
                                     "sugerida. Instale com: pip install -r requirements-ocr.txt (o ddddocr declara suporte até "
                                     "o Python 3.12; se falhar no seu Python, use um ambiente 3.12)"))
        names = [s["name"] for s in self.cfg.captcha.get("signals", []) or []]
        self.cal_lbl.configure(text=f"Sinais marcados: {', '.join(names) or 'nenhum'} · área dos caracteres: "
                                    f"{'marcada' if self.cfg.captcha.get('char_area') else 'não marcada'}"
                                    + (" · imagem de calibração carregada" if self.frame is not None else ""))
        shape = self.app.last_frame_shape
        roi = self.cfg.captcha.search_roi
        if shape is not None:
            x1, y1, x2, y2 = roi_to_px(roi, shape)
            self.roi_lbl.configure(text=f"x={x1}, y={y1}, {x2 - x1}×{y2 - y1} px")
        else:
            self.roi_lbl.configure(text="[" + ", ".join(f"{v:.2f}" for v in roi) + "] (relativa)")

    def _need_frame(self) -> bool:
        if self.frame is None:
            messagebox.showerror("CAPTCHA", "Primeiro capture a tela com o desafio aberto (passo 1) ou use uma "
                                            "imagem salva.")
            return False
        return True

    def _show_cal(self):
        if self.frame is None:
            return
        img = self.frame.copy()
        import cv2
        for s in self.cfg.captcha.get("signals", []) or []:
            x, y, w, h = s["box"]
            cv2.rectangle(img, (x, y), (x + w, y + h), (0, 255, 0), 2)
        ca = self.cfg.captcha.get("char_area")
        if ca:
            x, y, w, h = ca
            cv2.rectangle(img, (x, y), (x + w, y + h), (0, 200, 255), 2)
        self.cal_preview.show(img)

    # ------------------------------------------------------------ ações
    def capture(self):
        f = self.app.get_frame()
        if f is not None:
            self.frame = f
            self._show_cal()
            self.refresh()

    def use_image(self):
        f = self.app.choose_image()
        if f is not None:
            self.frame = f
            self._show_cal()
            self.refresh()

    def _box(self, roi):
        x1, y1, x2, y2 = roi_to_px(roi, self.frame.shape)
        return [x1, y1, x2 - x1, y2 - y1]

    def mark_signal(self, name: str, anchor: bool = False):
        if not self._need_frame():
            return

        def done(roi):
            box = self._box(roi)
            if box[2] < 8 or box[3] < 6:
                messagebox.showerror("CAPTCHA", "Região pequena demais para servir de modelo.")
                return
            path = save_signal(self.frame, box, name, self.cfg.captcha.get("templates_dir", "templates/captcha"))
            sigs = [s for s in (self.cfg.captcha.get("signals") or []) if s["name"] != name]
            entry = {"name": name, "file": path, "box": box}
            if anchor:
                sigs.insert(0, entry)
            else:
                sigs.append(entry)
            self.cfg.captcha["signals"] = sigs
            self.app.mark_dirty()
            self._show_cal()
            self.refresh()
        self.app.open_picker("region", done, frame=self.frame)

    def mark_chars(self):
        if not self._need_frame():
            return

        def done(roi):
            self.cfg.captcha["char_area"] = self._box(roi)
            self.app.mark_dirty()
            self._show_cal()
            self.refresh()
        self.app.open_picker("region", done, frame=self.frame)

    def clear(self):
        self.cfg.captcha["signals"] = []
        self.cfg.captcha["char_area"] = None
        self.app.mark_dirty()
        self._show_cal()
        self.refresh()

    def pick_search_roi(self):
        def done(roi):
            self.cfg.captcha["search_roi"] = roi
            self.app.mark_dirty()
            self.refresh()
        self.app.open_picker("region", done, frame=self.frame)

    def test(self):
        frame = self.frame if self.frame is not None else self.app.get_frame()
        if frame is None:
            return
        m = CaptchaDetector(self.cfg.captcha).detect(frame)
        self.test_lbl.configure(text=("CAPTCHA DETECTADO · " if m.found else "não detectado · ") + m.detail,
                                style="Ok.TLabel" if m.found else "Bad.TLabel")
        self.ocr_test_lbl.configure(text="")
        if not m.found:
            self.chars_pane.show(None)
            self.pre_pane.show(None)
            return
        chars = crop_box(frame, m.char_box)
        self.chars_pane.show(chars)
        pre = dict(preprocess_variants(chars, self.cfg.captcha.ocr.get("upscale", 3.0))).get("sem_linhas")
        self.pre_pane.show(pre)
        if not self.cfg.captcha.ocr.get("enabled", True):
            return
        self.ocr_test_lbl.configure(text="lendo…")
        eng = self.app.ocr_engine()

        def work():
            self._test_result = eng.read(chars)
        threading.Thread(target=work, daemon=True).start()
        self.app.root.after(150, self._test_check)

    def _test_check(self):
        if self._test_result is None:
            self.app.root.after(150, self._test_check)
            return
        r, self._test_result = self._test_result, None
        if not r.available:
            self.ocr_test_lbl.configure(text=f"OCR indisponível: {r.detail}")
        else:
            self.app.log("OCR por variante: " + " · ".join(f"{n}={t or '∅'}" for n, t in r.candidates))
            alts = "   outras: " + ", ".join(t for t, _ in r.alternatives) if r.alternatives else ""
            self.ocr_test_lbl.configure(text=f"Leitura sugerida: {r.text or '—'}   ({r.detail}){alts}")


class CaptchaAlert(tk.Toplevel):
    """Janela que aparece quando o CAPTCHA é detectado."""

    def __init__(self, app, info):
        super().__init__(app.root)
        self.app = app
        self.info = info
        self.title("CAPTCHA detectado — farm parado")
        self.configure(bg=BG)
        try:
            self.attributes("-topmost", True)
        except tk.TclError:
            pass
        self.protocol("WM_DELETE_WINDOW", self.withdraw)
        tk.Label(self, text=f"CAPTCHA detectado às {info.detected_wall} — o farm está PARADO",
                 bg="#c62828", fg="white", font=("Segoe UI", 14, "bold"), pady=8).pack(fill="x")
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, padx=12, pady=8)
        ttk.Label(body, text="Desafio:").grid(row=0, column=0, sticky="nw", pady=2)
        self.dialog_pane = ImagePane(body, 460, 260)
        self.dialog_pane.grid(row=0, column=1, sticky="w", pady=2)
        self.dialog_pane.show(info.dialog)
        ttk.Label(body, text="Caracteres:").grid(row=1, column=0, sticky="nw", pady=2)
        self.chars_pane = ImagePane(body, 460, 100)
        self.chars_pane.grid(row=1, column=1, sticky="w", pady=2)
        self.chars_pane.show(info.chars)
        ttk.Label(body, text="Leitura sugerida:").grid(row=2, column=0, sticky="w", pady=6)
        self.ocr_lbl = tk.Label(body, text="lendo…", bg=BG2, fg="#ffd54f", font=("Consolas", 22, "bold"),
                                padx=12, pady=4)
        self.ocr_lbl.grid(row=2, column=1, sticky="w", pady=6)
        self.ocr_detail = ttk.Label(body, text="", style="Muted.TLabel", wraplength=460)
        self.ocr_detail.grid(row=3, column=1, sticky="w")
        ttk.Label(body, text=INSTRUCTIONS, wraplength=560, justify="left").grid(row=4, column=0, columnspan=2,
                                                                                sticky="w", pady=8)
        self.status = ttk.Label(body, text=info.message, wraplength=560, style="Bad.TLabel")
        self.status.grid(row=5, column=0, columnspan=2, sticky="w", pady=4)
        btns = ttk.Frame(self)
        btns.pack(fill="x", padx=12, pady=(0, 12))
        self.resume_btn = ttk.Button(btns, text="Autorizar retomada do farm", style="Start.TButton",
                                     command=self.authorize)
        self.resume_btn.pack(side="left", padx=4)
        ttk.Button(btns, text="Parar o macro", style="Stop.TButton", command=self.stop).pack(side="left", padx=4)
        self.update_view()

    def update_view(self):
        info = self.info
        if info.ocr_running:
            self.ocr_lbl.configure(text="lendo…")
        elif info.ocr is None:
            self.ocr_lbl.configure(text="—")
            self.ocr_detail.configure(text="leitura desligada ou área dos caracteres indisponível")
        elif not info.ocr.available:
            self.ocr_lbl.configure(text="(sem OCR)")
            self.ocr_detail.configure(text=info.ocr.detail)
        else:
            self.ocr_lbl.configure(text=info.ocr.text or "(vazio)")
            alts = info.ocr.alternatives
            self.ocr_detail.configure(text=info.ocr.detail + (" · outras leituras: " + ", ".join(t for t, _ in alts)
                                                              if alts else ""))
        self.status.configure(text=info.message, style="Ok.TLabel" if info.ready else "Bad.TLabel")
        self.resume_btn.state(["!disabled"] if info.ready else ["disabled"])

    def authorize(self):
        if not self.info.ready:
            return
        self.app.runner.authorize_captcha()

    def stop(self):
        self.app.runner.stop()
