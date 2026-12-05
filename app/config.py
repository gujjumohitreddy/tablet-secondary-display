"""Runtime configuration model for Tablet Display."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

VALID_REGION_MODES = ("full", "left_half", "right_half")


def clamp_int(value: Any, minimum: int, maximum: int, default: int) -> int:
    """Parse an integer and clamp it within [minimum, maximum]."""
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, parsed))


@dataclass
class AppConfig:
    """Mutable configuration shared between the capture loop and HTTP API."""

    port: int = 8765
    host: str = "0.0.0.0"
    monitor_index: int = 0  # 0 = auto-select secondary display when available
    region_mode: str = "full"  # full | left_half | right_half
    target_fps: int = 30
    jpeg_quality: int = 72
    max_width: int = 1280  # 0 = native resolution
    touch_enabled: bool = True
    show_cursor: bool = True
    auto_adb: bool = True
    auto_launch_adb: bool = True
    allow_client_control: bool = True

    def to_dict(self) -> dict[str, Any]:
        """Serialize config to a JSON-safe dictionary."""
        return asdict(self)

    def update_from_dict(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Validate and apply partial configuration updates."""
        if "monitor_index" in payload:
            self.monitor_index = clamp_int(payload["monitor_index"], 0, 16, self.monitor_index)
        if "region_mode" in payload and payload["region_mode"] in VALID_REGION_MODES:
            self.region_mode = str(payload["region_mode"])
        if "target_fps" in payload:
            self.target_fps = clamp_int(payload["target_fps"], 5, 60, self.target_fps)
        if "jpeg_quality" in payload:
            self.jpeg_quality = clamp_int(payload["jpeg_quality"], 20, 95, self.jpeg_quality)
        if "max_width" in payload:
            val = clamp_int(payload["max_width"], 0, 3840, self.max_width)
            self.max_width = 0 if val == 0 else max(480, val)
        if "touch_enabled" in payload:
            self.touch_enabled = bool(payload["touch_enabled"])
        if "show_cursor" in payload:
            self.show_cursor = bool(payload["show_cursor"])
        if "auto_adb" in payload:
            self.auto_adb = bool(payload["auto_adb"])
        if "auto_launch_adb" in payload:
            self.auto_launch_adb = bool(payload["auto_launch_adb"])
        if "allow_client_control" in payload:
            self.allow_client_control = bool(payload["allow_client_control"])
        return self.to_dict()
