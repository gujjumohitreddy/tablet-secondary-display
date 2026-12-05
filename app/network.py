"""LAN IP discovery, mDNS hostname, Bluetooth PAN, Wi-Fi SSID, firewall, and QR helpers."""

from __future__ import annotations

import io
import os
import re
import socket
import subprocess
import time
from typing import Any

import qrcode

_WIFI_CACHE: dict[str, Any] = {"ts": 0.0, "val": None}
_BT_CACHE: dict[str, Any] = {"ts": 0.0, "val": None}
_FW_CACHE: dict[str, Any] = {"ts": 0.0, "val": None}


def _is_virtual_or_link_local(ip: str) -> bool:
    """Return True for loopback or link-local addresses."""
    return ip.startswith("127.") or ip.startswith("169.254.") or ip.startswith("0.")


def get_primary_lan_ip() -> str | None:
    """Determine the default outbound LAN IPv4 address via UDP socket routing."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        if ip and not _is_virtual_or_link_local(ip):
            return ip
    except OSError:
        return None
    finally:
        sock.close()
    return None


def get_lan_ipv4_addresses() -> list[str]:
    """Return prioritized non-loopback IPv4 addresses on this machine."""
    candidates: list[str] = []
    primary = get_primary_lan_ip()
    if primary:
        candidates.append(primary)

    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = str(info[4][0])
            if not _is_virtual_or_link_local(ip) and ip not in candidates:
                candidates.append(ip)
    except OSError:
        pass

    if not candidates:
        try:
            out = subprocess.check_output(
                ["ipconfig"],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=3,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            for match in re.findall(r"IPv4 Address[^\d]*(\d+\.\d+\.\d+\.\d+)", out):
                if not _is_virtual_or_link_local(match) and match not in candidates:
                    candidates.append(match)
        except (OSError, subprocess.SubprocessError):
            pass

    return candidates


def get_mdns_hostname() -> str | None:
    """Return clean `<hostname>.local` name for same-Wi-Fi zero-IP discovery."""
    try:
        raw = socket.gethostname().strip()
        if raw:
            base = raw.split(".")[0]
            return f"{base}.local"
    except OSError:
        pass
    return None


def get_wifi_info(force_refresh: bool = False) -> dict[str, Any]:
    """Read connected Windows Wi-Fi SSID if available (cached for 15s)."""
    now = time.monotonic()
    if not force_refresh and _WIFI_CACHE["val"] is not None and (now - _WIFI_CACHE["ts"]) < 15.0:
        return _WIFI_CACHE["val"]

    res: dict[str, Any] = {"connected": False, "ssid": None}
    if os.name == "nt":
        try:
            out = subprocess.check_output(
                ["netsh", "wlan", "show", "interfaces"],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=3,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            state_match = re.search(r"^\s*State\s*:\s*(.+)$", out, re.MULTILINE)
            ssid_match = re.search(r"^\s*SSID\s*:\s*(.+)$", out, re.MULTILINE)
            state = state_match.group(1).strip().lower() if state_match else ""
            ssid = ssid_match.group(1).strip() if ssid_match else None
            res = {"connected": state == "connected", "ssid": ssid if state == "connected" else None}
        except Exception:
            pass

    _WIFI_CACHE["ts"] = now
    _WIFI_CACHE["val"] = res
    return res


def get_bluetooth_pan_info(force_refresh: bool = False) -> dict[str, Any]:
    """Detect Windows Bluetooth radio status and active Bluetooth PAN IPv4 address (cached 15s)."""
    now = time.monotonic()
    if not force_refresh and _BT_CACHE["val"] is not None and (now - _BT_CACHE["ts"]) < 15.0:
        return _BT_CACHE["val"]

    info: dict[str, Any] = {
        "radio_ready": False,
        "radio_name": None,
        "pan_ip": None,
        "pan_active": False,
    }
    if os.name != "nt":
        _BT_CACHE["ts"] = now
        _BT_CACHE["val"] = info
        return info

    try:
        out = subprocess.check_output(
            ["ipconfig"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=3,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        blocks = re.split(r"\r?\n(?=\S)", out)
        for block in blocks:
            first_line = block.splitlines()[0] if block else ""
            if "bluetooth" in first_line.lower():
                ip_match = re.search(r"IPv4 Address[^\d]*(\d+\.\d+\.\d+\.\d+)", block)
                if ip_match and not _is_virtual_or_link_local(ip_match.group(1)):
                    info["pan_ip"] = ip_match.group(1)
                    info["pan_active"] = True
                    break
    except Exception:
        pass

    try:
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                (
                    "Get-PnpDevice -Class Bluetooth -Status OK -ErrorAction SilentlyContinue | "
                    "Select-Object -First 3 -ExpandProperty FriendlyName"
                ),
            ],
            capture_output=True,
            text=True,
            timeout=3,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        names = [line.strip() for line in (proc.stdout or "").splitlines() if line.strip()]
        if names:
            info["radio_ready"] = True
            info["radio_name"] = names[0]
    except Exception:
        pass

    _BT_CACHE["ts"] = now
    _BT_CACHE["val"] = info
    return info


def check_firewall_rule(port: int, force_refresh: bool = False) -> dict[str, Any]:
    """Check whether Windows Firewall already has an inbound rule for OmniDisplay (cached 15s)."""
    if os.name != "nt":
        return {"allowed": True, "rule_name": None}

    now = time.monotonic()
    if not force_refresh and _FW_CACHE["val"] is not None and (now - _FW_CACHE["ts"]) < 15.0:
        return _FW_CACHE["val"]

    rule_name = f"OmniDisplay-TCP-{port}"
    res = {"allowed": False, "rule_name": rule_name}
    try:
        proc = subprocess.run(
            ["netsh", "advfirewall", "firewall", "show", "rule", f"name={rule_name}"],
            capture_output=True,
            text=True,
            timeout=3,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        res["allowed"] = proc.returncode == 0 and rule_name in (proc.stdout or "")
    except Exception:
        pass

    _FW_CACHE["ts"] = now
    _FW_CACHE["val"] = res
    return res


def allow_firewall_port(port: int) -> dict[str, Any]:
    """Create a Windows Firewall inbound rule for the given TCP port (elevates if needed)."""
    if os.name != "nt":
        return {"ok": True, "message": "Not needed on this OS."}

    rule_name = f"OmniDisplay-TCP-{port}"
    args = f'advfirewall firewall add rule name="{rule_name}" dir=in action=allow protocol=TCP localport={port}'
    try:
        proc = subprocess.run(
            ["netsh", *args.split()],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode == 0:
            check_firewall_rule(port, force_refresh=True)
            return {"ok": True, "message": f"Wi-Fi Firewall rule added for port {port}."}
    except Exception:
        pass

    # Request UAC elevation cleanly for netsh when running as standard user.
    try:
        ps_cmd = f"Start-Process netsh -ArgumentList '{args}' -Verb RunAs -Wait"
        elev = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=30,
        )
        status = check_firewall_rule(port, force_refresh=True)
        if status["allowed"] or elev.returncode == 0:
            return {"ok": True, "message": f"Wi-Fi Firewall rule enabled for port {port}."}
        return {"ok": False, "message": "Firewall prompt was cancelled or failed."}
    except Exception as exc:
        return {"ok": False, "message": str(exc)}


def build_connection_urls(port: int) -> dict[str, Any]:
    """Return USB (ADB), Wi-Fi, mDNS (.local), and Bluetooth PAN URLs."""
    lan_ips = get_lan_ipv4_addresses()
    wifi_urls = [f"http://{ip}:{port}/tablet" for ip in lan_ips]
    mdns_host = get_mdns_hostname()
    mdns_url = f"http://{mdns_host}:{port}/tablet" if mdns_host else None
    bt_info = get_bluetooth_pan_info()
    bt_url = f"http://{bt_info['pan_ip']}:{port}/tablet" if bt_info.get("pan_ip") else None

    return {
        "usb_url": f"http://127.0.0.1:{port}/tablet",
        "wifi_urls": wifi_urls,
        "primary_wifi_url": wifi_urls[0] if wifi_urls else None,
        "mdns_url": mdns_url,
        "lan_ips": lan_ips,
        "wifi": get_wifi_info(),
        "bluetooth": {**bt_info, "url": bt_url},
        "firewall": check_firewall_rule(port),
    }


def generate_qr_png_bytes(url: str) -> bytes:
    """Render a QR code as PNG bytes for the given URL."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#0f172a", back_color="#ffffff")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
