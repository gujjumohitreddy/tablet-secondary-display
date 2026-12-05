"""CLI entrypoint for Tablet Display host server."""

from __future__ import annotations

import argparse
import os
import threading
import time
import webbrowser

from aiohttp import web

from app.config import AppConfig
from app.display import enable_per_monitor_dpi_awareness
from app.network import build_connection_urls
from app.server import TabletDisplayApp


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Use your Android tablet as a secondary Windows display over USB (ADB) or Wi-Fi."
    )
    parser.add_argument("--port", type=int, default=8765, help="HTTP/WebSocket server port (default: 8765)")
    parser.add_argument("--monitor", type=int, default=0, help="Monitor index (0=auto secondary, 1=primary, 2=...)")
    parser.add_argument("--fps", type=int, default=30, help="Target frame rate (5-60, default: 30)")
    parser.add_argument("--quality", type=int, default=72, help="JPEG quality (20-95, default: 72)")
    parser.add_argument("--max-width", type=int, default=1280, help="Max stream width in px (0=native, default: 1280)")
    parser.add_argument("--no-browser", action="store_true", help="Do not open the laptop dashboard automatically")
    parser.add_argument("--no-auto-adb", action="store_true", help="Disable automatic USB ADB reverse bridging")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    enable_per_monitor_dpi_awareness()
    args = parse_args(argv)

    config = AppConfig(
        port=args.port,
        monitor_index=args.monitor,
        target_fps=args.fps,
        jpeg_quality=args.quality,
        max_width=args.max_width,
        auto_adb=not args.no_auto_adb,
    )

    urls = build_connection_urls(config.port)
    dashboard_url = f"http://127.0.0.1:{config.port}/"

    print("=" * 60)
    print("  Tablet Display Host")
    print("=" * 60)
    print(f"  Laptop Dashboard : {dashboard_url}")
    print(f"  Tablet USB URL   : {urls['usb_url']}  (via ADB reverse)")
    if urls["primary_wifi_url"]:
        print(f"  Tablet Wi-Fi URL : {urls['primary_wifi_url']}")
    else:
        print("  Tablet Wi-Fi URL : (No LAN IP detected; use USB cable)")
    print("=" * 60)

    if not args.no_browser and os.environ.get("TABLET_DISPLAY_NO_BROWSER") != "1":
        def _open_dash() -> None:
            time.sleep(0.8)
            webbrowser.open(dashboard_url)

        threading.Thread(target=_open_dash, daemon=True).start()

    app_instance = TabletDisplayApp(config)
    web_app = app_instance.create_web_app()
    web.run_app(web_app, host=config.host, port=config.port, print=None)


if __name__ == "__main__":
    main()
