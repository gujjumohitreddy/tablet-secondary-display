"""ADB USB bridge for connecting Android tablets over USB cable."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


@dataclass
class AdbDevice:
    """Represents one device reported by `adb devices -l`."""

    serial: str
    state: str  # device | unauthorized | offline | etc.
    model: str = ""
    product: str = ""
    transport_id: str = ""
    reverse_active: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def find_adb_executable() -> str | None:
    """Locate `adb` on PATH or in standard Windows SDK / WinGet directories."""
    on_path = shutil.which("adb")
    if on_path:
        return on_path

    local_app_data = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        Path(local_app_data) / "Android" / "Sdk" / "platform-tools" / "adb.exe",
        Path(local_app_data)
        / "Microsoft"
        / "WinGet"
        / "Packages"
        / "Google.PlatformTools_Microsoft.Winget.Source_8wekyb3d8bbwe"
        / "platform-tools"
        / "adb.exe",
        Path("C:/platform-tools/adb.exe"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)

    # Search WinGet Packages folder in case package suffix differs.
    winget_dir = Path(local_app_data) / "Microsoft" / "WinGet" / "Packages"
    if winget_dir.is_dir():
        for match in winget_dir.glob("Google.PlatformTools*/platform-tools/adb.exe"):
            if match.is_file():
                return str(match)

    return None


def parse_adb_devices_output(raw: str) -> list[AdbDevice]:
    """Parse `adb devices -l` stdout into structured AdbDevice records."""
    devices: list[AdbDevice] = []
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("List of devices"):
            continue
        parts = stripped.split()
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        kv: dict[str, str] = {}
        for token in parts[2:]:
            if ":" in token:
                key, val = token.split(":", 1)
                kv[key] = val
        devices.append(
            AdbDevice(
                serial=serial,
                state=state,
                model=kv.get("model", "").replace("_", " "),
                product=kv.get("product", ""),
                transport_id=kv.get("transport_id", ""),
            )
        )
    return devices


class AdbBridge:
    """Manages ADB reverse port forwarding and tablet browser launching."""

    def __init__(self, port: int) -> None:
        self.port = port
        self._reversed_serials: set[str] = set()

    def _run_adb(self, args: list[str], timeout: float = 5.0) -> tuple[bool, str]:
        adb_path = find_adb_executable()
        if not adb_path:
            return False, "ADB executable not found"
        try:
            proc = subprocess.run(
                [adb_path, *args],
                capture_output=True,
                text=True,
                timeout=timeout,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            output = (proc.stdout or "").strip() or (proc.stderr or "").strip()
            return proc.returncode == 0, output
        except (OSError, subprocess.SubprocessError) as exc:
            return False, str(exc)

    def get_status(self) -> dict[str, Any]:
        """Return ADB availability and connected device list."""
        adb_path = find_adb_executable()
        if not adb_path:
            return {
                "adb_available": False,
                "adb_path": None,
                "devices": [],
                "error": "ADB not found. Install Android Platform Tools or use Wi-Fi mode.",
            }

        ok, output = self._run_adb(["devices", "-l"], timeout=5.0)
        if not ok:
            return {
                "adb_available": True,
                "adb_path": adb_path,
                "devices": [],
                "error": output,
            }

        devices = parse_adb_devices_output(output)
        for dev in devices:
            if dev.state == "device":
                dev.reverse_active = self._check_reverse_active(dev.serial)
                if dev.reverse_active:
                    self._reversed_serials.add(dev.serial)
                else:
                    self._reversed_serials.discard(dev.serial)

        return {
            "adb_available": True,
            "adb_path": adb_path,
            "devices": [d.to_dict() for d in devices],
            "error": None,
        }

    def _check_reverse_active(self, serial: str) -> bool:
        ok, output = self._run_adb(["-s", serial, "reverse", "--list"], timeout=3.0)
        if not ok:
            return False
        pattern = rf"\btcp:{self.port}\b"
        return bool(re.search(pattern, output))

    def setup_reverse(self, serial: str | None = None, launch_browser: bool = False) -> dict[str, Any]:
        """Enable `adb reverse tcp:<port> tcp:<port>` and optionally open the client URL."""
        status = self.get_status()
        if not status["adb_available"]:
            return {"ok": False, "message": status["error"], "results": []}

        ready_devices = [d for d in status["devices"] if d["state"] == "device"]
        if serial:
            ready_devices = [d for d in ready_devices if d["serial"] == serial]

        if not ready_devices:
            unauthorized = [d for d in status["devices"] if d["state"] == "unauthorized"]
            if unauthorized:
                return {
                    "ok": False,
                    "message": "Tablet connected via USB, but waiting for you to tap 'Allow USB debugging' on the tablet screen.",
                    "results": [],
                }
            return {
                "ok": False,
                "message": "No authorized USB tablet detected. Check USB cable and Developer Options > USB debugging.",
                "results": [],
            }

        results: list[dict[str, Any]] = []
        target_url = f"http://127.0.0.1:{self.port}/tablet"
        for dev in ready_devices:
            dev_serial = dev["serial"]
            ok, out = self._run_adb(
                ["-s", dev_serial, "reverse", f"tcp:{self.port}", f"tcp:{self.port}"]
            )
            entry: dict[str, Any] = {
                "serial": dev_serial,
                "model": dev["model"] or dev_serial,
                "reverse_ok": ok,
                "reverse_output": out,
                "launched": False,
            }
            if ok:
                self._reversed_serials.add(dev_serial)
                if launch_browser:
                    launch_ok, launch_out = self._run_adb(
                        [
                            "-s",
                            dev_serial,
                            "shell",
                            "am",
                            "start",
                            "-a",
                            "android.intent.action.VIEW",
                            "-d",
                            target_url,
                        ],
                        timeout=5.0,
                    )
                    entry["launched"] = launch_ok
                    entry["launch_output"] = launch_out
            results.append(entry)

        all_ok = all(r["reverse_ok"] for r in results)
        return {
            "ok": all_ok,
            "message": "USB bridge active! Open " + target_url + " on the tablet." if all_ok else "Failed to bridge one or more devices.",
            "url": target_url,
            "results": results,
        }

    def ensure_auto_reverse(self) -> list[dict[str, Any]]:
        """Automatically bridge any newly authorized USB device that isn't bridged yet."""
        status = self.get_status()
        if not status["adb_available"]:
            return []
        bridged: list[dict[str, Any]] = []
        for dev in status["devices"]:
            if dev["state"] == "device" and not dev["reverse_active"]:
                res = self.setup_reverse(serial=dev["serial"], launch_browser=False)
                bridged.append(res)
        return bridged
