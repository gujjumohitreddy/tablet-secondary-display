"""LAN IP discovery and QR code generation helpers."""

from __future__ import annotations

import io
import socket
import subprocess
import re
from typing import Any

import qrcode
import qrcode.image.svg


def _is_virtual_or_link_local(ip: str) -> bool:
    """Return True for link-local or common virtual/tunnel subnets."""
    return (
        ip.startswith("127.")
        or ip.startswith("169.254.")
        or ip.startswith("0.")
    )


def get_primary_lan_ip() -> str | None:
    """Determine the default outbound LAN IPv4 address via UDP socket routing."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # No packets are sent; OS routing table selects the preferred local interface.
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

    # Fallback: parse ipconfig on Windows in case hostname resolution omits Wi-Fi IP.
    if not candidates:
        try:
            out = subprocess.check_output(["ipconfig"], text=True, stderr=subprocess.DEVNULL, timeout=3)
            for match in re.findall(r"IPv4 Address[^\d]*(\d+\.\d+\.\d+\.\d+)", out):
                if not _is_virtual_or_link_local(match) and match not in candidates:
                    candidates.append(match)
        except (OSError, subprocess.SubprocessError):
            pass

    return candidates


def build_connection_urls(port: int) -> dict[str, Any]:
    """Return USB (ADB) and Wi-Fi URLs for connecting the tablet."""
    lan_ips = get_lan_ipv4_addresses()
    wifi_urls = [f"http://{ip}:{port}/tablet" for ip in lan_ips]
    return {
        "usb_url": f"http://127.0.0.1:{port}/tablet",
        "wifi_urls": wifi_urls,
        "primary_wifi_url": wifi_urls[0] if wifi_urls else None,
        "lan_ips": lan_ips,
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
