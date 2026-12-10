"""Gera assets/icone.ico (vários tamanhos, PNG embutido) — desenho próprio, sem arte do jogo."""
import struct
import sys
from pathlib import Path

import cv2
import numpy as np


def draw(size=256):
    s = size * 4
    img = np.zeros((s, s, 4), np.uint8)
    r = s // 6
    blue = (140, 70, 25, 255)  # BGRA
    cv2.rectangle(img, (r, 0), (s - r, s), blue, -1)
    cv2.rectangle(img, (0, r), (s, s - r), blue, -1)
    for cx, cy in ((r, r), (s - r, r), (r, s - r), (s - r, s - r)):
        cv2.circle(img, (cx, cy), r, blue, -1, cv2.LINE_AA)
    font, scale, th = cv2.FONT_HERSHEY_DUPLEX, s / 62, int(s / 18)
    (tw, tht), _ = cv2.getTextSize("M", font, scale, th)
    cv2.putText(img, "M", ((s - tw) // 2, int(s * .66)), font, scale, (255, 255, 255, 255), th, cv2.LINE_AA)
    # barrinha laranja (como a barra de HP sob o nome dos monstros)
    cv2.rectangle(img, (int(s * .16), int(s * .78)), (int(s * .84), int(s * .88)), (20, 20, 20, 255), -1)
    cv2.rectangle(img, (int(s * .18), int(s * .80)), (int(s * .66), int(s * .86)), (10, 135, 248, 255), -1)
    return cv2.resize(img, (size, size), interpolation=cv2.INTER_AREA)


def write_ico(path, sizes=(16, 24, 32, 48, 64, 128, 256)):
    base = draw(256)
    pngs = []
    for sz in sizes:
        im = base if sz == 256 else cv2.resize(base, (sz, sz), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".png", im)
        pngs.append((sz, buf.tobytes()))
    head = struct.pack("<HHH", 0, 1, len(pngs))
    offset = 6 + 16 * len(pngs)
    entries, data = b"", b""
    for sz, png in pngs:
        entries += struct.pack("<BBBBHHII", sz % 256, sz % 256, 0, 0, 1, 32, len(png), offset + len(data))
        data += png
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(head + entries + data)


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "assets/icone.ico"
    write_ico(out)
    cv2.imwrite(str(Path(out).with_suffix(".png")), draw(256))
    print("ícone gerado:", out)
