"""Executa o macro contra o jogo SIMULADO (tempo virtual) e mostra um resumo.

Uso:  python run_simulation.py [--segundos 300] [--strong 1] [--largura 1024 --altura 768]
Serve para conferir a lógica sem o jogo real. Não envia teclas ao Windows.
"""
import argparse

from dmo_macro.clock import SimClock
from dmo_macro.config import load_config
from dmo_macro.farm import FarmBot
from dmo_macro.input_backend import RecordingInput
from dmo_macro.logging_setup import setup_logging
from dmo_macro.sim.game import SimConfig, SimGame


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config/config.yaml")
    ap.add_argument("--segundos", type=float, default=300)
    ap.add_argument("--strong", type=int, default=1)
    ap.add_argument("--monstros", type=int, default=5)
    ap.add_argument("--largura", type=int, default=1024)
    ap.add_argument("--altura", type=int, default=768)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--log", default="INFO")
    ap.add_argument("--itens", action="store_true", help="liga as regras de item (HP no 8, DS no 9)")
    ap.add_argument("--hitkill", action="store_true", help="monstros morrem num golpe e o macro usa o modo hitkill")
    ap.add_argument("--monstros-hitkill-modo-normal", action="store_true",
                    help="monstros morrem num golpe, mas o macro fica no modo normal (para comparar)")
    a = ap.parse_args()

    cfg = load_config(a.config, create_if_missing=True)
    if a.hitkill:
        cfg.combat.mode = "hitkill"
    if a.itens:
        for r in cfg["items"].rules:
            r.enabled = True
    log_file = setup_logging(a.log, cfg.logging.dir, file_prefix="simulacao")
    clock = SimClock()
    game = SimGame(cfg, SimConfig(width=a.largura, height=a.altura, seed=a.seed,
                                  n_monsters=a.monstros, n_strong=a.strong,
                                  obstacles=[(2.5, -1.0, 3.2, 1.0)],
                                  ds_per_attack=6.0 if a.itens else 0.0,
                                  hitkill_anim_s=1.5 if (a.hitkill or a.monstros_hitkill_modo_normal) else 0.0,
                                  hit_delay_s=0.3), clock)
    inp = RecordingInput(sink=game.on_key)
    bot = FarmBot(cfg, game, inp, clock)
    bot.pause_time = 0.0

    def on_state(old, new, reason):
        if new.value == "PAUSED" and not bot.pause_time:
            bot.pause_time = clock.now()
    bot.state_listeners.append(on_state)
    bot.run(max_time=a.segundos)
    print("\n===== RESUMO DA SIMULAÇÃO =====")
    print(f"tempo virtual: {clock.now():.0f}s | log: {log_file}")
    print(f"modo de combate: {cfg.combat.mode} | abates por minuto: {game.kills / max(1e-9, clock.now()) * 60:.1f}")
    print(f"monstros derrotados: {game.kills} | ataques que acertaram: {game.attacks_landed} | "
          f"ataques sem alvo: {game.attacks_without_target}")
    print(f"HP final do personagem: {game.hp:.0f}% | maior distância do centro: {game.max_player_dist:.2f} "
          f"(raio configurado {cfg.navigation.nest_radius})")
    if bot.control.pause_reason:
        print(f"PAUSADO em t≈{bot.pause_time:.0f}s por: {bot.control.pause_reason} "
              f"(na simulação o monstro selecionado continua causando dano durante a pausa; "
              f"o macro não cura nem foge — retomar/agir é decisão do usuário)")
    print(f"itens usados: {len(game.items_used)} ({', '.join(sorted({k for _, k in game.items_used})) or '-'}) | "
          f"DS final: {game.ds:.0f}%")
    print(f"teclas presas no fim: {sorted(game.held) or 'nenhuma'}")
    print(f"estatísticas do macro: {bot.stats}")


if __name__ == "__main__":
    main()
