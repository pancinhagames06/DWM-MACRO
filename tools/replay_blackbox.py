"""Reproduz uma gravação da caixa-preta com o detector de mecânicas atual.

Uso:
    python tools/replay_blackbox.py logs/caixa_preta/<sessão>/<NNN_evento_HHMMSS> [--config config/config.yaml]

Para cada quadro: roda a detecção de novo (com os ajustes atuais), compara com o que o macro viu na hora
e escreve:
    <pasta>/replay/0000.jpg ...    quadros com a bolinha, os perigos, o ponto de fuga e as ações do macro
    <pasta>/replay/linha_do_tempo.txt
Serve para testar ajustes (cores, limites, esperas) nas lutas de verdade antes de rodar no jogo.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dmo_macro.mechanics import MechanicsDetector, draw_mech  # noqa: E402


def load_jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pasta")
    ap.add_argument("--config", default=None)
    a = ap.parse_args(argv)
    d = Path(a.pasta)
    mcfg = {}
    if a.config:
        from dmo_macro.config import load_config
        mcfg = dict(load_config(a.config).dungeon.get("mechanics") or {})
    det = MechanicsDetector(mcfg)
    rows = load_jsonl(d / "quadros.jsonl")
    events = load_jsonl(d / "eventos.jsonl")
    out = d / "replay"
    out.mkdir(exist_ok=True)
    lines = []
    ei = 0
    for r in rows:
        img = cv2.imread(str(d / f"{r['quadro']:04d}.jpg"))
        if img is None:
            continue
        v = det.view(img)
        sp = det.safe_point(img, v.marker, v.dangers, mcfg) if v.dangers and v.marker else None
        a_img = draw_mech(img, v)
        if sp:
            cv2.circle(a_img, sp, 10, (255, 0, 255), 3)
        acts = []
        while ei < len(events) and events[ei]["rel"] <= r["rel"]:
            e = events[ei]
            acts.append(e["tipo"] + (f" {e.get('tecla')}" if e.get("tecla") else "")
                        + (f" ({e['x']},{e['y']})" if "x" in e else ""))
            if "x" in e:
                sc = img.shape[1] / 1920.0 if img.shape[1] < 1900 else 1.0
                cv2.drawMarker(a_img, (int(e["x"] * sc), int(e["y"] * sc)), (0, 255, 255), cv2.MARKER_TILTED_CROSS, 24, 3)
            ei += 1
        txt = (f"{r['rel']:+6.2f}s {r.get('estado', ''):<12} HP {r.get('hp')}  alvo {r.get('alvo_hp')}  "
               f"sem bater {r.get('sem_bater_s')}  | na hora: {[p['tipo'] for p in r.get('perigos', [])]}  "
               f"| agora: {[z.kind for z in v.dangers]}  | {'; '.join(acts)}")
        lines.append(txt)
        cv2.putText(a_img, f"{r['rel']:+.2f}s  HP {r.get('hp')}", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8,
                    (255, 255, 255), 2)
        cv2.imwrite(str(out / f"{r['quadro']:04d}.jpg"), a_img, [cv2.IMWRITE_JPEG_QUALITY, 80])
    (out / "linha_do_tempo.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
