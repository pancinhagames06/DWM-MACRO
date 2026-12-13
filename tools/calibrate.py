"""Diagnóstico em linha de comando (a calibração normal é feita na interface: python main.py).

  python tools/calibrate.py captura           salva uma captura da janela do jogo em calibracao/capturas/
  python tools/calibrate.py analisar CAMINHO  analisa uma imagem ou pasta com a configuração atual e salva
                                              imagens anotadas em calibracao/saida/
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

from dmo_macro.config import load_config  # noqa: E402
from dmo_macro.vision.bars import BarReader  # noqa: E402
from dmo_macro.vision.debug import annotate  # noqa: E402
from dmo_macro.vision.monsters import MonsterDetector  # noqa: E402
from dmo_macro.vision.target import TargetValidator  # noqa: E402

OUT = ROOT / "calibracao"


def analyze_frame(cfg, frame):
    det = MonsterDetector(cfg.monster_detection).detect(frame)
    ts = TargetValidator(cfg.target_panel, cfg.target_profiles).read(frame)
    hp = BarReader(cfg.bars.digimon_hp).read(frame)
    ds = BarReader(cfg.bars.digimon_ds).read(frame)
    lines = [f"monstros: {len(det)}",
             f"alvo: valido={ts.valid} ({ts.reason}) hp={ts.hp_fraction * 100:.0f}%",
             f"HP Digimon: {hp.detail} | DS Digimon: {ds.detail}"]
    return annotate(frame, cfg, detections=det, extra_lines=lines[::-1]), lines


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(ROOT / "config" / "config.yaml"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("captura")
    s = sub.add_parser("analisar")
    s.add_argument("caminho")
    args = ap.parse_args()
    cfg = load_config(args.config, create_if_missing=True)

    if args.cmd == "captura":
        from dmo_macro import win32
        from dmo_macro.capture import WindowCapture
        win32.set_dpi_aware()
        cap = WindowCapture(cfg.window.title_contains, cfg.window.capture_method)
        frame = cap.grab()
        (OUT / "capturas").mkdir(parents=True, exist_ok=True)
        p = OUT / "capturas" / f"captura_{time.strftime('%Y%m%d_%H%M%S')}.png"
        cv2.imwrite(str(p), frame)
        print(f"captura salva: {p} ({frame.shape[1]}x{frame.shape[0]})")
        return

    p = Path(args.caminho)
    files = (sorted(p.glob("*.png")) + sorted(p.glob("*.jpg"))) if p.is_dir() else [p]
    out = OUT / "saida"
    out.mkdir(parents=True, exist_ok=True)
    for f in files:
        frame = cv2.imread(str(f))
        if frame is None:
            print(f"[ignorado] {f}")
            continue
        img, lines = analyze_frame(cfg, frame)
        cv2.imwrite(str(out / f"{f.stem}_anotado.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 85])
        print(f"{f.name} ({frame.shape[1]}x{frame.shape[0]}): " + " | ".join(lines))
    print(f"imagens anotadas em {out}")


if __name__ == "__main__":
    main()
