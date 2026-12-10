"""Pastas no executável: config/templates/logs ficam na pasta do projeto, ao lado de MacroDMO/."""
import sys

from dmo_macro import paths


def test_frozen_exe_inside_project_uses_project_folder(tmp_path, monkeypatch):
    proj = tmp_path / "Macro para fins estudantis"
    (proj / "config").mkdir(parents=True)
    (proj / "templates" / "captcha").mkdir(parents=True)
    exe = proj / "MacroDMO" / "MacroDMO.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    assert paths.app_base() == proj
    monkeypatch.chdir(tmp_path)
    assert paths.ensure_cwd() == proj
    import os
    assert os.getcwd() == str(proj)


def test_frozen_exe_alone_uses_its_own_folder(tmp_path, monkeypatch):
    exe = tmp_path / "solto" / "MacroDMO.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    assert paths.app_base() == exe.parent


def test_source_mode_and_icon():
    assert (paths.app_base() / "main.py").exists()
    ico = paths.icon_path()
    assert ico is not None and ico.read_bytes()[:4] == b"\x00\x00\x01\x00"


def test_captcha_templates_found_from_any_cwd(tmp_path, monkeypatch):
    from dmo_macro.captcha.detector import CaptchaDetector
    from dmo_macro.config import default_config
    monkeypatch.chdir(tmp_path)  # como um atalho com outra pasta de início
    assert CaptchaDetector(default_config().captcha).calibrated
