"""Ligações mínimas com a API do Windows via ctypes (sem pywin32).

Importar este módulo fora do Windows não falha; as funções levantam
OSError se usadas em outro sistema.
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

import numpy as np

IS_WINDOWS = sys.platform == "win32"

# ---------------------------------------------------------------- teclas
VK = {
    "TAB": 0x09, "ENTER": 0x0D, "SHIFT": 0x10, "CTRL": 0x11, "ALT": 0x12, "ESC": 0x1B,
    "SPACE": 0x20, "LEFT": 0x25, "UP": 0x26, "RIGHT": 0x27, "DOWN": 0x28,
    "PAUSE": 0x13, "INSERT": 0x2D, "DELETE": 0x2E, "HOME": 0x24, "END": 0x23,
    "PAGEUP": 0x21, "PAGEDOWN": 0x22,
}
for _i in range(10):
    VK[str(_i)] = 0x30 + _i
for _c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
    VK[_c] = ord(_c)
for _i in range(1, 13):
    VK[f"F{_i}"] = 0x6F + _i
VK.update({"[": 0xDB, "]": 0xDD, "\\": 0xDC, ";": 0xBA, "'": 0xDE, ",": 0xBC, ".": 0xBE, "/": 0xBF,
           "`": 0xC0, "-": 0xBD, "=": 0xBB})
for _i in range(10):
    VK[f"NUM{_i}"] = 0x60 + _i
VK.update({"NUMPLUS": 0x6B, "NUMMINUS": 0x6D, "NUM*": 0x6A, "NUM/": 0x6F})
EXTENDED_VKS = {0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x24, 0x23, 0x21, 0x22}
MODIFIERS = ("CTRL", "ALT", "SHIFT")
_ALIASES = {"CONTROL": "CTRL", "MENU": "ALT", "ESCAPE": "ESC", "RETURN": "ENTER", "PGUP": "PAGEUP",
            "PGDN": "PAGEDOWN", "DEL": "DELETE", "INS": "INSERT"}

# Todos os atalhos da barra do jogo (fileiras X, + e C)
GAME_SHORTCUTS = ([f"F{i}" for i in range(1, 11)] + [f"ALT+{i % 10}" for i in range(1, 11)]
                  + [str(i % 10) for i in range(1, 11)])


def _norm(key: str) -> str:
    k = str(key).strip().upper()
    return _ALIASES.get(k, k)


def vk_code(name: str) -> int:
    key = _norm(name)
    if key not in VK:
        raise ValueError(f"tecla desconhecida: {name!r}")
    return VK[key]


def parse_combo(combo: str) -> tuple[list[str], str]:
    """'ALT+1' → (['ALT'], '1'). Aceita CTRL/ALT/SHIFT + uma tecla."""
    raw = str(combo).replace(" ", "")
    if not raw or raw.endswith("+") or raw.startswith("+") or "++" in raw:
        raise ValueError(f"tecla inválida: {combo!r}")
    parts = [_norm(p) for p in raw.split("+")]
    *mods, key = parts
    for m in mods:
        if m not in MODIFIERS:
            raise ValueError(f"modificador inválido em {combo!r}: {m}")
    vk_code(key)
    return mods, key


def normalize_combo(combo: str) -> str:
    mods, key = parse_combo(combo)
    ordered = [m for m in MODIFIERS if m in mods]
    return "+".join(ordered + [key])


def is_char_key(name: str) -> bool:
    key = str(name).strip().upper()
    return len(key) == 1 and key.isalnum()


if IS_WINDOWS:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
                                           wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)]
    user32.SendMessageTimeoutW.restype = ctypes.c_size_t
    user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.FlashWindowEx.argtypes = [ctypes.c_void_p]
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.GetKeyboardState.argtypes = [ctypes.POINTER(ctypes.c_ubyte)]
    user32.SetKeyboardState.argtypes = [ctypes.POINTER(ctypes.c_ubyte)]
    user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]

    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.BitBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                             wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                    ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                    ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                    ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]

    gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                                ctypes.c_void_p, ctypes.POINTER(BITMAPINFO), wintypes.UINT]

    ULONG_PTR = ctypes.c_size_t

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]

WM_KEYDOWN, WM_KEYUP, WM_CHAR = 0x0100, 0x0101, 0x0102
WM_SYSKEYDOWN, WM_SYSKEYUP = 0x0104, 0x0105
WM_ACTIVATE, WM_SETFOCUS, WM_ACTIVATEAPP, WM_NCACTIVATE = 0x0006, 0x0007, 0x001C, 0x0086
WA_ACTIVE = 1
SMTO_ABORTIFHUNG = 0x0002
INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_SCANCODE = 0x1, 0x2, 0x8
PW_CLIENTONLY, PW_RENDERFULLCONTENT = 0x1, 0x2
SRCCOPY = 0x00CC0020


def _require_windows() -> None:
    if not IS_WINDOWS:
        raise OSError("esta função só funciona no Windows")


def set_dpi_aware() -> None:
    """Evita que o Windows escale as coordenadas (telas com zoom 125%/150%)."""
    if not IS_WINDOWS:
        return
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def find_windows(title_contains: str) -> list[tuple[int, str]]:
    _require_windows()
    found: list[tuple[int, str]] = []
    needle = title_contains.lower()

    def cb(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                if needle in buf.value.lower():
                    found.append((int(hwnd), buf.value))
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return found


def is_window(hwnd: int) -> bool:
    return bool(IS_WINDOWS and user32.IsWindow(hwnd))


def is_minimized(hwnd: int) -> bool:
    return bool(IS_WINDOWS and user32.IsIconic(hwnd))


def client_size(hwnd: int) -> tuple[int, int]:
    _require_windows()
    r = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(r))
    return r.right - r.left, r.bottom - r.top


def client_origin(hwnd: int) -> tuple[int, int]:
    _require_windows()
    p = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(p))
    return p.x, p.y


def foreground_window() -> int:
    _require_windows()
    return int(user32.GetForegroundWindow() or 0)


def bring_to_front(hwnd: int) -> bool:
    _require_windows()
    return bool(user32.SetForegroundWindow(hwnd))


def _bitmap_to_array(memdc, bmp, w: int, h: int) -> np.ndarray:
    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = w
    bmi.bmiHeader.biHeight = -h  # top-down
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = 0
    buf = np.empty((h, w, 4), dtype=np.uint8)
    lines = gdi32.GetDIBits(memdc, bmp, 0, h, buf.ctypes.data, ctypes.byref(bmi), 0)
    if lines != h:
        raise OSError("GetDIBits falhou")
    return np.ascontiguousarray(buf[:, :, :3])  # BGRA → BGR


def capture_printwindow(hwnd: int) -> np.ndarray:
    """Captura a área cliente via PrintWindow (pode funcionar com a janela
    coberta por outras; não funciona se minimizada)."""
    _require_windows()
    w, h = client_size(hwnd)
    if w <= 0 or h <= 0:
        raise OSError("janela sem área cliente (minimizada?)")
    hdc = user32.GetDC(hwnd)
    memdc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    old = gdi32.SelectObject(memdc, bmp)
    try:
        ok = user32.PrintWindow(hwnd, memdc, PW_CLIENTONLY | PW_RENDERFULLCONTENT)
        if not ok:
            raise OSError("PrintWindow retornou falha")
        return _bitmap_to_array(memdc, bmp, w, h)
    finally:
        gdi32.SelectObject(memdc, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(memdc)
        user32.ReleaseDC(hwnd, hdc)


def capture_screen_region(hwnd: int) -> np.ndarray:
    """Copia os pixels da tela na posição da janela (exige janela visível e descoberta)."""
    _require_windows()
    w, h = client_size(hwnd)
    x, y = client_origin(hwnd)
    hdc = user32.GetDC(0)
    memdc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    old = gdi32.SelectObject(memdc, bmp)
    try:
        if not gdi32.BitBlt(memdc, 0, 0, w, h, hdc, x, y, SRCCOPY):
            raise OSError("BitBlt falhou")
        return _bitmap_to_array(memdc, bmp, w, h)
    finally:
        gdi32.SelectObject(memdc, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(memdc)
        user32.ReleaseDC(0, hdc)


def _scan(vk: int) -> int:
    return int(user32.MapVirtualKeyW(vk, 0))


def _deliver(hwnd: int, msg: int, wparam: int, lparam: int, sync: bool) -> bool:
    """PostMessage (assíncrono) ou SendMessageTimeout (síncrono, com limite de 100 ms)."""
    if not sync:
        return bool(user32.PostMessageW(hwnd, msg, wparam, lparam))
    res = ctypes.c_size_t(0)
    return bool(user32.SendMessageTimeoutW(hwnd, msg, wparam, lparam, SMTO_ABORTIFHUNG, 100, ctypes.byref(res)))


def fake_activate(hwnd: int, sync: bool = False) -> bool:
    """Diz à janela que ela foi ativada (WM_ACTIVATEAPP/WM_NCACTIVATE/WM_ACTIVATE/WM_SETFOCUS)
    SEM mudar a janela em primeiro plano. Alguns jogos só processam teclas quando
    acreditam estar ativos; se o jogo consultar o Windows diretamente, não adianta."""
    _require_windows()
    ok = _deliver(hwnd, WM_ACTIVATEAPP, 1, 0, sync)
    ok = _deliver(hwnd, WM_NCACTIVATE, 1, 0, sync) and ok
    ok = _deliver(hwnd, WM_ACTIVATE, WA_ACTIVE, 0, sync) and ok
    ok = _deliver(hwnd, WM_SETFOCUS, 0, 0, sync) and ok
    return ok


def post_key(hwnd: int, vk: int, down: bool, send_char: bool = False, alt_held: bool = False,
             sync: bool = False) -> bool:
    """WM_KEYDOWN/UP (ou WM_SYSKEYDOWN/UP quando ALT está segurado, como o Windows faz)."""
    _require_windows()
    scan = _scan(vk)
    ext = 1 if vk in EXTENDED_VKS else 0
    lparam = 1 | (scan << 16) | (ext << 24)
    sys_msg = alt_held or vk == VK["ALT"]
    if alt_held:
        lparam |= 1 << 29  # context code: ALT pressionado
    if not down:
        lparam |= (1 << 30) | (1 << 31)
    if sys_msg and not (vk == VK["ALT"] and not down):
        msg = WM_SYSKEYDOWN if down else WM_SYSKEYUP
    else:
        msg = WM_KEYDOWN if down else WM_KEYUP
    ok = _deliver(hwnd, msg, vk, lparam, sync)
    if ok and down and send_char and not alt_held:
        _deliver(hwnd, WM_CHAR, ord(chr(vk).lower()) if 0x41 <= vk <= 0x5A else vk, lparam, sync)
    return bool(ok)


def send_key(vk: int, down: bool) -> bool:
    """SendInput com scancode (vai para a janela em primeiro plano)."""
    _require_windows()
    flags = KEYEVENTF_SCANCODE | (0 if down else KEYEVENTF_KEYUP)
    if vk in EXTENDED_VKS:
        flags |= KEYEVENTF_EXTENDEDKEY
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.u.ki = KEYBDINPUT(wVk=0, wScan=_scan(vk), dwFlags=flags, time=0, dwExtraInfo=0)
    return user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)) == 1


MOD_SIDE = {"ALT": (0xA4,), "CTRL": (0xA2,), "SHIFT": (0xA0,)}   # VK_LMENU, VK_LCONTROL, VK_LSHIFT


def post_combo_with_state(hwnd: int, mods: list[str], key: str, hold_s: float = 0.05) -> bool:
    """Atalho com modificador (ex.: ALT+8) por mensagens, com o estado do teclado do jogo marcado como
    "Alt apertado" durante o envio. Jogos que conferem o Alt com GetKeyState (e não pela mensagem)
    só reconhecem o atalho assim. Não mexe no teclado real nem no foco."""
    import time as _t
    _require_windows()
    tid_game = user32.GetWindowThreadProcessId(hwnd, None)
    tid_me = kernel32.GetCurrentThreadId()
    attached = bool(tid_game) and tid_game != tid_me and bool(user32.AttachThreadInput(tid_me, tid_game, True))
    state = (ctypes.c_ubyte * 256)()
    try:
        user32.GetKeyboardState(state)
        old = bytes(state)
        mod_vks = [VK[m] for m in mods] + [v for m in mods for v in MOD_SIDE.get(m, ())]
        for v in mod_vks:
            state[v] |= 0x80
        user32.SetKeyboardState(state)
        alt = "ALT" in mods
        ok = True
        for m in mods:
            ok = post_key(hwnd, VK[m], True, sync=True) and ok
        ok = post_key(hwnd, vk_code(key), True, alt_held=alt, sync=True) and ok
        _t.sleep(hold_s)
        ok = post_key(hwnd, vk_code(key), False, alt_held=alt, sync=True) and ok
        for m in reversed(mods):
            ok = post_key(hwnd, VK[m], False, sync=True) and ok
        return bool(ok)
    finally:
        restore = (ctypes.c_ubyte * 256).from_buffer_copy(old) if "old" in locals() else None
        if restore is not None:
            user32.SetKeyboardState(restore)
        if attached:
            user32.AttachThreadInput(tid_me, tid_game, False)


def send_combo(mods: list[str], key: str, hold_s: float = 0.05) -> bool:
    """Atalho pelo teclado do sistema (SendInput): igual a apertar de verdade. Só com o jogo em foco."""
    import time as _t
    _require_windows()
    ok = True
    for m in mods:
        ok = send_key(VK[m], True) and ok
    ok = send_key(vk_code(key), True) and ok
    _t.sleep(hold_s)
    ok = send_key(vk_code(key), False) and ok
    for m in reversed(mods):
        ok = send_key(VK[m], False) and ok
    return ok


# ------------------------------------------------------------------ mouse
WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP, MK_LBUTTON = 0x0200, 0x0201, 0x0202, 0x0001
INPUT_MOUSE = 0
MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0002, 0x0004


def post_click(hwnd: int, x: int, y: int, sync: bool = False, hold_s: float = 0.05) -> bool:
    """Clique esquerdo por mensagens na posição (x, y) da área cliente. Não move o cursor real."""
    import time as _t
    _require_windows()
    lp = (int(y) & 0xFFFF) << 16 | (int(x) & 0xFFFF)
    ok = _deliver(hwnd, WM_MOUSEMOVE, 0, lp, sync)
    ok = _deliver(hwnd, WM_LBUTTONDOWN, MK_LBUTTON, lp, sync) and ok
    _t.sleep(hold_s)
    ok = _deliver(hwnd, WM_LBUTTONUP, 0, lp, sync) and ok
    return bool(ok)


WM_MOUSEWHEEL, MOUSEEVENTF_WHEEL, WHEEL_DELTA = 0x020A, 0x0800, 120
WM_RBUTTONDOWN, WM_RBUTTONUP, MK_RBUTTON = 0x0204, 0x0205, 0x0002
MOUSEEVENTF_MOVE, MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP = 0x0001, 0x0008, 0x0010


def post_right_drag(hwnd: int, x: int, y: int, dx: int, dy: int, steps: int = 12, step_s: float = 0.02,
                    sync: bool = False) -> bool:
    """Arrasta com o botão direito por mensagens (gira a câmera). Não move o cursor real."""
    import time as _t
    _require_windows()

    def lp(px, py):
        return (int(py) & 0xFFFF) << 16 | (int(px) & 0xFFFF)
    ok = _deliver(hwnd, WM_MOUSEMOVE, 0, lp(x, y), sync)
    ok = _deliver(hwnd, WM_RBUTTONDOWN, MK_RBUTTON, lp(x, y), sync) and ok
    for i in range(1, steps + 1):
        _t.sleep(step_s)
        ok = _deliver(hwnd, WM_MOUSEMOVE, MK_RBUTTON, lp(x + dx * i / steps, y + dy * i / steps), sync) and ok
    ok = _deliver(hwnd, WM_RBUTTONUP, 0, lp(x + dx, y + dy), sync) and ok
    return bool(ok)


def send_right_drag(hwnd: int, x: int, y: int, dx: int, dy: int, steps: int = 12, step_s: float = 0.02) -> bool:
    """Arrasta com o botão direito pelo mouse do sistema (SendInput, movimento relativo — é o que a câmera
    da maioria dos jogos lê). Só com o jogo em primeiro plano; o cursor volta para onde estava."""
    import time as _t
    _require_windows()
    ox, oy = client_origin(hwnd)
    old = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(old))
    user32.SetCursorPos(ox + int(x), oy + int(y))
    _t.sleep(0.03)

    def mouse(flags, mx=0, my=0):
        inp = INPUT(type=INPUT_MOUSE)
        inp.u.mi = MOUSEINPUT(dx=int(mx), dy=int(my), mouseData=0, dwFlags=flags, time=0, dwExtraInfo=0)
        return user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)) == 1
    ok = mouse(MOUSEEVENTF_RIGHTDOWN)
    try:
        done_x = done_y = 0
        for i in range(1, steps + 1):
            _t.sleep(step_s)
            tx, ty = round(dx * i / steps), round(dy * i / steps)
            ok = mouse(MOUSEEVENTF_MOVE, tx - done_x, ty - done_y) and ok
            done_x, done_y = tx, ty
    finally:
        _t.sleep(step_s)
        ok = mouse(MOUSEEVENTF_RIGHTUP) and ok
        user32.SetCursorPos(old.x, old.y)
    return ok


def post_wheel(hwnd: int, x: int, y: int, notches: int, sync: bool = False) -> bool:
    """Rodinha do mouse por mensagem (negativo = afasta a câmera). Não move o cursor real.
    WM_MOUSEWHEEL leva a posição em coordenadas de tela."""
    _require_windows()
    ox, oy = client_origin(hwnd)
    sx, sy = ox + int(x), oy + int(y)
    lp = (int(sy) & 0xFFFF) << 16 | (int(sx) & 0xFFFF)
    step = WHEEL_DELTA if notches > 0 else -WHEEL_DELTA
    ok = True
    for _ in range(abs(int(notches))):
        wp = (step & 0xFFFF) << 16
        ok = _deliver(hwnd, WM_MOUSEWHEEL, wp, lp, sync) and ok
    return bool(ok)


def send_wheel(hwnd: int, x: int, y: int, notches: int) -> bool:
    """Rodinha do sistema (SendInput) com o cursor sobre o jogo; o cursor volta para onde estava."""
    import time as _t
    _require_windows()
    ox, oy = client_origin(hwnd)
    old = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(old))
    user32.SetCursorPos(ox + int(x), oy + int(y))
    _t.sleep(0.03)
    ok = True
    step = WHEEL_DELTA if notches > 0 else -WHEEL_DELTA
    for _ in range(abs(int(notches))):
        inp = INPUT(type=INPUT_MOUSE)
        inp.u.mi = MOUSEINPUT(dx=0, dy=0, mouseData=ctypes.c_ulong(step & 0xFFFFFFFF).value,
                              dwFlags=MOUSEEVENTF_WHEEL, time=0, dwExtraInfo=0)
        ok = user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)) == 1 and ok
        _t.sleep(0.03)
    user32.SetCursorPos(old.x, old.y)
    return ok


def send_click(hwnd: int, x: int, y: int, hold_s: float = 0.05) -> bool:
    """Clique do sistema (SendInput) na posição da área cliente. O cursor volta para onde estava."""
    import time as _t
    _require_windows()
    ox, oy = client_origin(hwnd)
    old = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(old))
    user32.SetCursorPos(ox + int(x), oy + int(y))
    _t.sleep(0.03)
    ok = True
    for flag in (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP):
        inp = INPUT(type=INPUT_MOUSE)
        inp.u.mi = MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=flag, time=0, dwExtraInfo=0)
        ok = user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)) == 1 and ok
        _t.sleep(hold_s)
    user32.SetCursorPos(old.x, old.y)
    return ok


def key_is_down(vk: int) -> bool:
    if not IS_WINDOWS:
        return False
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


# ------------------------------------------------------------------ barra de tarefas
FLASHW_STOP, FLASHW_ALL, FLASHW_TIMERNOFG = 0, 3, 12
TBPF_NOPROGRESS, TBPF_NORMAL, TBPF_ERROR, TBPF_PAUSED = 0, 2, 4, 8  # PAUSED = barra AMARELA
_taskbar = None


class _FLASHWINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("hwnd", wintypes.HWND), ("dwFlags", wintypes.DWORD),
                ("uCount", wintypes.UINT), ("dwTimeout", wintypes.DWORD)]


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort), ("Data3", ctypes.c_ushort),
                ("Data4", ctypes.c_ubyte * 8)]


def flash_window(hwnd: int, on: bool) -> bool:
    """Pisca o botão da janela na barra de tarefas (laranja/amarelo) até ela receber o foco."""
    if not IS_WINDOWS or not hwnd:
        return False
    info = _FLASHWINFO(ctypes.sizeof(_FLASHWINFO), hwnd, (FLASHW_ALL | FLASHW_TIMERNOFG) if on else FLASHW_STOP,
                       0, 0)
    return bool(user32.FlashWindowEx(ctypes.byref(info)))


def _taskbar_list():
    """ITaskbarList3 via COM puro (ctypes), criado uma vez na thread da interface."""
    global _taskbar
    if _taskbar is not None:
        return _taskbar
    ole32 = ctypes.windll.ole32
    ole32.CoInitializeEx(None, 0x2)  # STA; ignora "já inicializado"
    clsid, iid = _GUID(), _GUID()
    ole32.CLSIDFromString(ctypes.c_wchar_p("{56FDF344-FD6D-11d0-958A-006097C9A090}"), ctypes.byref(clsid))
    ole32.CLSIDFromString(ctypes.c_wchar_p("{EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF}"), ctypes.byref(iid))
    ptr = ctypes.c_void_p()
    hr = ole32.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid), ctypes.byref(ptr))
    if hr != 0 or not ptr.value:
        raise OSError(f"ITaskbarList3 indisponível (HRESULT {hr & 0xFFFFFFFF:#x})")
    vt = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents

    def method(idx, *argtypes):
        return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)(vt[idx])
    method(3)(ptr)  # HrInit
    _taskbar = (ptr, method(9, wintypes.HWND, ctypes.c_ulonglong, ctypes.c_ulonglong),  # SetProgressValue
                method(10, wintypes.HWND, ctypes.c_int))                                  # SetProgressState
    return _taskbar


def taskbar_progress(hwnd: int, state: int, value: int = 100) -> bool:
    """Cor do ícone na barra de tarefas: TBPF_PAUSED = amarelo, TBPF_ERROR = vermelho, TBPF_NOPROGRESS = normal."""
    if not IS_WINDOWS or not hwnd:
        return False
    ptr, set_value, set_state = _taskbar_list()
    if state != TBPF_NOPROGRESS:
        set_value(ptr, hwnd, value, 100)
    return set_state(ptr, hwnd, state) == 0


def taskbar_attention(hwnd: int, on: bool) -> str:
    """Liga/desliga o alerta na barra de tarefas: botão piscando + barra amarela. Nunca levanta exceção."""
    done = []
    try:
        if flash_window(hwnd, on):
            done.append("piscando" if on else "parou de piscar")
    except Exception:
        pass
    try:
        if taskbar_progress(hwnd, TBPF_PAUSED if on else TBPF_NOPROGRESS):
            done.append("barra amarela" if on else "barra normal")
    except Exception as exc:
        done.append(f"barra amarela indisponível ({exc})")
    return ", ".join(done)
