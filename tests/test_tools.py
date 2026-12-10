"""Ferramentas e pontos de entrada que podem rodar fora do Windows."""
import subprocess
import sys

import cv2

from dmo_macro import win32
from dmo_macro.sim.game import SimConfig, SimGame


def test_analyzer_on_saved_screenshot(cfg, tmp_path):
    game = SimGame(cfg, SimConfig(seed=3, n_monsters=6))
    game.on_key("TAB", True)
    p = tmp_path / "shot.png"
    cv2.imwrite(str(p), game.grab())
    r = subprocess.run([sys.executable, "tools/calibrate.py", "analisar", str(p)],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert "monstros:" in r.stdout and "HP Digimon" in r.stdout


def test_main_entry_points_fail_gracefully_off_windows():
    if win32.IS_WINDOWS:
        return
    r = subprocess.run([sys.executable, "main.py", "--console"], capture_output=True, text=True, timeout=60)
    assert r.returncode == 2 and "Windows" in (r.stdout + r.stderr)
    r = subprocess.run([sys.executable, "main.py"], capture_output=True, text=True, timeout=60)
    assert r.returncode == 2 and "Interface indisponível" in (r.stdout + r.stderr)


def test_key_mapping():
    assert win32.vk_code("tab") == 0x09
    assert win32.vk_code("1") == 0x31
    assert win32.vk_code("W") == 0x57
    assert win32.vk_code("F12") == 0x7B
    assert win32.is_char_key("1") and not win32.is_char_key("TAB")


def test_simulation_script_runs():
    r = subprocess.run([sys.executable, "run_simulation.py", "--segundos", "60", "--log", "WARNING"],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    assert "RESUMO DA SIMULAÇÃO" in r.stdout
