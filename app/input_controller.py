"""Windows touch-to-mouse and keyboard input injection via SendInput."""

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
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000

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
    "Escape": 0x1B,
    "Space": 0x20,
    "PageUp": 0x21,
    "PageDown": 0x22,
    "End": 0x23,
    "Home": 0x24,
    "ArrowLeft": 0x25,
    "ArrowUp": 0x26,
    "ArrowRight": 0x27,
    "ArrowDown": 0x28,
    "Delete": 0x2E,
    "Control": 0x11,
    "Alt": 0x12,
    "LWin": 0x5B,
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


def map_normalized_to_virtual_desktop(
    nx: float,
    ny: float,
    capture_rect: CaptureRect,
    virtual_bounds: tuple[int, int, int, int],
) -> tuple[int, int]:
    """Map normalized [0, 1] tablet coordinates to Windows [0, 65535] VIRTUALDESK units."""
    cx = max(0.0, min(1.0, float(nx)))
    cy = max(0.0, min(1.0, float(ny)))

    pixel_x = capture_rect.left + cx * max(0, capture_rect.width - 1)
    pixel_y = capture_rect.top + cy * max(0, capture_rect.height - 1)

    vx, vy, vw, vh = virtual_bounds
    abs_x = int(round((pixel_x - vx) * 65535.0 / max(1, vw - 1)))
    abs_y = int(round((pixel_y - vy) * 65535.0 / max(1, vh - 1)))

    return max(0, min(65535, abs_x)), max(0, min(65535, abs_y))


class InputController:
    """Injects mouse and keyboard events into Windows for the captured display region."""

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
        inp = INPUT()
        inp.type = INPUT_KEYBOARD
        inp.union.ki = KEYBDINPUT(
            wVk=vk,
            wScan=0,
            dwFlags=KEYEVENTF_KEYUP if key_up else 0,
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

    def handle_event(self, event: dict[str, Any], capture_rect: CaptureRect | None) -> None:
        """Process a touch/mouse/keyboard JSON command from the tablet client."""
        if capture_rect is None:
            return

        kind = str(event.get("action", ""))
        if kind in ("move", "down", "up", "click", "dblclick", "rightclick", "scroll"):
            nx = float(event.get("x", 0.5))
            ny = float(event.get("y", 0.5))
            abs_x, abs_y = map_normalized_to_virtual_desktop(
                nx, ny, capture_rect, self._get_virtual_bounds()
            )
            base_move = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK

            if kind == "move":
                self._send_inputs([self._make_mouse(abs_x, abs_y, base_move)])
            elif kind == "down":
                self._send_inputs([
                    self._make_mouse(abs_x, abs_y, base_move),
                    self._make_mouse(abs_x, abs_y, base_move | MOUSEEVENTF_LEFTDOWN),
                ])
            elif kind == "up":
                self._send_inputs([
                    self._make_mouse(abs_x, abs_y, base_move),
                    self._make_mouse(abs_x, abs_y, base_move | MOUSEEVENTF_LEFTUP),
                ])
            elif kind == "click":
                self._send_inputs([
                    self._make_mouse(abs_x, abs_y, base_move),
                    self._make_mouse(abs_x, abs_y, base_move | MOUSEEVENTF_LEFTDOWN),
                    self._make_mouse(abs_x, abs_y, base_move | MOUSEEVENTF_LEFTUP),
                ])
            elif kind == "dblclick":
                self._send_inputs([
                    self._make_mouse(abs_x, abs_y, base_move),
                    self._make_mouse(abs_x, abs_y, base_move | MOUSEEVENTF_LEFTDOWN),
                    self._make_mouse(abs_x, abs_y, base_move | MOUSEEVENTF_LEFTUP),
                    self._make_mouse(abs_x, abs_y, base_move | MOUSEEVENTF_LEFTDOWN),
                    self._make_mouse(abs_x, abs_y, base_move | MOUSEEVENTF_LEFTUP),
                ])
            elif kind == "rightclick":
                self._send_inputs([
                    self._make_mouse(abs_x, abs_y, base_move),
                    self._make_mouse(abs_x, abs_y, base_move | MOUSEEVENTF_RIGHTDOWN),
                    self._make_mouse(abs_x, abs_y, base_move | MOUSEEVENTF_RIGHTUP),
                ])
            elif kind == "scroll":
                dy = int(event.get("dy", 0))
                dx = int(event.get("dx", 0))
                cmds: list[INPUT] = [self._make_mouse(abs_x, abs_y, base_move)]
                if dy != 0:
                    cmds.append(self._make_mouse(abs_x, abs_y, MOUSEEVENTF_WHEEL, dy))
                if dx != 0:
                    cmds.append(self._make_mouse(abs_x, abs_y, MOUSEEVENTF_HWHEEL, dx))
                self._send_inputs(cmds)
            return

        if kind == "text":
            text = str(event.get("text", ""))
            cmds: list[INPUT] = []
            for ch in text:
                if ch == "\n":
                    vk = SPECIAL_VK_MAP["Enter"]
                    cmds.extend([self._make_vk(vk, False), self._make_vk(vk, True)])
                else:
                    cmds.extend([self._make_unicode(ch, False), self._make_unicode(ch, True)])
            if cmds:
                self._send_inputs(cmds)
            return

        if kind == "key":
            key_name = str(event.get("key", ""))
            vk = SPECIAL_VK_MAP.get(key_name)
            if vk is not None:
                self._send_inputs([self._make_vk(vk, False), self._make_vk(vk, True)])
            return

        if kind == "shortcut":
            combo = str(event.get("combo", ""))
            if combo == "alt_tab":
                self._send_inputs([
                    self._make_vk(SPECIAL_VK_MAP["Alt"], False),
                    self._make_vk(SPECIAL_VK_MAP["Tab"], False),
                    self._make_vk(SPECIAL_VK_MAP["Tab"], True),
                    self._make_vk(SPECIAL_VK_MAP["Alt"], True),
                ])
            elif combo == "win_d":
                self._send_inputs([
                    self._make_vk(SPECIAL_VK_MAP["LWin"], False),
                    self._make_vk(0x44, False),  # 'D'
                    self._make_vk(0x44, True),
                    self._make_vk(SPECIAL_VK_MAP["LWin"], True),
                ])
