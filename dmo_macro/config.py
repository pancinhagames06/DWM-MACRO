"""Configuração: padrões, carregamento, migração, validação e salvamento.

A interface edita a configuração e grava em config/config.yaml; o motor
do macro só lê. Valores ausentes no arquivo recebem os padrões abaixo
(medidos nas capturas reais do jogo em 1920x1057).
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml

CONFIG_VERSION = 2


class ConfigError(ValueError):
    pass


class Section(dict):
    """Dicionário com acesso por atributo, recursivo."""

    def __getattr__(self, item: str) -> Any:
        try:
            return self[item]
        except KeyError as exc:
            raise AttributeError(f"configuração sem a chave '{item}'") from exc

    def __setattr__(self, key: str, value: Any) -> None:
        self[key] = value

    def __deepcopy__(self, memo):
        return Section({k: copy.deepcopy(v, memo) for k, v in self.items()})


def _wrap(obj: Any) -> Any:
    if isinstance(obj, dict):
        return Section({k: _wrap(v) for k, v in obj.items()})
    if isinstance(obj, list):
        return [_wrap(v) for v in obj]
    return obj


def to_plain(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: to_plain(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_plain(v) for v in obj]
    return obj


CHARSET_UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789%$@#&*!?+-="
CHARSET_MIXED = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789%$@#&*!?+-="
_OLD_DEFAULT_CHARSET = CHARSET_MIXED  # padrão anterior: migrado para CHARSET_UPPER se não foi alterado

HP_COLORS = ["#ec4e3b", "#da3c2e", "#c53629", "#b13023", "#812218", "#8a261a", "#8c261b", "#91271c"]
DS_COLORS = ["#02fcfd", "#01dcfd", "#01b4ff", "#0192fe", "#005ee8", "#0069e7", "#0077e7", "#0185e9"]
NAMEBAR_COLORS = ["#9f5700", "#d77300", "#f8870a", "#ff9217", "#9a4300"]

DEFAULTS: dict = {
    "config_version": CONFIG_VERSION,
    "window": {
        "title_contains": "Client Version",
        "capture_method": "printwindow",
        "min_width": 640,
        "min_height": 480,
        "black_frame_threshold": 6.0,
    },
    "input": {
        "backend": "postmessage",
        "focus_policy": "never",
        "pause_when_unfocused": False,
        "postmessage_send_char": True,
        "key_press_duration_s": 0.05,
    },
    "keys": {"target": "TAB", "attack": "1", "forward": "W", "backward": "S", "left": "A", "right": "D"},
    "hotkeys": {"pause_resume": "F11", "stop": "F12", "emergency_stop": "PAUSE"},
    "timing": {
        "start_countdown_s": 3.0,
        "loop_interval_s": 0.10,
        "after_tab_s": 0.35,
        "tab_interval_s": 0.50,
        "attack_interval_s": 1.20,
        "combat_poll_s": 0.25,
        "hp_check_interval_s": 0.50,
        "combat_timeout_s": 45.0,
        "search_frames_before_patrol": 4,
    },
    "targeting": {
        "max_tab_attempts": 4,
        "max_tab_attempts_after_step": 2,
        "target_lost_confirm_frames": 3,
        "require_visual_candidate": False,
        "max_unanswered_tabs": 24,     # TABs seguidos sem nenhum painel, com monstros visíveis → pausa
    },
    # Combate. hitkill: monstros que morrem num golpe — troca de alvo assim que a barra
    # começa a descer continuamente (sem esperar a animação terminar).
    "combat": {
        "mode": "normal",
        "hitkill": {
            "poll_s": 0.05,              # frequência de leitura da barra do alvo
            "hit_drop_pct": 4.0,         # queda total mínima (pontos %) para considerar golpe fatal
            "confirm_readings": 2,       # leituras seguidas em queda (barra animando) para confirmar
            "fresh_min_hp_pct": 95.0,    # alvo novo com HP abaixo disso é verificado (pode estar morrendo)
            "dying_check_s": 0.12,       # intervalo da verificação de "alvo morrendo"
            "reattack_s": 0.6,           # repetir o ataque se o golpe ainda não acertou
            "max_attacks_without_hit": 5,  # depois disso, troca de alvo (fora de alcance/bloqueado)
            "extra_tab_attempts": 3,     # TABs extras para pular alvos que estão morrendo
        },
        # Habilidades do Digimon (atalhos da barra), usadas em rotação respeitando a recarga
        "skills": {
            "enabled": False,
            "verify_after_s": 1.2,        # habilidade com DS mínimo > 0: se o DS não cair, ela não saiu
            "min_ds_drop_pct": 1.0,
            "only_skills": False,         # True: nunca usa o ataque básico; espera a próxima habilidade
            "gap_s": 0.6,                 # intervalo mínimo entre duas habilidades (tempo do golpe)
            "cooldown_margin_s": 0.3,     # folga somada à recarga informada
            "near_radius_frac": 0.20,     # "perto do personagem": raio em fração da diagonal da tela
            "list": [
                {"name": f"Habilidade F{i}", "enabled": False, "key": f"F{i}", "cooldown_s": 5.0,
                 "area": False, "min_monsters": 1, "min_ds_pct": 0.0}
                for i in range(1, 5)
            ],
        },
    },
    # Barra de HP do alvo selecionado (painel no topo)
    "target_panel": {
        "roi": [0.43021, 0.04825, 0.51094, 0.06623],
        "colors": list(HP_COLORS),
        "tolerance": 30,
        "min_pixels_pct": 5.0,
        "invalid_colors": [],
        "invalid_tolerance": 25,
        "min_confidence": 0.5,
        # o painel de alvo do DMO tem uma placa azul-marinho com o nome logo acima da barra; sem ela,
        # a "barra" é só o cenário com cor parecida (cristal vermelho, fogo…)
        "name_plate": {"enabled": True, "above_from": 0.019, "above_to": 0.004, "min_pct": 40.0},
    },
    # Perfis opcionais: só ataca se a região do alvo corresponder a um perfil ativo
    "target_profiles": {"only_matching": False, "profiles": []},
    # Barras do Digimon (canto superior esquerdo)
    "bars": {
        "digimon_hp": {"roi": [0.05208, 0.11542, 0.11979, 0.12583], "colors": list(HP_COLORS),
                       "tolerance": 30, "min_pixels_pct": 5.0, "min_confidence": 0.5},
        "digimon_ds": {"roi": [0.05208, 0.12961, 0.11979, 0.13907], "colors": list(DS_COLORS),
                       "tolerance": 30, "min_pixels_pct": 5.0, "min_confidence": 0.5},
    },
    # Regras de HP do Digimon durante o combate
    "hp": {
        "ema_alpha": 0.4,
        "min_hp_pct": 25.0,
        "safety_margin_pct": 5.0,
        "drop_threshold_pct": 20.0,
        "drop_window_s": 3.0,
        "confirm_frames": 3,
        "on_drop": "switch_target",
        "on_low": "pause",
    },
    # Uso de itens (qualquer atalho: F1–F10, ALT+1…ALT+0, 1…0)
    "items": {
        "enabled": True,
        "confirm_readings": 2,
        "global_cooldown_s": 0.8,
        "verify_after_s": 2.5,
        "min_gain_pct": 2.0,
        "max_ineffective": 3,
        "spike_jump_pct": 35.0,          # leitura que sobe N pontos de uma vez sem item = pico falso (barra piscando)
        "spike_confirm": 3,
        "rules": [
            {"name": "Recuperar HP", "enabled": False, "bar": "hp", "below_pct": 60.0, "key": "8", "cooldown_s": 5.0},
            {"name": "Recuperar DS", "enabled": False, "bar": "ds", "below_pct": 30.0, "key": "9", "cooldown_s": 5.0},
        ],
    },
    "monster_detection": {
        "mode": "barra",              # barra: barrinha de HP sob o nome | mancha: cor do corpo
        "roi": [0.0, 0.10, 0.84, 0.80],
        "exclude_rois": [[0.0, 0.0, 0.22, 0.22]],
        "colors": list(NAMEBAR_COLORS),
        "tolerance": 12,
        "bar": {"open_len_px": 21, "min_w_px": 25, "max_w_px": 90, "min_h_px": 2, "max_h_px": 10},
        "blob": {"min_area_frac": 0.0008, "max_area_frac": 0.05, "min_aspect": 0.35, "max_aspect": 2.8,
                 "min_solidity": 0.55, "morph_kernel": 5},
        "min_confidence": 0.55,
        "templates_dir": "templates/monsters",
        "template_threshold": 0.72,
        "template_scales": [0.8, 0.9, 1.0, 1.1, 1.25],
    },
    # Etapa 2 — CAPTCHA: detecção por elementos marcados pelo usuário (aba CAPTCHA da interface)
    "captcha": {
        "enabled": True,
        "search_roi": [0.15, 0.10, 0.85, 0.90],   # região de busca (centro da tela)
        "check_interval_s": 0.5,
        "confirm_detections": 2,                  # verificações seguidas para confirmar que apareceu
        "disappear_confirm": 3,                   # verificações seguidas sem o desafio para considerar fechado
        "match_threshold": 0.78,
        "min_signals": 2,                         # sinais visuais concordantes exigidos (âncora + outros)
        "position_tolerance_px": 14,
        "scale_min": 0.8,                         # o diálogo pode aparecer menor/maior (resolução, escala da UI)
        "scale_max": 1.25,
        "scale_step": 0.05,
        "templates_dir": "templates/captcha",
        # Padrão medido no CAPTCHA real (captcha.png). O 1º sinal é a âncora. NÃO usamos o texto
        # "Please respond to question below": ele é o texto provisório do campo e some ao digitar.
        "signals": [
            {"name": "texto_pergunta", "file": "templates/captcha/texto_pergunta.png", "box": [52, 321, 299, 44]},
            {"name": "botao_confirm", "file": "templates/captcha/botao_confirm.png", "box": [137, 463, 128, 26]},
            {"name": "remaining_count", "file": "templates/captcha/remaining_count.png", "box": [238, 492, 120, 18]},
        ],
        "char_area": [73, 243, 256, 64],  # quadro branco dos caracteres, na mesma imagem de calibração
        "save_images": True,
        "alert_sound": True,
        "taskbar_alert": True,                    # botão piscando + ícone amarelo na barra de tarefas
        "ocr": {"enabled": True,
                "charset": CHARSET_UPPER,         # o CAPTCHA real usa só maiúsculas (ex.: CIRNFB)
                "upscale": 3.0,
                "beta": False},                    # segundo modelo embutido do ddddocr
    },
    "tracker": {"max_match_dist_frac": 0.08, "min_hits": 2, "max_missed": 3},
    "motion": {"roi": [0.10, 0.15, 0.80, 0.70], "downscale": 0.35, "min_response": 0.08},
    "navigation": {
        "enabled": True,                 # False: nunca anda; espera o respawn no lugar
        "patrol_after_idle_s": 0.0,      # só patrulha depois de N s sem monstros (espera o respawn antes)
        "respawn_probe_s": 1.5,          # sem patrulhar: um TAB de verificação a cada N s
        "nest_radius": 6.0,
        "cell_size": 1.0,
        "step_duration_s": 0.40,
        "min_step_duration_s": 0.15,
        "pattern": "spiral",
        "revisit_after_s": 60.0,
        "uncertainty_per_unit": 0.15,
        "max_uncertainty": 2.5,
        "boundary_margin": 0.5,
        "px_per_unit": 160.0,
        "blocked_ratio": 0.25,
        "use_visual_motion": True,
        "origin_match_threshold": 0.55,
        "direction_vectors": {"forward": [0, 1], "backward": [0, -1], "left": [-1, 0], "right": [1, 0]},
    },
    # Modo dungeon (ex.: Holy Beast Dungeon [Solo]): chefes em sequência, andar até o chefe,
    # contar as vitórias e clicar em Re-Enter para recomeçar.
    "dungeon": {
        "enabled": False,
        "bosses": 4,                     # chefes por entrada
        "max_runs": 0,                   # 0 = sem limite
        "walk_step_s": 1.0,              # cada passo: segura "frente" por N s e depois faz TAB
        "max_walk_steps": 15,            # passos sem achar o chefe → pausa e avisa
        "tabs_per_try": 2,
        "next_boss_wait_s": 8.0,         # após vencer um chefe: espera N s parado (TAB) antes de andar
        "probe_s": 0.4,                  # intervalo dos TABs de espera (entre um chefe e o próximo)
        "walk_tab_s": 0.4,               # andando até o chefe: TAB a cada N s sem parar de andar
        "boss_timeout_s": 240.0,         # luta com o mesmo chefe por mais que isso → procura de novo
        "kill_max_hp_pct": 50.0,         # alvo some com HP abaixo disso = chefe vencido (golpes de chefe tiram muito)
        "reenter": {
            "method": "modelo",          # onde clicar — modelo: no botão achado | posicao: num ponto fixo
            "click_mode": "auto",        # auto: cursor real com o jogo em foco, senão mensagem; alterna se falhar
            "template": "templates/dungeon/reenter.png",
            "threshold": 0.80,
            "scale_min": 0.8,
            "scale_max": 1.25,
            "pos": [0.635, 0.426],       # usado no método 'posicao' (fração da área do jogo)
            "check_every_s": 0.5,        # procura o botão enquanto não há chefe selecionado
            "check_combat_every_s": 0.5, # durante a luta (busca rápida <1 ms, no último lugar do botão)
            "wait_after_last_s": 7.0,    # sem imagem do botão: clica N s após o último chefe (resultado aparece em 5–9 s)
            "wait_result_s": 25.0,       # com a imagem: espera o "Dungeon Result" por até N s após o último chefe
            "click_retries": 3,
        },
        "loading_timeout_s": 90.0,
        "settle_s": 0.8,                 # depois do carregamento, espera a tela assentar
        "skill_after_s": 0.5,            # habilidades só depois de o chefe estar selecionado há N s…
        "skill_valid_within_s": 1.5,     # …e com uma leitura firme do painel do alvo nos últimos N s
        "accept_min_conf": 0.3,          # painel de chefe com leitura abaixo disso não conta como alvo
        "doubt_frames": 30,              # quadros seguidos de leitura duvidosa antes de largar o chefe (~4 s)
        "idle_pause_s": 180.0,           # sem chefe e sem Re-Enter por N s → pausa e avisa
        "pause_on_low_hp": False,        # HP baixo na dungeon: continua (itens de HP) em vez de pausar
        # Preparação a cada entrada (antes do 1º chefe): cura se o HP estiver baixo e aperta os atalhos de buff
        "prep": {
            "enabled": False,
            "heal_below_pct": 80.0,      # HP abaixo disso ao entrar → usa o item de HP
            "heal_key": "",              # vazio = a tecla da 1ª regra de HP da aba de itens
            "keys": ["F5", "F6"],        # atalhos apertados um a um (aceita ALT+7, ALT+8…)
            "gap_s": 0.8,                # espera entre um atalho e o próximo (animação do buff)
        },
        # Mecânicas do chefe (ex.: Stadium [Vikaralamon] (Solo)): desvio dos círculos e fase dos círculos verdes
        "mechanics": {
            "enabled": False,
            "check_every_s": 0.15,       # olha os círculos em volta da bolinha do Digimon a cada N s
            "move_keys": {"up": "W", "down": "S", "left": "A", "right": "D"},
            "dodge_step_s": 0.12,        # segura a direção por N s entre uma conferência e outra
            "move_with": "mouse",        # mouse = clica no chão logo depois da borda (anda o mínimo); teclado = WASD
            "click_mode": "auto",        # auto = cursor real com o jogo em primeiro plano, senão mensagem
            "escape_scale": 1.0,         # multiplica a distância do clique (aumente se ainda ficar dentro)
            "click_retry_s": 0.8,        # ainda dentro depois de N s → clica mais longe
            "escape_aspect": 0.75,       # o chão em perspectiva: na vertical a distância na tela é menor
            "edge_margin": 0.05,         # clica N (fração da largura) depois da borda do ataque
            "min_escape_frac": 0.08,     # nunca clica mais perto que isso
            "click_min_s": 0.4,
            "confirm_checks": 2,         # o ataque tem que aparecer em N olhadas seguidas (ataque normal pisca)
            "dodge_min_s": 0.8,          # (teclado) anda pelo menos N s (o Digimon demora a acompanhar o Tamer)
            "dodge_extra_s": 0.3,        # depois de sair do círculo, anda mais N s (margem)
            "max_dodge_s": 3.0,          # desvio mais longo que isso → desiste e volta a bater
            "hold_after_s": 1.0,         # depois de desviar, fica N s sem bater (apertar 1 faz o Digimon voltar)
            "hold_max_s": 6.0,           # runas/fumaça ainda na arena → espera sumir (no máximo N s) para bater
            "safe_spot": True,           # clica no ponto livre mais perto (fora de todas as manchas do ataque)
            "safe_clear_frac": 0.025,    # folga do ponto livre até a borda do ataque (fração da largura)
            "escape_default": "down",    # ataque em volta por igual → anda para baixo na tela (para trás)
            "separate": {"enabled": False, "after_s": 1.5, "key": "S", "hold_s": 0.6},
            "after_skill_s": 0.0,        # depois de uma habilidade, espera N s antes de desviar (0 = não espera)
            "margin": 0.12,              # a bolinha conta como dentro até 12% além da borda do círculo
            "disabled_hazards": [],      # nomes dos ataques que NÃO deve desviar (aba Dungeon)
            "buff_marks": {"F6": 3.0},   # buff que deixa marca laranja no chão: ignora anéis por N s depois dele
            # chefe com HP até N%: ele solta uma chuva de ataques até morrer → só desvia do que é fatal e bate
            "burst": {"enabled": True, "below_pct": 30.0, "dodge_only": ["Runas azuis"], "keys": []},
            # câmera longe = mais arena na tela (os círculos verdes da fase final aparecem longe do chefe)
            "camera": {"zoom_out": 15, "on_prep": True, "on_green_phase": True},
            # câmera livre do jogo (atalhos em Opções > Short Cut > Camera): liga perto do chefe, sobe e
            # inclina para ver a arena de cima; desliga a cada Re-Enter (a câmera fica presa na entrada)
            "free_roam": {"enabled": True, "toggle_key": "[", "up_key": "]", "up_hold_s": 1.5,
                          "tilt": "arrastar", "tilt_drag_frac": 0.3, "tilt_key": "NUM8", "tilt_hold_s": 1.0,
                          "setup_after_s": 1.0, "exit_on_reenter": True, "banner_wait_s": 1.2,
                          "settle_s": 0.4},
            "click_repeat_s": 0.3,       # repete o clique de desvio depois de N s (cancela um ataque na fila)
            "hazards": [],               # vazio = perfis padrão (anel de fogo laranja, runas azuis; disco vermelho = buff, desligado)
            "marker_ranges": [],         # vazio = cor padrão da bolinha (HSV)
            "green_ranges": [],          # vazio = cor padrão do círculo verde (HSV)
            "min_axis_frac": 0.045,      # círculo menor que isso (fração da largura) é ignorado (anel do Tamer)
            "green_phase": {
                "enabled": True,
                "boss_hp_pct": 10.0,     # chefe com HP até N% → procura os círculos verdes
                "circles": 3,
                "step_s": 0.2,           # anda até o círculo em passos de N s
                "inside": 1.0,           # bolinha dentro da elipse do círculo (1.0 = até a borda)…
                "cover_in": 0.5,         # …e pelo menos 50% do chão em volta dela verde
                "cover_gone": 0.15,      # chão verde abaixo disso = o círculo sumiu
                "strong_key": "",        # habilidade apertada dentro de cada círculo (vazio = nenhuma)
                "max_wait_s": 8.0,       # espera o círculo sumir por até N s
                "timeout_s": 45.0,       # fase inteira
            },
        },
    },
    # Buffs: itens de buff na barra de atalhos, renovados antes de acabar
    "buffs": {
        "enabled": False,
        "list": [
            # tipo "aviso": item de buff que mostra "Same Buff is already effected" quando ainda ativo
            #              (o macro confere pelo aviso); "simples": só aperta (ex.: habilidade do Tamer)
            {"name": "Buff 1", "enabled": False, "key": "ALT+8", "interval_min": 90.0, "tipo": "aviso"},
            {"name": "Buff 2", "enabled": False, "key": "ALT+9", "interval_min": 90.0, "tipo": "aviso"},
            {"name": "Buff 3", "enabled": False, "key": "ALT+0", "interval_min": 90.0, "tipo": "aviso"},
        ],
        "confirm_template": "templates/buffs/aviso_buff.png",   # texto "Same Buff is already effected"
        "threshold": 0.70,
        "confirm_key": "ENTER",          # só é apertada com o aviso visível (Enter sem aviso abre o chat)
        "dialog_wait_s": 1.2,
        "confirm_wait_s": 0.6,
        "gap_s": 0.8,
        "check_every_s": 5.0,
        "state_file": "config/estado_buffs.json",
    },
    "recovery": {"max_capture_failures": 5, "error_retry_s": 2.0, "max_error_recoveries": 3},
    "logging": {"level": "INFO", "dir": "logs", "save_debug_frames": False, "debug_frame_every_s": 5.0,
                "max_debug_frames": 300, "debug_jpeg_quality": 80,
                "save_dodge_frames": True, "max_dodge_frames": 60,
                # caixa-preta (dungeon): 10 s antes + 3 s depois de cada desvio / queda forte de HP / morte
                "blackbox": {"enabled": True, "only_dungeon": True, "fps": 6.0, "before_s": 10.0, "after_s": 3.0,
                             "scale": 0.6, "quality": 75, "max_events": 30, "on_dodge": True,
                             "hp_drop_pct": 35.0, "death_hp_pct": 3.0}},
}

# Seções de arquivos antigos (v1, HSV) que podem ser aproveitadas sem risco
_MIGRATABLE = ("window", "input", "keys", "hotkeys", "timing", "targeting", "navigation", "recovery", "logging")
_V1_ONLY_KEYS = {"navigation": {"px_per_unit"}}  # v1 tinha valores do simulador: não aproveitar


def default_config() -> Section:
    return _wrap(copy.deepcopy(DEFAULTS))


def _deep_merge(base: dict, upd: dict) -> None:
    for k, v in upd.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_merge(base[k], v)
        else:
            base[k] = copy.deepcopy(v)


# ------------------------------------------------------------------ validação
def _check_roi(name: str, roi: Any) -> None:
    if not (isinstance(roi, (list, tuple)) and len(roi) == 4):
        raise ConfigError(f"{name}: região deve ter 4 valores [x1, y1, x2, y2]")
    if not all(isinstance(v, (int, float)) and 0.0 <= float(v) <= 1.0 for v in roi):
        raise ConfigError(f"{name}: região deve usar valores relativos entre 0 e 1")
    if roi[2] <= roi[0] or roi[3] <= roi[1]:
        raise ConfigError(f"{name}: região inválida (vazia)")


def _check_colors(name: str, colors: Any, allow_empty: bool = True) -> None:
    from .vision.color import hex_to_bgr
    if not isinstance(colors, list) or (not allow_empty and not colors):
        raise ConfigError(f"{name}: lista de cores {'vazia' if isinstance(colors, list) else 'inválida'}")
    for c in colors:
        try:
            hex_to_bgr(c)
        except ValueError as exc:
            raise ConfigError(f"{name}: {exc}") from exc


def _check_key(name: str, key: Any) -> None:
    from .win32 import parse_combo
    try:
        parse_combo(str(key))
    except ValueError as exc:
        raise ConfigError(f"{name}: {exc}") from exc


def validate(cfg: Section) -> None:
    for name, roi in [("target_panel.roi", cfg.target_panel.roi), ("monster_detection.roi", cfg.monster_detection.roi),
                      ("motion.roi", cfg.motion.roi), ("bars.digimon_hp.roi", cfg.bars.digimon_hp.roi),
                      ("bars.digimon_ds.roi", cfg.bars.digimon_ds.roi)]:
        _check_roi(name, roi)
    for i, roi in enumerate(cfg.monster_detection.get("exclude_rois", []) or []):
        _check_roi(f"monster_detection.exclude_rois[{i}]", roi)
    for i, p in enumerate(cfg.target_profiles.profiles):
        _check_roi(f"perfil '{p.get('name', i)}'", p.roi)
        _check_colors(f"perfil '{p.get('name', i)}'", p.colors)
    _check_colors("target_panel.colors", cfg.target_panel.colors)
    _check_colors("target_panel.invalid_colors", cfg.target_panel.get("invalid_colors", []))
    _check_colors("bars.digimon_hp.colors", cfg.bars.digimon_hp.colors)
    _check_colors("bars.digimon_ds.colors", cfg.bars.digimon_ds.colors)
    _check_colors("monster_detection.colors", cfg.monster_detection.colors)

    for k, v in cfg["keys"].items():
        _check_key(f"tecla '{k}'", v)
    for k, v in cfg.hotkeys.items():
        _check_key(f"atalho '{k}'", v)
    for r in cfg["items"].rules:
        _check_key(f"item '{r.get('name')}'", r.key)
        if r.bar not in ("hp", "ds"):
            raise ConfigError(f"item '{r.get('name')}': barra deve ser 'hp' ou 'ds'")
        if not 0 < float(r.below_pct) <= 100:
            raise ConfigError(f"item '{r.get('name')}': limite deve estar entre 0 e 100%")

    for b in (cfg.get("buffs") or {}).get("list", []):
        if b.get("enabled"):
            _check_key(f"buff '{b.get('name')}'", b.get("key"))
            if b.get("tipo", "aviso") not in ("aviso", "simples"):
                raise ConfigError(f"buff '{b.get('name')}': tipo deve ser 'aviso' ou 'simples'")
            if float(b.get("interval_min", 0)) < 1:
                raise ConfigError(f"buff '{b.get('name')}': intervalo deve ser de pelo menos 1 min")

    from .input_backend import BACKENDS
    if cfg.input.backend not in BACKENDS:
        raise ConfigError(f"input.backend deve ser um de: {', '.join(BACKENDS)}")
    if cfg.input.focus_policy not in ("never", "once_at_start"):
        raise ConfigError("input.focus_policy deve ser 'never' ou 'once_at_start'")
    if cfg.window.capture_method not in ("printwindow", "screen"):
        raise ConfigError("window.capture_method deve ser 'printwindow' ou 'screen'")
    if cfg.hp.on_drop not in ("switch_target", "ignore"):
        raise ConfigError("hp.on_drop deve ser 'switch_target' ou 'ignore'")
    if cfg.hp.on_low not in ("pause", "stop", "switch_target", "ignore"):
        raise ConfigError("hp.on_low deve ser pause|stop|switch_target|ignore")
    if cfg.navigation.pattern not in ("spiral", "sweep"):
        raise ConfigError("navigation.pattern deve ser 'spiral' ou 'sweep'")
    cc = cfg.captcha
    _check_roi("captcha.search_roi", cc.search_roi)
    for sgl in cc.get("signals", []) or []:
        if not (isinstance(sgl.get("box"), list) and len(sgl["box"]) == 4 and sgl.get("file")):
            raise ConfigError(f"captcha: sinal '{sgl.get('name')}' sem arquivo ou caixa")
    if cc.get("char_area") is not None and not (isinstance(cc.char_area, list) and len(cc.char_area) == 4):
        raise ConfigError("captcha.char_area deve ser [x, y, w, h]")
    if int(cc.min_signals) < 1:
        raise ConfigError("captcha.min_signals deve ser >= 1")
    for sk in cfg.combat.get("skills", {}).get("list", []) or []:
        _check_key(f"habilidade '{sk.get('name')}'", sk.get("key"))
        if float(sk.get("cooldown_s", 0)) < 0:
            raise ConfigError(f"habilidade '{sk.get('name')}': recarga não pode ser negativa")
        if int(sk.get("min_monsters", 1)) < 1:
            raise ConfigError(f"habilidade '{sk.get('name')}': mínimo de monstros deve ser >= 1")
    dg = cfg.get("dungeon") or {}
    if dg:
        if int(dg.get("bosses", 1)) < 1:
            raise ConfigError("dungeon.bosses deve ser >= 1")
        if dg.reenter.get("click_mode", "auto") not in ("auto", "cursor", "mensagem"):
            raise ConfigError("dungeon.reenter.click_mode deve ser auto|cursor|mensagem")
        if dg.reenter.get("method") not in ("modelo", "posicao"):
            raise ConfigError("dungeon.reenter.method deve ser 'modelo' ou 'posicao'")
        pos = dg.reenter.get("pos")
        if not (isinstance(pos, list) and len(pos) == 2 and all(0 <= float(v) <= 1 for v in pos)):
            raise ConfigError("dungeon.reenter.pos deve ser [x, y] entre 0 e 1")
        prep = dg.get("prep") or {}
        for k in prep.get("keys") or []:
            _check_key("dungeon.prep.keys", k)
        if prep.get("heal_key"):
            _check_key("dungeon.prep.heal_key", prep.get("heal_key"))
        mech = dg.get("mechanics") or {}
        for d, k in (mech.get("move_keys") or {}).items():
            _check_key(f"dungeon.mechanics.move_keys.{d}", k)
        gp = mech.get("green_phase") or {}
        if gp.get("strong_key"):
            _check_key("dungeon.mechanics.green_phase.strong_key", gp.get("strong_key"))
        for hz in mech.get("hazards") or []:
            rs = hz.get("ranges") if isinstance(hz, dict) else None
            if not rs or not all(isinstance(r, list) and len(r) == 6 for r in rs):
                raise ConfigError("dungeon.mechanics.hazards: cada perfil precisa de 'ranges' [[h,s,v,h,s,v], …]")
    if cfg.combat.mode not in ("normal", "hitkill"):
        raise ConfigError("combat.mode deve ser 'normal' ou 'hitkill'")
    if cfg.monster_detection.mode not in ("barra", "mancha"):
        raise ConfigError("monster_detection.mode deve ser 'barra' ou 'mancha'")
    if cfg.targeting.max_tab_attempts < 1:
        raise ConfigError("targeting.max_tab_attempts deve ser >= 1")
    if cfg.navigation.min_step_duration_s > cfg.navigation.step_duration_s:
        raise ConfigError("navigation.min_step_duration_s não pode ser maior que step_duration_s")
    for k, v in cfg.timing.items():
        if isinstance(v, (int, float)) and v < 0:
            raise ConfigError(f"timing.{k} não pode ser negativo")
    hk = [str(v).upper() for v in cfg.hotkeys.values()]
    used = ({str(v).upper() for v in cfg["keys"].values()}
            | {str(r.key).upper() for r in cfg["items"].rules if r.enabled}
            | {str(k.get("key")).upper() for k in cfg.combat.get("skills", {}).get("list", []) or [] if k.get("enabled")}
            | {str(b.get("key")).upper() for b in (cfg.get("buffs") or {}).get("list", []) or [] if b.get("enabled")})
    clash = used.intersection(hk)
    if clash:
        raise ConfigError(f"atalho do macro igual a uma tecla do jogo: {', '.join(sorted(clash))}")


# ------------------------------------------------------------------ carregar/salvar
def load_config(path: str | Path = "config/config.yaml", overrides: dict | None = None,
                create_if_missing: bool = False) -> Section:
    path = Path(path)
    data = copy.deepcopy(DEFAULTS)
    notes: list[str] = []
    if path.exists():
        with path.open("r", encoding="utf-8") as fh:
            user = yaml.safe_load(fh) or {}
        if user.get("config_version") == CONFIG_VERSION:
            _deep_merge(data, user)
        else:
            for sec in _MIGRATABLE:
                if isinstance(user.get(sec), dict):
                    part = {k: v for k, v in user[sec].items() if k not in _V1_ONLY_KEYS.get(sec, set())}
                    _deep_merge(data[sec], part)
            notes.append("arquivo de configuração antigo migrado: regiões e cores voltaram aos padrões medidos "
                         "nas capturas; confira na interface")
    elif not create_if_missing:
        raise ConfigError(f"arquivo de configuração não encontrado: {path}")
    oc = data.get("captcha", {}).get("ocr", {})
    if path.exists() and oc.get("charset") == _OLD_DEFAULT_CHARSET:
        oc["charset"] = CHARSET_UPPER
        notes.append("CAPTCHA: lista de caracteres atualizada para só maiúsculas (o CAPTCHA real usa maiúsculas); "
                     "use 'Maiúsculas e minúsculas' na aba CAPTCHA se precisar")
    # buffs sem tipo (versão anterior): habilidades do Tamer e buffs curtos não têm o aviso "Same Buff"
    for b in (data.get("buffs") or {}).get("list", []) or []:
        if b.get("tipo") == "aviso" and float(b.get("interval_min", 90)) < 15:
            b["tipo"] = "simples"   # buff de item dura horas; intervalo curto = habilidade (sem aviso)
            if b.get("enabled"):
                notes.append(f"Buff '{b.get('name')}' (a cada {float(b['interval_min']):g} min) passou para o tipo "
                             f"'simples': com intervalo curto é habilidade, que não mostra o aviso 'Same Buff'")
        if "tipo" not in b:
            short = float(b.get("interval_min", 90)) < 15 or "SKILL" in str(b.get("name", "")).upper() \
                or "HABILIDADE" in str(b.get("name", "")).upper()
            b["tipo"] = "simples" if short else "aviso"
            if short and b.get("enabled"):
                notes.append(f"Buff '{b.get('name')}' marcado como tipo 'simples' (sem o aviso 'Same Buff'): "
                             f"agora só é apertado, sem travar o farm conferindo")
    dgd = data.get("dungeon") or {}
    if path.exists() and float(dgd.get("settle_s", 0.8)) == 2.0:
        dgd["settle_s"] = 0.8
        notes.append("Dungeon: espera após o carregamento reduzida de 2 s para 0,8 s")
    if path.exists() and float(dgd.get("probe_s", 0.4)) > 0.5:
        notes.append(f"Dungeon: TAB de espera entre chefes de {float(dgd['probe_s']):g} s para 0,4 s")
        dgd["probe_s"] = 0.4
    rr = data.get("dungeon", {}).get("reenter", {})
    if path.exists() and float(rr.get("wait_after_last_s", 4.0)) == 30.0:
        rr["wait_after_last_s"] = 7.0   # padrão antigo: longo demais, o jogo tira da dungeon em ~10 s
        notes.append("Dungeon: espera pelo Re-Enter sem imagem ajustada de 30 s para 7 s")
    if path.exists() and float(rr.get("wait_after_last_s", 7.0)) == 4.0:
        rr["wait_after_last_s"] = 7.0   # 4 s era cedo demais: o resultado aparece 5–9 s após o último chefe
    if overrides:
        _deep_merge(data, overrides)
    data["config_version"] = CONFIG_VERSION
    cfg = _wrap(data)
    validate(cfg)
    cfg["_notes"] = notes
    return cfg


def save_config(cfg: dict, path: str | Path = "config/config.yaml") -> Path:
    plain = {k: v for k, v in to_plain(cfg).items() if not str(k).startswith("_")}
    plain["config_version"] = CONFIG_VERSION
    validate(_wrap(copy.deepcopy(plain)))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    header = ("# Macro DMO — configuração gravada pela interface (python main.py).\n"
              "# Prefira editar pela interface. Regiões são relativas (0..1) ao tamanho da janela do jogo.\n")
    with tmp.open("w", encoding="utf-8") as fh:
        fh.write(header)
        yaml.safe_dump(plain, fh, allow_unicode=True, sort_keys=False, default_flow_style=None, width=120)
    tmp.replace(path)
    return path
