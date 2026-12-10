"""Desenho de ROIs, detecções e estado sobre uma captura (diagnóstico/calibração)."""
from __future__ import annotations

import cv2
import numpy as np

from .roi import roi_to_px


def annotate(frame: np.ndarray, cfg, tracks=None, detections=None, state: str = "",
             extra_lines: list[str] | None = None) -> np.ndarray:
    img = frame.copy()

    def box(roi, color, label):
        x1, y1, x2, y2 = roi_to_px(roi, img.shape)
        cv2.rectangle(img, (x1, y1), (x2, y2), color, 1)
        cv2.putText(img, label, (x1 + 2, max(10, y1 - 3)), cv2.FONT_HERSHEY_SIMPLEX, 0.4, color, 1)

    box(cfg.monster_detection.roi, (255, 255, 0), "deteccao")
    for ex in cfg.monster_detection.get("exclude_rois", []) or []:
        box(ex, (128, 128, 128), "excluido")
    box(cfg.target_panel.roi, (0, 255, 255), "alvo")
    box(cfg.bars.digimon_hp.roi, (0, 0, 255), "HP")
    box(cfg.bars.digimon_ds.roi, (255, 128, 0), "DS")
    for d in detections or []:
        cv2.rectangle(img, (d.x, d.y), (d.x + d.w, d.y + d.h), (0, 200, 255), 1)
        cv2.putText(img, f"{d.confidence:.2f}", (d.x, d.y + d.h + 12), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 200, 255), 1)
    for t in tracks or []:
        d = t.det
        cv2.rectangle(img, (d.x, d.y), (d.x + d.w, d.y + d.h), (0, 255, 0), 2)
        cv2.putText(img, f"#{t.track_id} {t.confidence:.2f}", (d.x, d.y - 4),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 0), 1)
    lines = ([f"estado: {state}"] if state else []) + (extra_lines or [])
    for i, line in enumerate(lines):
        cv2.putText(img, line, (8, img.shape[0] - 10 - 16 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
    return img
