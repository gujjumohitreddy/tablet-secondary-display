"""Windows monitor enumeration, virtual display status, and screen capture."""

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
from PIL import Image, ImageDraw

from app.config import AppConfig


def enable_per_monitor_dpi_awareness() -> None:
    """Ensure screen coordinates and capture dimensions use physical pixels."""
    if os.name != "nt":
        return
    try:
        # PROCESS_PER_MONITOR_DPI_AWARE = 2
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


@dataclass
class MonitorInfo:
    """Normalized monitor metadata."""

    id: int  # 1-based mss monitor index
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
                    adapter_dev = DISPLAY_DEVICEW()
                    adapter_dev.cb = ctypes.sizeof(DISPLAY_DEVICEW)
                    # Check adapter string for virtual display indicators
                    user32.EnumDisplayDevicesW(None, 0, ctypes.byref(adapter_dev), 0)
                    desc = dev.DeviceString or info.szDevice
                # Check display adapter name by enumerating adapters matching szDevice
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
        # sct.monitors[0] is the bounding box of all monitors; 1..N are individual displays.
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
            # Prefer a virtual display or non-primary monitor.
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


def detect_virtual_display_driver() -> dict[str, Any]:
    """Check if a Windows Virtual Display Driver (IddCx / VDD / usbmmidd) is installed."""
    if os.name != "nt":
        return {"installed": False, "driver_name": None}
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
                    return {
                        "installed": True,
                        "driver_name": fname,
                        "status": item.get("Status", "Unknown"),
                    }
    except Exception:
        pass
    return {"installed": False, "driver_name": None, "status": None}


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
    """Draw a high-contrast pointer onto the captured image when cursor is inside capture_rect."""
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
    # Crisp arrow polygon with dark outline and white fill for visibility on any background.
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


class ScreenCapturer:
    """Thread-safe screen capturer that encodes resized JPEG frames."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self._sct: Any | None = None
        self._last_capture_rect: CaptureRect | None = None
        self._last_encode_ms: float = 0.0
        self._last_error: str | None = None
        self._cached_monitors: list[MonitorInfo] = []
        self._monitors_cached_at: float = 0.0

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

        buf = io.BytesIO()
        img.save(
            buf,
            format="JPEG",
            quality=self.config.jpeg_quality,
            optimize=False,
        )
        return buf.getvalue()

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
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=70)
        return buf.getvalue()

    def capture_jpeg_frame(self) -> tuple[bytes, CaptureRect]:
        """Capture one frame and encode it to JPEG bytes. Intended to run in a worker thread."""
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
        try:
            shot = self._sct.grab(bbox)
            img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
            jpeg_bytes = self.encode_pil_frame(img, rect)
            self._last_error = None
        except Exception as exc:
            self._last_error = str(exc)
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
