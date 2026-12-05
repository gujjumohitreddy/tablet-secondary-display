"""Windows touch, trackpad, mouse, and keyboard input injection via SendInput."""

from __future__ import annotations

import ctypes
import os
from typing import Any

from app.display import CaptureRect, enable_per_monitor_dpi_awareness

# Win32 SendInput constants
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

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

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

SPECIAL_VK_MAP: dict[str, int] = {
    "Backspace": 0x08,
    "Tab": 0x09,
    "Enter": 0x0D,
    "Shift": 0x10,
    "Control": 0x11,
    "Ctrl": 0x11,
    "Alt": 0x12,
    "Pause": 0x13,
    "CapsLock": 0x14,
    "Escape": 0x1B,
    "Esc": 0x1B,
    "Space": 0x20,
    " ": 0x20,
    "PageUp": 0x21,
    "PageDown": 0x22,
    "End": 0x23,
    "Home": 0x24,
    "ArrowLeft": 0x25,
    "ArrowUp": 0x26,
    "ArrowRight": 0x27,
    "ArrowDown": 0x28,
    "PrintScreen": 0x2C,
    "Insert": 0x2D,
    "Delete": 0x2E,
    "Del": 0x2E,
    "Meta": 0x5B,
    "Win": 0x5B,
    "LWin": 0x5B,
    "VolumeMute": 0xAD,
    "VolumeDown": 0xAE,
    "VolumeUp": 0xAF,
    "MediaNext": 0xB0,
    "MediaPrev": 0xB1,
    "PlayPause": 0xB3,
    "F1": 0x70,
    "F2": 0x71,
    "F3": 0x72,
    "F4": 0x73,
    "F5": 0x74,
    "F6": 0x75,
    "F7": 0x76,
    "F8": 0x77,
    "F9": 0x78,
    "F10": 0x79,
    "F11": 0x7A,
    "F12": 0x7B,
}

MODIFIER_VK_MAP: dict[str, int] = {
    "ctrl": 0x11,
    "control": 0x11,
    "alt": 0x12,
    "shift": 0x10,
    "win": 0x5B,
    "meta": 0x5B,
}

HOTKEY_COMBOS: dict[str, list[int]] = {
    "copy": [0x11, 0x43],        # Ctrl+C
    "paste": [0x11, 0x56],       # Ctrl+V
    "cut": [0x11, 0x58],         # Ctrl+X
    "undo": [0x11, 0x5A],        # Ctrl+Z
    "redo": [0x11, 0x59],        # Ctrl+Y
    "select_all": [0x11, 0x41],  # Ctrl+A
    "save": [0x11, 0x53],        # Ctrl+S
    "new_tab": [0x11, 0x54],     # Ctrl+T
    "close_tab": [0x11, 0x57],   # Ctrl+W
    "alt_tab": [0x12, 0x09],     # Alt+Tab
    "alt_f4": [0x12, 0x73],      # Alt+F4
    "win_d": [0x5B, 0x44],       # Win+D
    "win_e": [0x5B, 0x45],       # Win+E
    "win_tab": [0x5B, 0x09],     # Win+Tab
    "snap_left": [0x5B, 0x25],   # Win+Left
    "snap_right": [0x5B, 0x27],  # Win+Right
    "vol_mute": [0xAD],
    "vol_down": [0xAE],
    "vol_up": [0xAF],
    "play_pause": [0xB3],
}


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.c_ulong),
        ("wParamL", ctypes.c_ushort),
        ("wParamH", ctypes.c_ushort),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_ulong),
        ("union", _INPUT_UNION),
    ]


def resolve_virtual_key(key_name: str) -> int | None:
    """Resolve a browser KeyboardEvent.key or key label to a Windows Virtual-Key code."""
    if not key_name:
        return None
    if key_name in SPECIAL_VK_MAP:
        return SPECIAL_VK_MAP[key_name]
    if len(key_name) == 1:
        ch = key_name.upper()
        if "A" <= ch <= "Z" or "0" <= ch <= "9":
            return ord(ch)
        if os.name == "nt":
            vk_raw = ctypes.windll.user32.VkKeyScanW(ord(key_name))
            if vk_raw != -1:
                return vk_raw & 0xFF
    return None


def map_normalized_to_virtual_desktop(
    nx: float,
    ny: float,
    capture_rect: CaptureRect,
    virtual_bounds: tuple[int, int, int, int],
) -> tuple[int, int]:
    """Map normalized [0, 1] client coordinates to Windows [0, 65535] VIRTUALDESK units."""
    cx = max(0.0, min(1.0, float(nx)))
    cy = max(0.0, min(1.0, float(ny)))

    pixel_x = capture_rect.left + cx * max(0, capture_rect.width - 1)
    pixel_y = capture_rect.top + cy * max(0, capture_rect.height - 1)

    vx, vy, vw, vh = virtual_bounds
    abs_x = int(round((pixel_x - vx) * 65535.0 / max(1, vw - 1)))
    abs_y = int(round((pixel_y - vy) * 65535.0 / max(1, vh - 1)))

    return max(0, min(65535, abs_x)), max(0, min(65535, abs_y))


