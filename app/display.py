"""Windows monitor enumeration, virtual display status, telemetry, and high-speed screen capture."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import io
import os
import subprocess
import time
from dataclasses import asdict, dataclass
from typing import Any

import mss
import numpy as np
from PIL import Image, ImageDraw

try:
    import simplejpeg  # type: ignore[import-untyped]
except ImportError:
    simplejpeg = None

from app.config import AppConfig

# Precomputed 16x11 pointer bitmap: 0=transparent, 1=white fill, 2=black border
_CURSOR_ROWS = (
    "20000000000",
    "22000000000",
    "21200000000",
    "21120000000",
    "21112000000",
    "21111200000",
    "21111120000",
    "21111112000",
    "21111111200",
    "21111122220",
    "21121120000",
    "21202112000",
    "22002112000",
    "00000211200",
    "00000211200",
    "00000022000",
)
_CURSOR_MASK = np.array([[int(ch) for ch in row] for row in _CURSOR_ROWS], dtype=np.uint8)
_CURSOR_WHITE = _CURSOR_MASK == 1
_CURSOR_BLACK = _CURSOR_MASK == 2

_VDD_CACHE: dict[str, Any] = {"ts": 0.0, "val": None}


def enable_per_monitor_dpi_awareness() -> None:
    """Ensure screen coordinates and capture dimensions use physical pixels."""
    if os.name != "nt":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


@dataclass
class MonitorInfo:
    """Normalized monitor metadata."""

    id: int
    name: str
    left: int
    top: int
    width: int
    height: int
    is_primary: bool
    is_virtual: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CaptureRect:
    """Exact screen rectangle currently being captured."""

    monitor_id: int
    left: int
    top: int
    width: int
    height: int
    label: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def compute_capture_rect(monitor: MonitorInfo, region_mode: str) -> CaptureRect:
    """Compute the pixel rectangle for full, left_half, or right_half region modes."""
    if region_mode == "left_half":
        half_w = max(2, monitor.width // 2)
        return CaptureRect(
            monitor_id=monitor.id,
            left=monitor.left,
            top=monitor.top,
            width=half_w,
            height=monitor.height,
            label=f"{monitor.name} (Left Half)",
        )
    if region_mode == "right_half":
        half_w = max(2, monitor.width // 2)
        return CaptureRect(
            monitor_id=monitor.id,
            left=monitor.left + (monitor.width - half_w),
            top=monitor.top,
            width=half_w,
            height=monitor.height,
            label=f"{monitor.name} (Right Half)",
        )
    return CaptureRect(
        monitor_id=monitor.id,
        left=monitor.left,
        top=monitor.top,
        width=monitor.width,
        height=monitor.height,
        label=monitor.name,
    )


def _get_windows_display_names() -> dict[tuple[int, int], tuple[str, bool]]:
    """Map monitor (left, top) -> (friendly device string, is_virtual) via Win32 API."""
    if os.name != "nt":
        return {}
    result: dict[tuple[int, int], tuple[str, bool]] = {}
    try:
        user32 = ctypes.windll.user32

        class MONITORINFOEXW(ctypes.Structure):
            _fields_ = [
                ("cbSize", ctypes.wintypes.DWORD),
                ("rcMonitor", ctypes.wintypes.RECT),
                ("rcWork", ctypes.wintypes.RECT),
                ("dwFlags", ctypes.wintypes.DWORD),
                ("szDevice", ctypes.c_wchar * 32),
            ]

        class DISPLAY_DEVICEW(ctypes.Structure):
            _fields_ = [
                ("cb", ctypes.wintypes.DWORD),
                ("DeviceName", ctypes.c_wchar * 32),
                ("DeviceString", ctypes.c_wchar * 128),
                ("StateFlags", ctypes.wintypes.DWORD),
                ("DeviceID", ctypes.c_wchar * 128),
                ("DeviceKey", ctypes.c_wchar * 128),
            ]

        MonitorEnumProc = ctypes.WINFUNCTYPE(
            ctypes.c_int,
            ctypes.wintypes.HMONITOR,
            ctypes.wintypes.HDC,
            ctypes.POINTER(ctypes.wintypes.RECT),
            ctypes.wintypes.LPARAM,
        )

        def _callback(hmon, hdc, lprect, lparam):  # type: ignore[no-untyped-def]
            info = MONITORINFOEXW()
            info.cbSize = ctypes.sizeof(MONITORINFOEXW)
            if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                dev = DISPLAY_DEVICEW()
                dev.cb = ctypes.sizeof(DISPLAY_DEVICEW)
                desc = info.szDevice
                is_virt = False
                if user32.EnumDisplayDevicesW(info.szDevice, 0, ctypes.byref(dev), 0):
                    desc = dev.DeviceString or info.szDevice
                idx = 0
                ad = DISPLAY_DEVICEW()
                ad.cb = ctypes.sizeof(DISPLAY_DEVICEW)
                while user32.EnumDisplayDevicesW(None, idx, ctypes.byref(ad), 0):
                    if ad.DeviceName == info.szDevice:
                        adapter_str = ad.DeviceString or ""
                        lower = adapter_str.lower()
                        if any(k in lower for k in ("virtual", "idd", "usbmmidd", "parsec", "indirect")):
                            is_virt = True
                        if adapter_str:
                            desc = f"{desc} ({adapter_str})" if desc != adapter_str else adapter_str
                        break
                    idx += 1
                    ad.cb = ctypes.sizeof(DISPLAY_DEVICEW)

                key = (int(info.rcMonitor.left), int(info.rcMonitor.top))
                result[key] = (desc, is_virt)
            return 1

        cb = MonitorEnumProc(_callback)
        user32.EnumDisplayMonitors(None, None, cb, 0)
    except Exception:
        pass
    return result


def _create_mss() -> Any:
    """Instantiate MSS using the modern mss.MSS API with fallback."""
    cls = getattr(mss, "MSS", None) or mss.mss
    return cls()


def list_monitors() -> list[MonitorInfo]:
    """Enumerate active Windows monitors using mss."""
    enable_per_monitor_dpi_awareness()
    win_names = _get_windows_display_names()
    monitors: list[MonitorInfo] = []
    with _create_mss() as sct:
        for idx, mon in enumerate(sct.monitors[1:], start=1):
            left = int(mon["left"])
            top = int(mon["top"])
            width = int(mon["width"])
            height = int(mon["height"])
            is_primary = left == 0 and top == 0
            extra = win_names.get((left, top))
            if extra:
                friendly, is_virtual = extra
                name = f"Display {idx}: {friendly}"
            else:
                is_virtual = False
                tag = "Primary" if is_primary else "Secondary"
                name = f"Display {idx} ({tag} {width}x{height})"
            monitors.append(
                MonitorInfo(
                    id=idx,
                    name=name,
                    left=left,
                    top=top,
                    width=width,
                    height=height,
                    is_primary=is_primary,
                    is_virtual=is_virtual,
                )
            )
    return monitors


def select_monitor(monitors: list[MonitorInfo], configured_index: int) -> MonitorInfo:
    """Resolve the monitor to capture (0 = auto-pick secondary if >=2 monitors)."""
    if not monitors:
        raise RuntimeError("No active monitors detected")
    if configured_index == 0:
        if len(monitors) >= 2:
            for mon in monitors:
                if mon.is_virtual:
                    return mon
            for mon in monitors:
                if not mon.is_primary:
                    return mon
            return monitors[1]
        return monitors[0]

    for mon in monitors:
        if mon.id == configured_index:
            return mon
    return monitors[0]


def detect_virtual_display_driver(force_refresh: bool = False) -> dict[str, Any]:
    """Check if a Windows Virtual Display Driver (IddCx / VDD / usbmmidd) is installed (cached)."""
    now = time.monotonic()
    if not force_refresh and _VDD_CACHE["val"] is not None and (now - _VDD_CACHE["ts"]) < 15.0:
        return _VDD_CACHE["val"]

    res: dict[str, Any] = {"installed": False, "driver_name": None, "status": None}
    if os.name == "nt":
        try:
            proc = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    (
                        "Get-PnpDevice -Class Display -ErrorAction SilentlyContinue | "
                        "Select-Object -Property FriendlyName, Status | ConvertTo-Json -Compress"
                    ),
                ],
                capture_output=True,
                text=True,
                timeout=4,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            raw = (proc.stdout or "").strip()
            if raw:
                import json

                parsed = json.loads(raw)
                items = parsed if isinstance(parsed, list) else [parsed]
                for item in items:
                    fname = str(item.get("FriendlyName", ""))
                    lower = fname.lower()
                    if any(tok in lower for tok in ("virtual display", "idd", "usbmmidd", "parsec", "mikethetech")):
                        res = {
                            "installed": True,
                            "driver_name": fname,
                            "status": item.get("Status", "Unknown"),
                        }
                        break
        except Exception:
            pass

    _VDD_CACHE["ts"] = now
    _VDD_CACHE["val"] = res
    return res


def get_system_telemetry() -> dict[str, Any]:
    """Return lightweight Windows host battery and RAM telemetry via ctypes."""
    info: dict[str, Any] = {
        "battery_percent": None,
        "ac_plugged": None,
        "ram_percent": None,
        "ram_used_gb": None,
        "ram_total_gb": None,
    }
    if os.name != "nt":
        return info

    try:
        class SYSTEM_POWER_STATUS(ctypes.Structure):
            _fields_ = [
                ("ACLineStatus", ctypes.c_ubyte),
                ("BatteryFlag", ctypes.c_ubyte),
                ("BatteryLifePercent", ctypes.c_ubyte),
                ("SystemStatusFlag", ctypes.c_ubyte),
                ("BatteryLifeTime", ctypes.c_ulong),
                ("BatteryFullLifeTime", ctypes.c_ulong),
            ]

        sps = SYSTEM_POWER_STATUS()
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(sps)):
            if sps.BatteryLifePercent <= 100:
                info["battery_percent"] = int(sps.BatteryLifePercent)
            if sps.ACLineStatus in (0, 1):
                info["ac_plugged"] = sps.ACLineStatus == 1
    except Exception:
        pass

    try:
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        mem = MEMORYSTATUSEX()
        mem.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
            total_gb = mem.ullTotalPhys / (1024**3)
            used_gb = (mem.ullTotalPhys - mem.ullAvailPhys) / (1024**3)
            info["ram_percent"] = int(mem.dwMemoryLoad)
            info["ram_total_gb"] = round(total_gb, 1)
            info["ram_used_gb"] = round(used_gb, 1)
    except Exception:
        pass

    return info


def get_cursor_position() -> tuple[int, int] | None:
    """Return current Windows cursor (x, y) in physical virtual-screen coordinates."""
    if os.name != "nt":
        return None
    try:
        pt = ctypes.wintypes.POINT()
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
            return int(pt.x), int(pt.y)
    except Exception:
        pass
    return None


def draw_cursor_overlay(
    image: Image.Image,
    cursor_pos: tuple[int, int] | None,
    capture_rect: CaptureRect,
) -> None:
    """Draw a high-contrast pointer onto a PIL image when cursor is inside capture_rect."""
    if cursor_pos is None:
        return
    cx, cy = cursor_pos
    rel_x = cx - capture_rect.left
    rel_y = cy - capture_rect.top
    if not (0 <= rel_x < capture_rect.width and 0 <= rel_y < capture_rect.height):
        return

    scale_x = image.width / max(1, capture_rect.width)
    scale_y = image.height / max(1, capture_rect.height)
    px = int(rel_x * scale_x)
    py = int(rel_y * scale_y)

    draw = ImageDraw.Draw(image)
    arrow = [
        (px, py),
        (px, py + 18),
        (px + 5, py + 14),
        (px + 9, py + 21),
        (px + 12, py + 19),
        (px + 8, py + 12),
        (px + 14, py + 12),
    ]
    draw.polygon(arrow, fill="#ffffff", outline="#000000")


def _draw_cursor_on_array(
    arr: np.ndarray,
    cursor_pos: tuple[int, int] | None,
    capture_rect: CaptureRect,
) -> None:
    """Draw crisp pointer directly onto an RGB/BGRA numpy buffer in ~20 microseconds."""
    if cursor_pos is None:
        return
    cx, cy = cursor_pos
    rel_x = cx - capture_rect.left
    rel_y = cy - capture_rect.top
    if not (0 <= rel_x < capture_rect.width and 0 <= rel_y < capture_rect.height):
        return

    h, w, c = arr.shape
    px = int(rel_x * (w / max(1, capture_rect.width)))
    py = int(rel_y * (h / max(1, capture_rect.height)))
    if px >= w or py >= h or px < 0 or py < 0:
        return

    mh, mw = _CURSOR_MASK.shape
    dy = min(mh, h - py)
    dx = min(mw, w - px)
    if dy <= 0 or dx <= 0:
        return

    roi = arr[py : py + dy, px : px + dx]
    w_mask = _CURSOR_WHITE[:dy, :dx]
    b_mask = _CURSOR_BLACK[:dy, :dx]
    if c == 4:
        roi[w_mask] = (255, 255, 255, 255)
        roi[b_mask] = (0, 0, 0, 255)
    else:
        roi[w_mask] = (255, 255, 255)
        roi[b_mask] = (0, 0, 0)


def _encode_array_jpeg(arr: np.ndarray, quality: int, colorspace: str) -> bytes:
    """Encode RGB or BGRA numpy array using SIMD simplejpeg when available, else Pillow."""
    if simplejpeg is not None:
        return simplejpeg.encode_jpeg(
            arr,
            quality=quality,
            colorspace=colorspace,
            colorsubsampling="420",
            fastdct=True,
        )
    if colorspace == "BGRA":
        img = Image.fromarray(arr[:, :, 2::-1], mode="RGB")
    else:
        img = Image.fromarray(arr, mode="RGB")
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=False)
    return buf.getvalue()


class ScreenCapturer:
    """Thread-safe, zero-lag screen capturer using SIMD JPEG and frame-diff skipping."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self._sct: Any | None = None
        self._last_capture_rect: CaptureRect | None = None
        self._last_encode_ms: float = 0.0
        self._last_error: str | None = None
        self._cached_monitors: list[MonitorInfo] = []
        self._monitors_cached_at: float = 0.0
        self._last_sample: np.ndarray | None = None
        self._last_state_key: tuple[Any, ...] | None = None
        self._last_sent_ts: float = 0.0
        self._force_keyframe: bool = True

    def request_keyframe(self) -> None:
        """Force the next capture call to emit a fresh JPEG frame."""
        self._force_keyframe = True

    def get_active_capture_rect(self, force_refresh: bool = False) -> CaptureRect:
        """Resolve the current CaptureRect from active monitors and config."""
        now = time.monotonic()
        if force_refresh or not self._cached_monitors or (now - self._monitors_cached_at) > 2.0:
            self._cached_monitors = list_monitors()
            self._monitors_cached_at = now
        monitor = select_monitor(self._cached_monitors, self.config.monitor_index)
        rect = compute_capture_rect(monitor, self.config.region_mode)
        self._last_capture_rect = rect
        return rect

    @property
    def last_capture_rect(self) -> CaptureRect | None:
        return self._last_capture_rect

    @property
    def last_encode_ms(self) -> float:
        return self._last_encode_ms

    @property
    def last_error(self) -> str | None:
        return self._last_error

    def encode_pil_frame(self, img: Image.Image, rect: CaptureRect) -> bytes:
        """Resize, optionally overlay cursor, and encode a PIL RGB image to JPEG bytes."""
        max_w = self.config.max_width
        if max_w > 0 and img.width > max_w:
            new_h = max(2, int(img.height * (max_w / img.width)))
            img = img.resize((max_w, new_h), Image.Resampling.BILINEAR)

        if self.config.show_cursor:
            draw_cursor_overlay(img, get_cursor_position(), rect)

        arr = np.asarray(img, dtype=np.uint8)
        return _encode_array_jpeg(arr, self.config.jpeg_quality, "RGB")

    def _build_paused_frame(self, rect: CaptureRect, reason: str) -> bytes:
        """Generate a lightweight status JPEG when Windows blocks BitBlt (e.g., lock screen/UAC)."""
        width = min(960, max(480, rect.width))
        height = max(270, int(width * (rect.height / max(1, rect.width))))
        img = Image.new("RGB", (width, height), color=(15, 23, 42))
        draw = ImageDraw.Draw(img)
        draw.rectangle([(24, 24), (width - 24, height - 24)], outline=(59, 130, 246), width=2)
        draw.text((48, height // 2 - 22), "Display Capture Paused", fill=(248, 250, 252))
        draw.text(
            (48, height // 2 + 8),
            f"Unlock Windows or dismiss UAC prompt to resume ({reason[:64]})",
            fill=(148, 163, 184),
        )
        return _encode_array_jpeg(np.asarray(img, dtype=np.uint8), 70, "RGB")

    def capture_jpeg_frame(self, skip_unchanged: bool = False) -> tuple[bytes | None, CaptureRect]:
        """Capture one frame and encode it to JPEG bytes (or None if unchanged when skip_unchanged=True)."""
        t0 = time.perf_counter()
        if self._sct is None:
            enable_per_monitor_dpi_awareness()
            self._sct = _create_mss()

        rect = self.get_active_capture_rect()
        bbox = {
            "left": rect.left,
            "top": rect.top,
            "width": rect.width,
            "height": rect.height,
        }
        cursor_pos = get_cursor_position() if self.config.show_cursor else None
        now = time.monotonic()

        try:
            shot = self._sct.grab(bbox)
            raw_bgra = np.frombuffer(shot.bgra, dtype=np.uint8).reshape(shot.height, shot.width, 4)

            state_key = (
                rect.left,
                rect.top,
                rect.width,
                rect.height,
                cursor_pos,
                self.config.max_width,
                self.config.jpeg_quality,
            )
            sample = raw_bgra[::12, ::12, :3]

            if (
                skip_unchanged
                and not self._force_keyframe
                and self._last_sample is not None
                and self._last_state_key == state_key
                and self._last_sample.shape == sample.shape
                and (now - self._last_sent_ts) < 2.5
                and np.array_equal(self._last_sample, sample)
            ):
                self._last_error = None
                return None, rect

            self._last_sample = sample.copy()
            self._last_state_key = state_key
            self._last_sent_ts = now
            self._force_keyframe = False

            max_w = self.config.max_width
            if max_w > 0 and shot.width > max_w:
                new_h = max(2, int(shot.height * (max_w / shot.width)))
                # Fast Pillow resize from BGRX raw view, then SIMD RGB encode.
                img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
                img = img.resize((max_w, new_h), Image.Resampling.BILINEAR)
                arr_rgb = np.array(img, dtype=np.uint8, copy=True)
                if self.config.show_cursor:
                    _draw_cursor_on_array(arr_rgb, cursor_pos, rect)
                jpeg_bytes = _encode_array_jpeg(arr_rgb, self.config.jpeg_quality, "RGB")
            else:
                arr_bgra = raw_bgra.copy() if self.config.show_cursor else raw_bgra
                if self.config.show_cursor:
                    _draw_cursor_on_array(arr_bgra, cursor_pos, rect)
                jpeg_bytes = _encode_array_jpeg(arr_bgra, self.config.jpeg_quality, "BGRA")

            self._last_error = None
        except Exception as exc:
            self._last_error = str(exc)
            if skip_unchanged and not self._force_keyframe and (now - self._last_sent_ts) < 1.0:
                return None, rect
            self._last_sent_ts = now
            self._force_keyframe = False
            jpeg_bytes = self._build_paused_frame(rect, self._last_error)

        self._last_encode_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return jpeg_bytes, rect

    def close(self) -> None:
        """Release mss resources."""
        if self._sct is not None:
            try:
                self._sct.close()
            except Exception:
                pass
            self._sct = None
