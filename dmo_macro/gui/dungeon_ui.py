"""Aba Dungeon: chefes em sequência, andar até o chefe e Re-Enter automático."""
from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

import cv2

from ..vision.roi import roi_to_px
from .widgets import ImagePane


class DungeonTab:
    def __init__(self, app, parent):
        self.app = app
        dg = app.sec("dungeon")
        rr = app.sec("dungeon", "reenter")
        ttk.Label(parent, text="Para dungeons de chefes em sequência (ex.: Holy Beast Dungeon [Solo]). O macro anda "
                               "para frente até o TAB pegar o chefe, luta até a barra dele sumir (nunca troca de alvo "
                               "no meio, mesmo no modo hitkill), conta os chefes e, no fim, clica em Re-Enter e "
                               "recomeça. Habilidades (ex.: F2 do Digimon, F5 do Tamer) ficam em Farm → Habilidades; "
                               "itens de HP/DS em HP / DS e itens → Itens.", style="Muted.TLabel", wraplength=800,
                  justify="left").pack(anchor="w", padx=12, pady=(8, 2))

        a = app.lf(parent, "Dungeon")
        self.enabled_var = app.binder.var(dg, "enabled", bool)
        ttk.Checkbutton(a, text="Ativar o modo dungeon", variable=self.enabled_var).grid(
            row=0, column=0, columnspan=3, sticky="w", padx=8, pady=3)
        app.num(a, 1, "Chefes por entrada:", dg, "bosses", 1, 50, 1, int)
        app.num(a, 2, "Parar depois de N dungeons (0 = sem limite):", dg, "max_runs", 0, 10000, 1, int)

        b = app.lf(parent, "Chegar até o chefe")
        app.num(b, 0, "Passo para frente (s segurando a tecla):", dg, "walk_step_s", 0.2, 10, 0.1)
        app.num(b, 1, "Máximo de passos sem achar o chefe (depois pausa):", dg, "max_walk_steps", 1, 200, 1, int)
        app.num(b, 2, "TABs a cada tentativa:", dg, "tabs_per_try", 1, 10, 1, int)
        app.num(b, 3, "Depois de vencer um chefe, esperar parado (s):", dg, "next_boss_wait_s", 0, 120, 0.5)
        app.num(b, 4, "TAB de espera a cada (s):", dg, "probe_s", 0.2, 10, 0.1)
        app.num(b, 5, "Chefe some com HP abaixo de (%) = vencido:", dg, "kill_max_hp_pct", 1, 100, 1)
        app.num(b, 6, "Luta com o mesmo chefe por mais de (s) → procura de novo:", dg, "boss_timeout_s",
                10, 3600, 5)
        app.num(b, 8, "Habilidades só após o chefe selecionado há (s):", dg, "skill_after_s", 0, 5, 0.1)
        app.num(b, 9, "Leituras duvidosas seguidas antes de largar o chefe:", dg, "doubt_frames", 1, 300, 1, int)
        app.num(b, 10, "Sem chefe e sem Re-Enter por (s) → pausa e avisa:", dg, "idle_pause_s", 20, 3600, 10)
        ttk.Label(b, text="O 1º chefe de cada entrada costuma estar longe: o macro anda reto (tecla 'frente' da aba "
                          "Teclas) e faz TAB após cada passo. Os chefes seguintes aparecem perto, então ele espera "
                          "parado antes de andar. O fim da dungeon é decidido pelo botão Re-Enter, não pela contagem. Deixe o personagem virado para o centro da arena ao iniciar.",
                  style="Muted.TLabel", wraplength=780, justify="left").grid(row=7, column=0, columnspan=3,
                                                                             sticky="w", padx=8, pady=4)

        c = app.lf(parent, "Re-Enter (recomeçar a dungeon)")
        app.choice(c, 0, "Onde clicar:", rr, "method",
                   [("modelo", "No botão achado pela imagem (recomendado)"),
                    ("posicao", "Numa posição fixa da tela")], width=44)
        app.choice(c, 13, "Como clicar:", rr, "click_mode",
                   [("auto", "Automático — cursor real com o jogo em foco; alterna se não funcionar"),
                    ("cursor", "Cursor real do mouse (o jogo precisa estar em primeiro plano)"),
                    ("mensagem", "Mensagem para a janela (não mexe no cursor)")], width=62)
        btns = ttk.Frame(c)
        btns.grid(row=1, column=0, columnspan=3, sticky="w", padx=8, pady=4)
        ttk.Button(btns, text="Capturar imagem do botão…", command=self.capture_template).pack(side="left")
        ttk.Button(btns, text="Procurar na tela agora", command=self.test_find).pack(side="left", padx=6)
        ttk.Button(btns, text="Marcar posição fixa…", command=self.mark_position).pack(side="left")
        ttk.Button(btns, text="Testar clique (em 3 s)", command=self.test_click).pack(side="left", padx=6)
        self.preview = ImagePane(c, width=260, height=60)
        self.preview.grid(row=2, column=0, columnspan=3, sticky="w", padx=8, pady=4)
        self.status = ttk.Label(c, text="", style="Muted.TLabel", wraplength=780, justify="left")
        self.status.grid(row=3, column=0, columnspan=3, sticky="w", padx=8)
        app.num(c, 4, "Semelhança mínima com a imagem:", rr, "threshold", 0.5, 0.99, 0.01)
        app.num(c, 7, "Procurar o botão a cada (s):", rr, "check_every_s", 0.2, 10, 0.1)
        app.num(c, 8, "Sem imagem do botão: clicar (s) após o último chefe:", rr, "wait_after_last_s", 1, 9.5, 0.5)
        app.num(c, 14, "Com imagem: esperar o 'Dungeon Result' por até (s):", rr, "wait_result_s", 5, 120, 1)
        app.num(c, 9, "Tentativas de clique:", rr, "click_retries", 1, 10, 1, int)
        app.num(c, 10, "Limite do carregamento (s):", dg, "loading_timeout_s", 10, 600, 5)
        app.num(c, 11, "Esperar depois de carregar (s):", dg, "settle_s", 0, 30, 0.5)
        self._pos_rows(c)
        ttk.Label(c, text="Com a imagem cadastrada, o macro clica assim que o botão aparece, mesmo que a contagem "
                          "de chefes esteja errada (ex.: iniciou no meio da dungeon). Atenção: o jogo tira você da "
                          "dungeon ~10 s depois do 'Dungeon Result'. O DMO costuma ignorar cliques por mensagem: "
                          "no modo automático o macro usa o cursor real (move, clica e devolve o mouse) e, se o "
                          "botão continuar na tela, tenta o outro jeito. Use 'Testar clique' com a tela de "
                          "resultado aberta.",
                  style="Muted.TLabel", wraplength=780, justify="left").grid(row=12, column=0, columnspan=3,
                                                                             sticky="w", padx=8, pady=4)
        self._prep_box(app, parent)
        self._mech_box(app, parent)
        self.run_lbl = ttk.Label(parent, text="", style="Ok.TLabel")
        self.run_lbl.pack(anchor="w", padx=12, pady=4)
        self.refresh()

    # ------------------------------------------------------------ preparação
    def _prep_box(self, app, parent):
        from .widgets import row_label
        pr = app.sec("dungeon", "prep")
        d = app.lf(parent, "Preparação a cada entrada (antes do 1º chefe)")
        app.check(d, 0, "Curar e usar os buffs ao entrar na dungeon", pr, "enabled")
        app.num(d, 1, "Curar se o HP estiver abaixo de (%):", pr, "heal_below_pct", 0, 100, 5)
        row_label(d, "Tecla de cura (vazio = item de HP da aba Itens):", 2)
        ttk.Entry(d, textvariable=app.binder.var(pr, "heal_key", str), width=12).grid(
            row=2, column=1, sticky="w", padx=4, pady=2)
        row_label(d, "Atalhos de buff, em ordem (separe por vírgula):", 3)
        kv = tk.StringVar(value=", ".join(str(k) for k in (app.cfg.dungeon.prep.get("keys") or [])))

        def write(*_):
            keys = [k.strip().upper() for k in kv.get().replace(";", ",").split(",") if k.strip()]
            self.app.cfg.dungeon.prep["keys"] = keys
            self.app.mark_dirty()
        kv.trace_add("write", write)
        ttk.Entry(d, textvariable=kv, width=30).grid(row=3, column=1, sticky="w", padx=4, pady=2)
        app.num(d, 4, "Espera entre um atalho e o próximo (s):", pr, "gap_s", 0, 5, 0.1)
        ttk.Label(d, text="Ex.: F5, F6 (habilidades do Tamer) ou ALT+7, ALT+8 (itens da 2ª barra). Buffs longos "
                          "(1h30) ficam melhor na aba Buffs, que renova só quando acaba.",
                  style="Muted.TLabel", wraplength=780, justify="left").grid(row=5, column=0, columnspan=3,
                                                                             sticky="w", padx=8, pady=4)

    # ------------------------------------------------------------ mecânicas
    def _mech_box(self, app, parent):
        m = app.sec("dungeon", "mechanics")
        gp = app.sec("dungeon", "mechanics", "green_phase")
        e = app.lf(parent, "Mecânicas do chefe (ex.: Stadium [Vikaralamon] Solo)")
        app.check(e, 0, "Desviar dos ataques (anel de fogo laranja, runas azuis, fumaça preta)", m, "enabled")
        app.num(e, 1, "Olhar os círculos a cada (s):", m, "check_every_s", 0.05, 2, 0.05)
        app.num(e, 2, "Depois de sair do círculo, andar mais (s):", m, "dodge_extra_s", 0, 2, 0.05)
        app.num(e, 3, "Desvio mais longo que (s) → volta a bater:", m, "max_dodge_s", 0.5, 10, 0.5)
        app.num(e, 4, "Ignorar círculos menores que (fração da largura):", m, "min_axis_frac", 0.01, 0.3, 0.005)
        app.num(e, 14, "Depois de uma habilidade, esperar a animação (s):", m, "after_skill_s", 0, 3, 0.1)
        app.choice(e, 15, "Como sair do ataque:", m, "move_with",
                   [("mouse", "Clique no chão (anda o mínimo)"), ("teclado", "Teclas W A S D")])
        app.num(e, 17, "Distância do clique (x):", m, "escape_scale", 0.3, 3, 0.1)
        # quais ataques desviar (cada um pode ser ligado/desligado para testar)
        from ..mechanics import DEFAULT_HAZARDS
        hb = ttk.Frame(e)
        hb.grid(row=18, column=0, columnspan=3, sticky="w", padx=8, pady=2)
        ttk.Label(hb, text="Desviar de:").pack(side="left")
        off = set(app.cfg.dungeon.mechanics.get("disabled_hazards") or [])
        self.hz_vars = {}
        for hz in DEFAULT_HAZARDS:
            if not hz.get("enabled", True):
                continue
            v = tk.BooleanVar(value=hz["name"] not in off)
            self.hz_vars[hz["name"]] = v

            def upd(*_):
                self.app.cfg.dungeon.mechanics["disabled_hazards"] = [n for n, bv in self.hz_vars.items()
                                                                       if not bv.get()]
                self.app.mark_dirty()
            v.trace_add("write", upd)
            ttk.Checkbutton(hb, text=hz["name"], variable=v).pack(side="left", padx=6)
        app.num(e, 16, "Depois de desviar, ficar sem bater por (s):", m, "hold_after_s", 0, 10, 0.5)
        app.check(e, 5, "Fase final: entrar nos círculos verdes", gp, "enabled")
        app.num(e, 6, "…quando o chefe estiver com HP até (%):", gp, "boss_hp_pct", 1, 50, 1)
        app.num(e, 7, "Quantidade de círculos verdes:", gp, "circles", 1, 10, 1, int)
        app.num(e, 8, "Esperar cada círculo sumir por até (s):", gp, "max_wait_s", 1, 30, 0.5)
        from .widgets import row_label
        row_label(e, "Habilidade dentro do círculo (vazio = nenhuma):", 9)
        ttk.Entry(e, textvariable=app.binder.var(gp, "strong_key", str), width=12).grid(
            row=9, column=1, sticky="w", padx=4, pady=2)
        btns = ttk.Frame(e)
        btns.grid(row=10, column=0, columnspan=3, sticky="w", padx=8, pady=4)
        ttk.Button(btns, text="Testar a detecção na tela agora", command=self.test_mech).pack(side="left")
        self.mech_preview = ImagePane(e, width=420, height=240)
        self.mech_preview.grid(row=11, column=0, columnspan=3, sticky="w", padx=8, pady=4)
        self.mech_status = ttk.Label(e, text="", style="Muted.TLabel", wraplength=780, justify="left")
        self.mech_status.grid(row=12, column=0, columnspan=3, sticky="w", padx=8)
        ttk.Label(e, text="A referência é a bolinha verde (hexágono) embaixo do Digimon: quando a área em volta dela fica "
                          "coberta por um ataque (o ataque tem que continuar na tela por 2 olhadas — o ataque normal do "
                          "chefe só pisca e é ignorado), o macro para de apertar o ataque, clica no chão logo depois "
                          "da borda (ou anda com W A S D) e fica alguns segundos sem bater. Cada desvio grava uma "
                          "imagem em logs\\desvios para conferir. "
                          "Na fase final ele para de bater, entra em cada círculo verde e espera ele sumir. Use "
                          "'Testar a detecção' com um círculo na tela: a bolinha aparece com uma cruz, os perigos em "
                          "vermelho e os círculos verdes em verde.",
                  style="Muted.TLabel", wraplength=780, justify="left").grid(row=13, column=0, columnspan=3,
                                                                             sticky="w", padx=8, pady=4)

    def test_mech(self):
        from ..mechanics import MechanicsDetector, draw_mech
        frame = self.app.get_frame()
        if frame is None:
            return
        v = MechanicsDetector(dict(self.app.cfg.dungeon.mechanics)).view(frame, want_green=True)
        img = draw_mech(frame, v)
        self.mech_preview.show(img)
        self.mech_status.configure(text=v.detail, style="Ok.TLabel" if v.marker else "Bad.TLabel")

    # 'pos' é uma lista [x, y]: duas caixas ligadas aos índices
    def _pos_rows(self, c):
        from .widgets import row_label, spin
        self.pos_vars = []
        for i, (row, lbl) in enumerate(((5, "Posição fixa X (fração da largura):"),
                                        (6, "Posição fixa Y (fração da altura):"))):
            var = tk.StringVar(value=f"{float(self.app.cfg.dungeon.reenter.pos[i]):.3f}")

            def write(*_, i=i, var=var):
                try:
                    v = float(var.get().replace(",", "."))
                except ValueError:
                    return
                if 0 <= v <= 1:
                    self.app.cfg.dungeon.reenter.pos[i] = round(v, 4)
                    self.app.mark_dirty()
            var.trace_add("write", write)
            row_label(c, lbl, row)
            spin(c, var, 0, 1, 0.005, row)
            self.pos_vars.append(var)

    def template_path(self) -> Path:
        return Path(str(self.app.cfg.dungeon.reenter.template))

    def refresh(self):
        p = self.template_path()
        img = cv2.imread(str(p)) if p.is_file() else None
        self.preview.show(img)
        if img is None:
            self.status.configure(text="Imagem do botão Re-Enter ainda não cadastrada.", style="Bad.TLabel")
        else:
            self.status.configure(text=f"Imagem do botão: {p} ({img.shape[1]}x{img.shape[0]} px)",
                                  style="Muted.TLabel")

    def capture_template(self):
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
            # a posição fixa passa a ser o centro do botão capturado (útil como plano B)
            cx, cy = (x1 + x2) / 2 / frame.shape[1], (y1 + y2) / 2 / frame.shape[0]
            self.app.cfg.dungeon.reenter.pos = [round(cx, 4), round(cy, 4)]
            for var, v in zip(self.pos_vars, (cx, cy)):
                var.set(f"{v:.3f}")
            self.app.mark_dirty()
            self.app.log(f"Imagem do botão Re-Enter salva em {p} ({x2 - x1}x{y2 - y1} px)")
            self.refresh()
        self.app.open_picker("region", done, frame=frame)

    def mark_position(self):
        frame = self.app.get_frame()
        if frame is None:
            return

        def done(roi):
            cx, cy = (roi[0] + roi[2]) / 2, (roi[1] + roi[3]) / 2
            self.app.cfg.dungeon.reenter.pos = [round(cx, 4), round(cy, 4)]
            for var, v in zip(self.pos_vars, (cx, cy)):
                var.set(f"{v:.3f}")
            self.app.mark_dirty()
            self.app.log(f"Posição fixa do Re-Enter: x={cx:.3f} y={cy:.3f} (centro da região marcada)")
        self.app.open_picker("region", done, frame=frame)

    def test_find(self):
        try:
            m, frame = self.app.link.find_reenter(self.app.cfg)
        except Exception as exc:
            self.status.configure(text=f"Falha ao capturar: {exc}", style="Bad.TLabel")
            return
        if m.found:
            x, y, w, h = m.box
            self.preview.show(frame[y:y + h, x:x + w])
            self.status.configure(text=f"Botão encontrado em ({m.center[0]}, {m.center[1]}) — {m.detail}",
                                  style="Ok.TLabel")
        else:
            self.status.configure(text=f"Botão não encontrado na tela atual — {m.detail}", style="Bad.TLabel")

    def test_click(self):
        if not messagebox.askokcancel("Testar clique", "Em 3 s o macro vai clicar no botão Re-Enter do jogo "
                                                       "(isso recomeça a dungeon). Continuar?"):
            return
        self.app.log("Teste de clique no Re-Enter em 3 s…")

        def run():
            def work():
                try:
                    msg = self.app.link.test_click(self.app.cfg)
                except Exception as exc:
                    msg = f"Teste de clique falhou: {exc}"
                self.app.log(msg)
            threading.Thread(target=work, daemon=True).start()
        self.app.root.after(3000, run)

    def update_run(self, bot):
        if bot is None or not bot.dungeon:
            return
        times = bot.dg_run_times
        avg = f" · média {sum(times) / len(times):.0f} s por dungeon" if times else ""
        self.run_lbl.configure(text=f"Nesta execução: {bot.dg_runs} dungeon(s) concluída(s) · chefe "
                                    f"{min(bot.dg_kills + 1, int(bot.cfg.dungeon.bosses))}/{int(bot.cfg.dungeon.bosses)}"
                                    f" · {bot.stats['dungeon_bosses']} chefes vencidos{avg}")