class InputController:
    """Injects mouse, trackpad, and keyboard events into Windows."""

    def __init__(self) -> None:
        enable_per_monitor_dpi_awareness()

    def _get_virtual_bounds(self) -> tuple[int, int, int, int]:
        if os.name != "nt":
            return (0, 0, 1920, 1080)
        user32 = ctypes.windll.user32
        vx = int(user32.GetSystemMetrics(SM_XVIRTUALSCREEN))
        vy = int(user32.GetSystemMetrics(SM_YVIRTUALSCREEN))
        vw = int(user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)) or 1920
        vh = int(user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)) or 1080
        return vx, vy, vw, vh

    def _send_inputs(self, inputs: list[INPUT]) -> None:
        if os.name != "nt" or not inputs:
            return
        arr = (INPUT * len(inputs))(*inputs)
        ctypes.windll.user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))

    def _make_mouse(self, dx: int, dy: int, flags: int, mouse_data: int = 0) -> INPUT:
        inp = INPUT()
        inp.type = INPUT_MOUSE
        inp.union.mi = MOUSEINPUT(
            dx=dx,
            dy=dy,
            mouseData=mouse_data & 0xFFFFFFFF,
            dwFlags=flags,
            time=0,
            dwExtraInfo=0,
        )
        return inp

    def _make_vk(self, vk: int, key_up: bool = False) -> INPUT:
        flags = KEYEVENTF_KEYUP if key_up else 0
        if vk in (0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B):
            flags |= KEYEVENTF_EXTENDEDKEY
        inp = INPUT()
        inp.type = INPUT_KEYBOARD
        inp.union.ki = KEYBDINPUT(
            wVk=vk,
            wScan=0,
            dwFlags=flags,
            time=0,
            dwExtraInfo=0,
        )
        return inp

    def _make_unicode(self, ch: str, key_up: bool = False) -> INPUT:
        inp = INPUT()
        inp.type = INPUT_KEYBOARD
        inp.union.ki = KEYBDINPUT(
            wVk=0,
            wScan=ord(ch),
            dwFlags=KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if key_up else 0),
            time=0,
            dwExtraInfo=0,
        )
        return inp

    def _send_vk_combo(self, vks: list[int]) -> None:
        if not vks:
            return
        cmds = [self._make_vk(vk, False) for vk in vks]
        cmds.extend(self._make_vk(vk, True) for vk in reversed(vks))
        self._send_inputs(cmds)

    def handle_event(self, event: dict[str, Any], capture_rect: CaptureRect | None) -> None:
        """Process a touch, trackpad, desktop mouse, or keyboard JSON command."""
        kind = str(event.get("action", ""))

        # Relative trackpad & cursor-in-place actions do not require capture_rect.
        if kind == "rel_move":
            dx = int(round(float(event.get("dx", 0))))
            dy = int(round(float(event.get("dy", 0))))
            if dx != 0 or dy != 0:
                self._send_inputs([self._make_mouse(dx, dy, MOUSEEVENTF_MOVE)])
            return

        if kind == "rel_scroll":
            dy = int(round(float(event.get("dy", 0))))
            dx = int(round(float(event.get("dx", 0))))
            cmds: list[INPUT] = []
            if dy != 0:
                cmds.append(self._make_mouse(0, 0, MOUSEEVENTF_WHEEL, dy))
            if dx != 0:
                cmds.append(self._make_mouse(0, 0, MOUSEEVENTF_HWHEEL, dx))
            self._send_inputs(cmds)
            return

        if kind == "here_click":
            btn = str(event.get("button", "left"))
            if btn == "right":
                self._send_inputs([
                    self._make_mouse(0, 0, MOUSEEVENTF_RIGHTDOWN),
                    self._make_mouse(0, 0, MOUSEEVENTF_RIGHTUP),
                ])
            elif btn == "middle":
                self._send_inputs([
                    self._make_mouse(0, 0, MOUSEEVENTF_MIDDLEDOWN),
                    self._make_mouse(0, 0, MOUSEEVENTF_MIDDLEUP),
                ])
            elif btn == "dbl":
                self._send_inputs([
                    self._make_mouse(0, 0, MOUSEEVENTF_LEFTDOWN),
                    self._make_mouse(0, 0, MOUSEEVENTF_LEFTUP),
                    self._make_mouse(0, 0, MOUSEEVENTF_LEFTDOWN),
                    self._make_mouse(0, 0, MOUSEEVENTF_LEFTUP),
                ])
            elif btn == "down":
                self._send_inputs([self._make_mouse(0, 0, MOUSEEVENTF_LEFTDOWN)])
            elif btn == "up":
                self._send_inputs([self._make_mouse(0, 0, MOUSEEVENTF_LEFTUP)])
            else:
                self._send_inputs([
                    self._make_mouse(0, 0, MOUSEEVENTF_LEFTDOWN),
                    self._make_mouse(0, 0, MOUSEEVENTF_LEFTUP),
                ])
            return

        if kind == "text":
            text = str(event.get("text", ""))
            cmds = []
            for ch in text:
                if ch == "\n":
                    vk = SPECIAL_VK_MAP["Enter"]
                    cmds.extend([self._make_vk(vk, False), self._make_vk(vk, True)])
                else:
                    cmds.extend([self._make_unicode(ch, False), self._make_unicode(ch, True)])
            if cmds:
                self._send_inputs(cmds)
            return

        if kind in ("key", "keydown", "keyup"):
            key_name = str(event.get("key", ""))
            modifiers = event.get("modifiers") or []
            mod_vks = [
                MODIFIER_VK_MAP[str(m).lower()]
                for m in modifiers
                if str(m).lower() in MODIFIER_VK_MAP
            ]
            vk = resolve_virtual_key(key_name)
            if vk is not None:
                if kind == "keydown":
                    self._send_inputs([self._make_vk(vk, False)])
                elif kind == "keyup":
                    self._send_inputs([self._make_vk(vk, True)])
                else:
                    self._send_vk_combo([*mod_vks, vk])
            elif len(key_name) == 1 and kind == "key" and not mod_vks:
                self._send_inputs([self._make_unicode(key_name, False), self._make_unicode(key_name, True)])
            return

        if kind == "shortcut":
            combo = str(event.get("combo", ""))
            vks = HOTKEY_COMBOS.get(combo)
            if vks:
                self._send_vk_combo(vks)
            return

        if capture_rect is None:
            return

        if kind in (
            "move",
            "down",
            "up",
            "rightdown",
            "rightup",
            "middledown",
            "middleup",
            "click",
            "dblclick",
            "rightclick",
            "middleclick",
            "scroll",
        ):
            nx = float(event.get("x", 0.5))
            ny = float(event.get("y", 0.5))
            abs_x, abs_y = map_normalized_to_virtual_desktop(
                nx, ny, capture_rect, self._get_virtual_bounds()
            )
            base_move = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK

            simple_map = {
                "move": [base_move],
                "down": [base_move, base_move | MOUSEEVENTF_LEFTDOWN],
                "up": [base_move, base_move | MOUSEEVENTF_LEFTUP],
                "rightdown": [base_move, base_move | MOUSEEVENTF_RIGHTDOWN],
                "rightup": [base_move, base_move | MOUSEEVENTF_RIGHTUP],
                "middledown": [base_move, base_move | MOUSEEVENTF_MIDDLEDOWN],
                "middleup": [base_move, base_move | MOUSEEVENTF_MIDDLEUP],
                "click": [base_move, base_move | MOUSEEVENTF_LEFTDOWN, base_move | MOUSEEVENTF_LEFTUP],
                "dblclick": [
                    base_move,
                    base_move | MOUSEEVENTF_LEFTDOWN,
                    base_move | MOUSEEVENTF_LEFTUP,
                    base_move | MOUSEEVENTF_LEFTDOWN,
                    base_move | MOUSEEVENTF_LEFTUP,
                ],
                "rightclick": [base_move, base_move | MOUSEEVENTF_RIGHTDOWN, base_move | MOUSEEVENTF_RIGHTUP],
                "middleclick": [base_move, base_move | MOUSEEVENTF_MIDDLEDOWN, base_move | MOUSEEVENTF_MIDDLEUP],
            }

            if kind in simple_map:
                self._send_inputs([self._make_mouse(abs_x, abs_y, flags) for flags in simple_map[kind]])
            elif kind == "scroll":
                dy = int(round(float(event.get("dy", 0))))
                dx = int(round(float(event.get("dx", 0))))
                cmds = [self._make_mouse(abs_x, abs_y, base_move)]
                if dy != 0:
                    cmds.append(self._make_mouse(abs_x, abs_y, MOUSEEVENTF_WHEEL, dy))
                if dx != 0:
                    cmds.append(self._make_mouse(abs_x, abs_y, MOUSEEVENTF_HWHEEL, dx))
                self._send_inputs(cmds)
