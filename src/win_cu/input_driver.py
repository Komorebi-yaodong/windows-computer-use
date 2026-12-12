"""Pure-ctypes Win32 SendInput driver with Unicode/Chinese typing, smooth drag, and safety guards."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import math
import random
import threading
import time

from . import win32_api

user32 = ctypes.WinDLL("user32", use_last_error=True)

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
INPUT_HARDWARE = 2

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_SCANCODE = 0x0008

WHEEL_DELTA = 120

ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [
        ("type", wintypes.DWORD),
        ("u", _INPUT_UNION),
    ]


user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT
user32.VkKeyScanW.argtypes = [wintypes.WCHAR]
user32.VkKeyScanW.restype = ctypes.c_short
user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
user32.MapVirtualKeyW.restype = wintypes.UINT


VK_MAP: dict[str, int] = {
    "backspace": 0x08,
    "bs": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "shift": 0x10,
    "lshift": 0xA0,
    "rshift": 0xA1,
    "ctrl": 0x11,
    "control": 0x11,
    "lctrl": 0xA2,
    "rctrl": 0xA3,
    "alt": 0x12,
    "menu": 0x12,
    "lalt": 0xA4,
    "ralt": 0xA5,
    "pause": 0x13,
    "capslock": 0x14,
    "esc": 0x1B,
    "escape": 0x1B,
    "space": 0x20,
    "pageup": 0x21,
    "pgup": 0x21,
    "pagedown": 0x22,
    "pgdn": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "printscreen": 0x2C,
    "prtsc": 0x2C,
    "insert": 0x2D,
    "ins": 0x2D,
    "delete": 0x2E,
    "del": 0x2E,
    "win": 0x5B,
    "lwin": 0x5B,
    "rwin": 0x5C,
    "apps": 0x5D,
    "num0": 0x60,
    "num1": 0x61,
    "num2": 0x62,
    "num3": 0x63,
    "num4": 0x64,
    "num5": 0x65,
    "num6": 0x66,
    "num7": 0x67,
    "num8": 0x68,
    "num9": 0x69,
    "multiply": 0x6A,
    "add": 0x6B,
    "subtract": 0x6D,
    "decimal": 0x6E,
    "divide": 0x6F,
    "f1": 0x70,
    "f2": 0x71,
    "f3": 0x72,
    "f4": 0x73,
    "f5": 0x74,
    "f6": 0x75,
    "f7": 0x76,
    "f8": 0x77,
    "f9": 0x78,
    "f10": 0x79,
    "f11": 0x7A,
    "f12": 0x7B,
    "plus": 0xBB,
    "=": 0xBB,
    ",": 0xBC,
    "comma": 0xBC,
    "-": 0xBD,
    "minus": 0xBD,
    ".": 0xBE,
    "period": 0xBE,
    "/": 0xBF,
    "`": 0xC0,
    "[": 0xDB,
    "\\": 0xDC,
    "]": 0xDD,
    "'": 0xDE,
}

EXTENDED_VKS = {
    0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28,
    0x2C, 0x2D, 0x2E, 0x5B, 0x5C, 0x5D, 0x6F, 0xA3, 0xA5,
}


class EmergencyStopError(RuntimeError):
    """Raised when the physical kill-switch or human takeover guard triggers."""


# DeepSeek-inspired held input tracker so exceptions/resets/cancels release all held inputs in LIFO order.
_held_lock = threading.Lock()
_held_inputs: list[tuple[str, str]] = []  # e.g. [("key", "ctrl"), ("mouse", "left")]
held_inputs_observer = None  # Managed worker crash-recovery journal; unset for normal MCP.


def _record_held(kind: str, name: str, is_down: bool) -> None:
    key = (kind, name.lower())
    with _held_lock:
        if is_down:
            if key not in _held_inputs:
                _held_inputs.append(key)
        else:
            if key in _held_inputs:
                _held_inputs.remove(key)
        if held_inputs_observer is not None:
            held_inputs_observer(list(_held_inputs))


def get_held_inputs() -> list[str]:
    """Return human-readable list of mouse buttons / keys currently held down by this session."""
    with _held_lock:
        return [f"{k}:{v}" for k, v in _held_inputs]


def _mouse_button_flags(button: str) -> tuple[int, int]:
    btn = button.lower().strip()
    if btn == "left":
        return MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP
    if btn == "right":
        return MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP
    if btn == "middle":
        return MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP
    raise ValueError(f"Invalid mouse button: {button!r}")


def toggle_mouse(button: str, direction: str) -> None:
    """Explicitly press ('down') or release ('up') a mouse button at the current cursor position."""
    win32_api.enable_dpi_awareness()
    check_safety_guard()
    down_flag, up_flag = _mouse_button_flags(button)
    d = direction.lower().strip()
    if d == "down":
        _send_inputs([_mouse_input(down_flag)])
        _record_held("mouse", button, True)
    elif d == "up":
        _send_inputs([_mouse_input(up_flag)])
        _record_held("mouse", button, False)
    else:
        raise ValueError(f"direction must be 'down' or 'up', got {direction!r}")


def toggle_key(key_name: str, direction: str) -> None:
    """Explicitly press ('down') or release ('up') a keyboard key across calls."""
    win32_api.enable_dpi_awareness()
    check_safety_guard()
    vk = resolve_vk(key_name)
    d = direction.lower().strip()
    if d == "down":
        press_key(vk)
        _record_held("key", key_name, True)
    elif d == "up":
        release_key(vk)
        _record_held("key", key_name, False)
    else:
        raise ValueError(f"direction must be 'down' or 'up', got {direction!r}")


def release_all_held_inputs() -> list[str]:
    """Release every currently held key or mouse button in reverse (LIFO) order."""
    with _held_lock:
        snapshot = list(reversed(_held_inputs))
        _held_inputs.clear()

    released = release_input_snapshot(snapshot)
    if held_inputs_observer is not None:
        held_inputs_observer([])
    return released


def release_input_snapshot(snapshot: list) -> list[str]:
    """Best-effort recovery of only the inputs recorded by a managed worker."""
    released: list[str] = []
    for kind, name in snapshot:
        try:
            if kind == "mouse":
                _, up_flag = _mouse_button_flags(name)
                _send_inputs([_mouse_input(up_flag)])
            elif kind == "key":
                release_key(resolve_vk(name))
            released.append(f"{kind}:{name}")
        except Exception:
            pass
    return released


def check_safety_guard(
    expected_cursor: tuple[int, int] | None = None,
    corner_failsafe: bool = True,
    takeover_threshold_px: int = 90,
) -> None:
    """Abort immediately if user hits emergency hotkey, slams mouse to top-left corner, or grabs mouse."""
    from .execution import checkpoint
    checkpoint()
    # Emergency hotkey: Ctrl + Alt + Shift + Q or Pause key
    if win32_api.is_key_pressed(0x13):  # VK_PAUSE
        raise EmergencyStopError("Emergency stop triggered via Pause key.")
    if (
        win32_api.is_key_pressed(0x11)
        and win32_api.is_key_pressed(0x12)
        and win32_api.is_key_pressed(0x10)
        and win32_api.is_key_pressed(ord("Q"))
    ):
        raise EmergencyStopError("Emergency stop triggered via Ctrl+Alt+Shift+Q.")

    cx, cy = win32_api.get_cursor_pos()
    if corner_failsafe:
        vs = win32_api.get_virtual_screen_rect()
        if cx <= vs.left + 2 and cy <= vs.top + 2:
            if expected_cursor is None or (
                expected_cursor[0] > vs.left + 10 or expected_cursor[1] > vs.top + 10
            ):
                raise EmergencyStopError(
                    "Emergency stop triggered: mouse cursor moved to top-left corner failsafe."
                )

    if expected_cursor is not None:
        dist = math.hypot(cx - expected_cursor[0], cy - expected_cursor[1])
        if dist > takeover_threshold_px:
            raise EmergencyStopError(
                f"Human takeover detected: cursor moved {int(dist)}px away from expected position."
            )


def _send_inputs(inputs: list[INPUT]) -> int:
    if not inputs:
        return 0
    arr = (INPUT * len(inputs))(*inputs)
    return int(user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT)))


def _pixel_to_abs_virtual(px: int, py: int) -> tuple[int, int]:
    vs = win32_api.get_virtual_screen_rect()
    ax = int(round((px - vs.left) * 65535 / max(1, vs.width - 1)))
    ay = int(round((py - vs.top) * 65535 / max(1, vs.height - 1)))
    return (max(0, min(65535, ax)), max(0, min(65535, ay)))


def _mouse_input(
    flags: int, dx: int = 0, dy: int = 0, mouse_data: int = 0
) -> INPUT:
    inp = INPUT()
    inp.type = INPUT_MOUSE
    inp.mi = MOUSEINPUT(
        dx=dx,
        dy=dy,
        mouseData=mouse_data & 0xFFFFFFFF,
        dwFlags=flags,
        time=0,
        dwExtraInfo=0,
    )
    return inp


def _key_input(vk: int = 0, scan: int = 0, flags: int = 0) -> INPUT:
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    inp.ki = KEYBDINPUT(
        wVk=vk,
        wScan=scan,
        dwFlags=flags,
        time=0,
        dwExtraInfo=0,
    )
    return inp


def resolve_vk(key_name: str) -> int:
    k = key_name.strip().lower()
    if k in VK_MAP:
        return VK_MAP[k]
    if len(k) == 1:
        ch = k.upper()
        if "A" <= ch <= "Z" or "0" <= ch <= "9":
            return ord(ch)
        res = user32.VkKeyScanW(k)
        if res != -1:
            return res & 0xFF
    raise ValueError(f"Unsupported key name: {key_name!r}")


def move_mouse(px: int, py: int, smooth_ms: int = 0) -> None:
    win32_api.enable_dpi_awareness()
    check_safety_guard()
    if smooth_ms <= 0:
        ax, ay = _pixel_to_abs_virtual(px, py)
        _send_inputs(
            [_mouse_input(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, ax, ay)]
        )
        return

    sx, sy = win32_api.get_cursor_pos()
    steps = max(4, min(40, smooth_ms // 12))
    step_delay = (smooth_ms / 1000.0) / steps
    for i in range(1, steps + 1):
        t = i / steps
        # Ease-out cubic
        et = 1.0 - (1.0 - t) ** 3
        cx = int(round(sx + (px - sx) * et))
        cy = int(round(sy + (py - sy) * et))
        ax, ay = _pixel_to_abs_virtual(cx, cy)
        _send_inputs(
            [_mouse_input(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, ax, ay)]
        )
        time.sleep(step_delay)
        if i % 5 == 0:
            check_safety_guard()


def move_mouse_relative(
    dx: int,
    dy: int,
    steps: int = 1,
    duration_ms: int = 0,
) -> None:
    """Send pure relative mouse motion via Win32 SendInput (MOUSEEVENTF_MOVE without ABSOLUTE)."""
    win32_api.enable_dpi_awareness()
    check_safety_guard(corner_failsafe=False)
    total_dx, total_dy = int(dx), int(dy)
    if total_dx == 0 and total_dy == 0:
        return
    n = max(1, int(steps))
    step_delay = (max(0, int(duration_ms)) / 1000.0) / n if (n > 1 and duration_ms > 0) else 0.0
    acc_x = 0
    acc_y = 0
    for i in range(1, n + 1):
        next_x = int(round(total_dx * i / n))
        next_y = int(round(total_dy * i / n))
        step_dx = next_x - acc_x
        step_dy = next_y - acc_y
        acc_x, acc_y = next_x, next_y
        if step_dx != 0 or step_dy != 0:
            _send_inputs([_mouse_input(MOUSEEVENTF_MOVE, step_dx, step_dy)])
        if step_delay > 0.0 and i < n:
            time.sleep(step_delay)
        if i % 8 == 0:
            check_safety_guard(corner_failsafe=False)


def move_mouse_human(
    px: int,
    py: int,
    duration_ms: int = 0,
    curvature: float = 0.14,
) -> None:
    """Glide mouse along a gentle cubic Bezier trajectory with minimum-jerk human velocity."""
    win32_api.enable_dpi_awareness()
    check_safety_guard()
    sx, sy = win32_api.get_cursor_pos()
    dx, dy = px - sx, py - sy
    dist = math.hypot(dx, dy)
    if dist < 6.0:
        move_mouse(px, py, smooth_ms=0)
        return

    if duration_ms <= 0:
        duration_ms = max(200, min(620, int(160 + dist * 0.32)))

    # Perpendicular unit vector for subtle organic arc
    perp_x = -dy / dist
    perp_y = dx / dist
    arc = min(65.0, dist * curvature) * (1.0 if ((px + py) % 2 == 0) else -1.0)
    c1x = sx + dx * 0.30 + perp_x * arc * 0.85
    c1y = sy + dy * 0.30 + perp_y * arc * 0.85
    c2x = sx + dx * 0.72 + perp_x * arc * 0.45
    c2y = sy + dy * 0.72 + perp_y * arc * 0.45

    steps = max(14, min(72, duration_ms // 10))
    step_delay = (duration_ms / 1000.0) / steps
    for i in range(1, steps + 1):
        u = i / steps
        # Minimum-jerk velocity profile: smooth start & smooth landing
        t = (u ** 3) * (10.0 - 15.0 * u + 6.0 * (u ** 2))
        mt = 1.0 - t
        cx = int(round(
            (mt ** 3) * sx
            + 3.0 * (mt ** 2) * t * c1x
            + 3.0 * mt * (t ** 2) * c2x
            + (t ** 3) * px
        ))
        cy = int(round(
            (mt ** 3) * sy
            + 3.0 * (mt ** 2) * t * c1y
            + 3.0 * mt * (t ** 2) * c2y
            + (t ** 3) * py
        ))
        ax, ay = _pixel_to_abs_virtual(cx, cy)
        _send_inputs(
            [_mouse_input(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, ax, ay)]
        )
        time.sleep(step_delay)
        if i % 8 == 0:
            check_safety_guard()


def press_key(vk: int) -> None:
    flags = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0
    scan = user32.MapVirtualKeyW(vk, 0)
    _send_inputs([_key_input(vk=vk, scan=scan, flags=flags)])


def release_key(vk: int) -> None:
    flags = KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0)
    scan = user32.MapVirtualKeyW(vk, 0)
    _send_inputs([_key_input(vk=vk, scan=scan, flags=flags)])


def click_at(
    px: int,
    py: int,
    button: str = "left",
    clicks: int = 1,
    modifiers: list[str] | None = None,
    hover_only: bool = False,
    hold_ms: int = 0,
    humanize: bool = False,
    hover_ms: int = 120,
) -> None:
    win32_api.enable_dpi_awareness()
    check_safety_guard()

    down_flag, up_flag = _mouse_button_flags(button)
    clamped_hold = max(0, min(5000, int(hold_ms)))

    if humanize:
        move_mouse_human(px, py)
        time.sleep(max(0.05, hover_ms / 1000.0))
    else:
        move_mouse(px, py, smooth_ms=0)
        time.sleep(0.03)
    if hover_only:
        return

    mod_vks = [resolve_vk(m) for m in (modifiers or [])]
    try:
        for vk in mod_vks:
            press_key(vk)
        if mod_vks:
            time.sleep(0.03)
        for idx in range(max(1, clicks)):
            if clamped_hold > 0:
                _send_inputs([_mouse_input(down_flag)])
                _record_held("mouse", button, True)
                try:
                    end_t = time.perf_counter() + clamped_hold / 1000.0
                    while time.perf_counter() < end_t:
                        check_safety_guard()
                        time.sleep(min(0.05, max(0.0, end_t - time.perf_counter())))
                finally:
                    _send_inputs([_mouse_input(up_flag)])
                    _record_held("mouse", button, False)
            else:
                _send_inputs([_mouse_input(down_flag), _mouse_input(up_flag)])
            if idx < clicks - 1:
                time.sleep(0.08 if humanize else 0.06)
    finally:
        for vk in reversed(mod_vks):
            release_key(vk)


def drag_between(
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    button: str = "left",
    duration_ms: int = 350,
    modifiers: list[str] | None = None,
    hold_before_ms: int = 100,
    hold_after_ms: int = 150,
    humanize: bool = False,
) -> None:
    win32_api.enable_dpi_awareness()
    check_safety_guard()

    down_flag, up_flag = _mouse_button_flags(button)
    mod_vks = [resolve_vk(m) for m in (modifiers or [])]
    if humanize:
        move_mouse_human(x1, y1)
        time.sleep(0.10)
    else:
        move_mouse(x1, y1, smooth_ms=0)
        time.sleep(0.05)

    try:
        for vk in mod_vks:
            press_key(vk)
        _send_inputs([_mouse_input(down_flag)])
        # Hold briefly so WPF/Win32 controls register drag-initiation cleanly
        time.sleep(max(0.03, hold_before_ms / 1000.0))

        # Explicit 5px initial nudge crosses Windows SM_CXDRAG/SM_CYDRAG threshold reliably
        dx_total, dy_total = x2 - x1, y2 - y1
        dist_total = math.hypot(dx_total, dy_total)
        if dist_total >= 8.0:
            nudge_x = int(round(x1 + (dx_total / dist_total) * 5.0))
            nudge_y = int(round(y1 + (dy_total / dist_total) * 5.0))
            nx, ny = _pixel_to_abs_virtual(nudge_x, nudge_y)
            _send_inputs(
                [_mouse_input(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, nx, ny)]
            )
            time.sleep(0.04)

        steps = max(10, min(64, duration_ms // 12))
        step_delay = max(0.005, (duration_ms / 1000.0) / steps)
        for i in range(1, steps + 1):
            t = i / steps
            # Smoothstep easing feels natural to WPF/3D camera drag listeners
            et = t * t * (3.0 - 2.0 * t)
            cx = int(round(x1 + dx_total * et))
            cy = int(round(y1 + dy_total * et))
            ax, ay = _pixel_to_abs_virtual(cx, cy)
            _send_inputs(
                [_mouse_input(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, ax, ay)]
            )
            time.sleep(step_delay)
            if i % 6 == 0:
                check_safety_guard()

        # Pause over target so WPF TreeView/DropTarget highlights before mouse_up
        time.sleep(max(0.04, hold_after_ms / 1000.0))
        _send_inputs([_mouse_input(up_flag)])
    finally:
        for vk in reversed(mod_vks):
            release_key(vk)


def scroll_at(
    px: int | None,
    py: int | None,
    delta_y: int = 0,
    delta_x: int = 0,
) -> None:
    """Scroll mouse wheel. Positive delta_y scrolls UP / zooms IN; negative scrolls DOWN / zooms OUT."""
    win32_api.enable_dpi_awareness()
    check_safety_guard()
    if px is not None and py is not None:
        move_mouse(px, py, smooth_ms=0)
        time.sleep(0.03)
    if delta_y:
        _send_inputs([_mouse_input(MOUSEEVENTF_WHEEL, mouse_data=int(delta_y * WHEEL_DELTA))])
    if delta_x:
        _send_inputs([_mouse_input(MOUSEEVENTF_HWHEEL, mouse_data=int(delta_x * WHEEL_DELTA))])


def send_hotkey(keys: list[str] | str, disable_ime: bool = True) -> None:
    """Send key combination like 'ctrl+s', 'alt+f4', ['ctrl', 'shift', 'p']."""
    win32_api.enable_dpi_awareness()
    check_safety_guard()
    if isinstance(keys, str):
        parts = [p.strip() for p in keys.split("+") if p.strip()]
    else:
        parts = [p.strip() for p in keys if p.strip()]
    if not parts:
        return

    lower_parts = {p.lower() for p in parts}
    # Turn off active Chinese IME composition before shortcuts (unless user explicitly toggles IME)
    if disable_ime and not (lower_parts <= {"win", "ctrl", "shift", "alt", "space"}):
        win32_api.disable_ime_for_foreground()

    vks = [resolve_vk(p) for p in parts]
    try:
        for vk in vks:
            press_key(vk)
            time.sleep(0.015)
        time.sleep(0.03)
    finally:
        for vk in reversed(vks):
            release_key(vk)
            time.sleep(0.01)


def type_unicode_direct(
    text: str,
    char_delay_ms: int = 4,
    humanize: bool = False,
) -> None:
    """Type arbitrary Unicode (including Chinese) via SendInput KEYEVENTF_UNICODE."""
    win32_api.enable_dpi_awareness()
    check_safety_guard()
    for idx, ch in enumerate(text):
        if idx % 10 == 0:
            check_safety_guard()
        if ch == "\n":
            send_hotkey("enter")
            continue
        if ch == "\t":
            send_hotkey("tab")
            continue
        if ch == "\r":
            continue
        # Encode to UTF-16 code units (handles BMP + surrogate pairs)
        utf16 = ch.encode("utf-16-le")
        inputs: list[INPUT] = []
        for i in range(0, len(utf16), 2):
            code_unit = int.from_bytes(utf16[i : i + 2], "little")
            inputs.append(_key_input(vk=0, scan=code_unit, flags=KEYEVENTF_UNICODE))
            inputs.append(
                _key_input(
                    vk=0,
                    scan=code_unit,
                    flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP,
                )
            )
        _send_inputs(inputs)
        if humanize:
            base = max(35, char_delay_ms)
            jitter = random.uniform(0.75, 1.35)
            extra = 1.4 if ch in " ,.;:，。；：" else 1.0
            time.sleep((base * jitter * extra) / 1000.0)
        elif char_delay_ms > 0:
            time.sleep(char_delay_ms / 1000.0)


def type_via_clipboard(text: str, restore_clipboard: bool = True) -> None:
    """Paste UTF-8/Chinese text via clipboard snapshot + Ctrl+V."""
    win32_api.enable_dpi_awareness()
    check_safety_guard()
    prev = win32_api.get_clipboard_text() if restore_clipboard else None
    if not win32_api.set_clipboard_text(text):
        type_unicode_direct(text)
        return
    time.sleep(0.04)
    send_hotkey(["ctrl", "v"])
    time.sleep(0.09)
    if restore_clipboard and prev is not None:
        win32_api.set_clipboard_text(prev)


def type_text(
    text: str,
    method: str = "auto",
    clear_first: bool = False,
    press_enter: bool = False,
    humanize: bool = False,
    char_delay_ms: int = 65,
) -> None:
    win32_api.enable_dpi_awareness()
    check_safety_guard()
    if clear_first:
        send_hotkey(["ctrl", "a"])
        time.sleep(0.05 if humanize else 0.03)
        send_hotkey("backspace")
        time.sleep(0.05 if humanize else 0.03)

    chosen = method.lower()
    if humanize and chosen == "auto":
        # In demo/tutorial mode, type character-by-character so viewers see real typing
        chosen = "unicode"
    elif chosen == "auto":
        # Long or multi-line text is instant and rock-solid via clipboard; short text via direct Unicode
        if len(text) > 28 or "\n" in text:
            chosen = "clipboard"
        else:
            chosen = "unicode"

    if chosen == "clipboard":
        type_via_clipboard(text)
    elif chosen == "unicode":
        type_unicode_direct(
            text,
            char_delay_ms=(char_delay_ms if humanize else 4),
            humanize=humanize,
        )
    else:
        raise ValueError(f"Invalid type method: {method!r} (expected auto|unicode|clipboard)")

    if press_enter:
        time.sleep(0.12 if humanize else 0.04)
        send_hotkey("enter")
