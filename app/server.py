"""Async HTTP + WebSocket server for Tablet Display host and tablet client."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import socket
import subprocess
import time
from typing import Any

from aiohttp import WSMsgType, web

from app.adb_bridge import AdbBridge
from app.config import AppConfig
from app.display import (
    ScreenCapturer,
    detect_virtual_display_driver,
    get_system_telemetry,
    list_monitors,
)
from app.input_controller import InputController
from app.network import allow_firewall_port, build_connection_urls, generate_qr_png_bytes

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


@dataclass
class WsClientState:
    """Tracks per-device WebSocket stream flow control and metadata."""

    client_id: int
    remote: str
    user_agent: str
    device_type: str = "tablet"
    device_name: str = ""
    screen_size: str = ""
    connected_at: float = field(default_factory=time.time)
    last_frame_sent: float = 0.0
    last_ack_at: float = field(default_factory=time.time)
    in_flight: int = 0
    frames_sent: int = 0


class TabletDisplayApp:
    """Coordinates capture loop, WebSocket/MJPEG streaming, touch input, and ADB."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.capturer = ScreenCapturer(config)
        self.input_controller = InputController()
        self.adb_bridge = AdbBridge(config.port)
        self._capture_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="screen-capture")

        self._ws_clients: dict[web.WebSocketResponse, WsClientState] = {}
        self._mjpeg_queues: set[asyncio.Queue[bytes]] = set()
        self._next_client_id = 1

        self._actual_fps: float = 0.0
        self._kbps: float = 0.0
        self._frame_seq: int = 0

        self._bg_tasks: list[asyncio.Task[Any]] = []
        self._vdd_install_lock = asyncio.Lock()
        self._vdd_install_status: dict[str, Any] = {"running": False, "last_result": None}

    def create_web_app(self) -> web.Application:
        """Build and configure the aiohttp web application."""
        app = web.Application()
        app.router.add_get("/", self.handle_dashboard)
        app.router.add_get("/tablet", self.handle_tablet)
        app.router.add_get("/client", self.handle_tablet)
        app.router.add_get("/display", self.handle_tablet)
        app.router.add_get("/manifest.json", self.handle_manifest)
        app.router.add_get("/ws/stream", self.handle_ws_stream)
        app.router.add_get("/stream.mjpeg", self.handle_mjpeg_stream)
        app.router.add_get("/api/preview.jpg", self.handle_api_preview)
        app.router.add_get("/api/status", self.handle_api_status)
        app.router.add_post("/api/config", self.handle_api_config)
        app.router.add_post("/api/input", self.handle_api_input)
        app.router.add_post("/api/adb/connect", self.handle_api_adb_connect)
        app.router.add_post("/api/adb/wireless", self.handle_api_adb_wireless)
        app.router.add_post("/api/network/firewall", self.handle_api_firewall)
        app.router.add_post("/api/bluetooth/settings", self.handle_api_bluetooth_settings)
        app.router.add_post("/api/display/settings", self.handle_api_display_settings)
        app.router.add_post("/api/vdd/install", self.handle_api_vdd_install)
        app.router.add_get("/api/qr", self.handle_api_qr)

        app.on_startup.append(self._on_startup)
        app.on_cleanup.append(self._on_cleanup)
        return app

    async def _on_startup(self, app: web.Application) -> None:
        self._bg_tasks.append(asyncio.create_task(self._capture_broadcast_loop(), name="capture_loop"))
        self._bg_tasks.append(asyncio.create_task(self._adb_auto_loop(), name="adb_loop"))

    async def _on_cleanup(self, app: web.Application) -> None:
        for task in self._bg_tasks:
            task.cancel()
        await asyncio.gather(*self._bg_tasks, return_exceptions=True)
        self._bg_tasks.clear()

        for ws in list(self._ws_clients.keys()):
            await ws.close()
        self._ws_clients.clear()

        loop = asyncio.get_running_loop()
        await loop.run_in_executor(self._capture_executor, self.capturer.close)
        self._capture_executor.shutdown(wait=False)

    async def _capture_broadcast_loop(self) -> None:
        """Continuously capture frames while any tablet client is connected."""
        loop = asyncio.get_running_loop()
        window_start = time.perf_counter()
        window_frames = 0
        window_bytes = 0

        while True:
            try:
                has_clients = bool(self._ws_clients or self._mjpeg_queues)
                if not has_clients:
                    self._actual_fps = 0.0
                    self._kbps = 0.0
                    await asyncio.sleep(0.15)
                    window_start = time.perf_counter()
                    window_frames = 0
                    window_bytes = 0
                    continue

                frame_start = time.perf_counter()
                jpeg_bytes, rect = await loop.run_in_executor(
                    self._capture_executor,
                    self.capturer.capture_jpeg_frame,
                    True,
                )
                if jpeg_bytes is not None:
                    self._frame_seq += 1
                    window_frames += 1
                    window_bytes += len(jpeg_bytes)

                    now = time.time()
                    # Broadcast to WebSocket clients with tight backpressure control.
                    for ws, state in list(self._ws_clients.items()):
                        if ws.closed:
                            self._ws_clients.pop(ws, None)
                            continue
                        # Release stall lock if an old device missed an ack for >0.35s.
                        if state.in_flight >= 2 and (now - state.last_frame_sent) > 0.35:
                            state.in_flight = 0
                        if state.in_flight < 2:
                            try:
                                await ws.send_bytes(jpeg_bytes)
                                state.in_flight += 1
                                state.last_frame_sent = now
                                state.frames_sent += 1
                            except Exception:
                                self._ws_clients.pop(ws, None)

                    # Push to MJPEG fallback queues (drop stale queued frame if consumer is slow).
                    for q in list(self._mjpeg_queues):
                        if q.full():
                            try:
                                q.get_nowait()
                            except asyncio.QueueEmpty:
                                pass
                        try:
                            q.put_nowait(jpeg_bytes)
                        except asyncio.QueueFull:
                            pass

                elapsed_window = time.perf_counter() - window_start
                if elapsed_window >= 1.0:
                    self._actual_fps = round(window_frames / elapsed_window, 1)
                    self._kbps = round((window_bytes / 1024.0) / elapsed_window, 1)
                    window_start = time.perf_counter()
                    window_frames = 0
                    window_bytes = 0

                target_interval = 1.0 / max(1, self.config.target_fps)
                spent = time.perf_counter() - frame_start
                await asyncio.sleep(max(0.002, target_interval - spent))
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(0.25)

    async def _adb_auto_loop(self) -> None:
        """Periodically bridge newly plugged-in USB tablets when auto_adb is enabled."""
        while True:
            try:
                if self.config.auto_adb:
                    await asyncio.to_thread(
                        self.adb_bridge.ensure_auto_reverse,
                        self.config.auto_launch_adb,
                    )
                await asyncio.sleep(3.5)
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(4.0)

    async def handle_dashboard(self, request: web.Request) -> web.Response:
        return web.FileResponse(WEB_DIR / "dashboard.html")

    async def handle_tablet(self, request: web.Request) -> web.Response:
        return web.FileResponse(WEB_DIR / "tablet.html")

    async def handle_manifest(self, request: web.Request) -> web.Response:
        return web.FileResponse(WEB_DIR / "manifest.json", headers={"Content-Type": "application/manifest+json"})

    async def handle_ws_stream(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=20.0, max_msg_size=2 * 1024 * 1024)
        await ws.prepare(request)

        # Disable Nagle's algorithm so frames, acks, and cursor moves send with zero TCP coalescing lag.
        if request.transport is not None:
            sock = request.transport.get_extra_info("socket")
            if sock is not None:
                try:
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                except OSError:
                    pass

        self.capturer.request_keyframe()

        client_id = self._next_client_id
        self._next_client_id += 1
        state = WsClientState(
            client_id=client_id,
            remote=request.remote or "unknown",
            user_agent=request.headers.get("User-Agent", ""),
        )
        self._ws_clients[ws] = state

        # Send initial hello + current capture dimensions & monitors.
        rect = self.capturer.last_capture_rect
        if rect is None:
            loop = asyncio.get_running_loop()
            rect = await loop.run_in_executor(self._capture_executor, self.capturer.get_active_capture_rect)
        monitors = await asyncio.to_thread(list_monitors)

        await ws.send_str(
            json.dumps(
                {
                    "type": "hello",
                    "client_id": client_id,
                    "config": self.config.to_dict(),
                    "capture_rect": rect.to_dict() if rect else None,
                    "monitors": [m.to_dict() for m in monitors],
                }
            )
        )

        try:
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    try:
                        data = json.loads(msg.data)
                    except json.JSONDecodeError:
                        continue
                    msg_type = data.get("type")
                    if msg_type == "ack":
                        state.in_flight = max(0, state.in_flight - 1)
                        state.last_ack_at = time.time()
                    elif msg_type == "hello_client":
                        dtype = str(data.get("device_type", "")).lower()
                        if dtype in ("mobile", "tablet", "laptop", "desktop"):
                            state.device_type = dtype
                        state.device_name = str(data.get("device_name", ""))[:60]
                        state.screen_size = str(data.get("screen_size", ""))[:32]
                    elif msg_type == "config" and self.config.allow_client_control:
                        patch = data.get("config")
                        if isinstance(patch, dict):
                            updated = self.config.update_from_dict(patch)
                            self.capturer.request_keyframe()
                            await ws.send_str(json.dumps({"type": "config_updated", "config": updated}))
                    elif msg_type == "touch":
                        if self.config.touch_enabled:
                            active_rect = self.capturer.last_capture_rect
                            await asyncio.to_thread(
                                self.input_controller.handle_event,
                                data,
                                active_rect,
                            )
                    elif msg_type == "ping":
                        telemetry = await asyncio.to_thread(get_system_telemetry)
                        await ws.send_str(
                            json.dumps(
                                {
                                    "type": "pong",
                                    "t": data.get("t"),
                                    "fps": self._actual_fps,
                                    "kbps": self._kbps,
                                    "encode_ms": self.capturer.last_encode_ms,
                                    "telemetry": telemetry,
                                    "config": self.config.to_dict(),
                                }
                            )
                        )
                elif msg.type == WSMsgType.ERROR:
                    break
        finally:
            self._ws_clients.pop(ws, None)

        return ws

    async def handle_mjpeg_stream(self, request: web.Request) -> web.StreamResponse:
        """Fallback multipart JPEG HTTP stream for legacy tablet browsers."""
        response = web.StreamResponse(
            status=200,
            headers={
                "Content-Type": "multipart/x-mixed-replace; boundary=frame",
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
            },
        )
        await response.prepare(request)
        queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=2)
        self._mjpeg_queues.add(queue)
        self.capturer.request_keyframe()
        try:
            while True:
                frame = await queue.get()
                header = (
                    f"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: {len(frame)}\r\n\r\n"
                ).encode("ascii")
                await response.write(header + frame + b"\r\n")
        except (asyncio.CancelledError, ConnectionResetError, BrokenPipeError):
            pass
        finally:
            self._mjpeg_queues.discard(queue)
        return response

    async def handle_api_preview(self, request: web.Request) -> web.Response:
        """Serve a single JPEG snapshot for the dashboard mini-preview widget."""
        loop = asyncio.get_running_loop()
        jpeg_bytes, _ = await loop.run_in_executor(
            self._capture_executor,
            self.capturer.capture_jpeg_frame,
        )
        return web.Response(
            body=jpeg_bytes,
            content_type="image/jpeg",
            headers={"Cache-Control": "no-cache, no-store"},
        )

    async def handle_api_input(self, request: web.Request) -> web.Response:
        """Allow quick-action widgets on the dashboard to send shortcuts/media keys."""
        try:
            payload = await request.json()
        except Exception:
            return web.json_response({"error": "Invalid JSON body"}, status=400)
        if not isinstance(payload, dict):
            return web.json_response({"error": "JSON object expected"}, status=400)
        active_rect = self.capturer.last_capture_rect
        await asyncio.to_thread(self.input_controller.handle_event, payload, active_rect)
        return web.json_response({"ok": True})

    async def handle_api_status(self, request: web.Request) -> web.Response:
        monitors = await asyncio.to_thread(list_monitors)
        loop = asyncio.get_running_loop()
        active_rect = await loop.run_in_executor(self._capture_executor, self.capturer.get_active_capture_rect)
        adb_status = await asyncio.to_thread(self.adb_bridge.get_status)
        vdd_status = await asyncio.to_thread(detect_virtual_display_driver)
        telemetry = await asyncio.to_thread(get_system_telemetry)
        urls = await asyncio.to_thread(build_connection_urls, self.config.port)

        clients = [
            {
                "client_id": s.client_id,
                "remote": s.remote,
                "device_type": s.device_type,
                "device_name": s.device_name,
                "screen_size": s.screen_size,
                "frames_sent": s.frames_sent,
                "connected_seconds": round(time.time() - s.connected_at, 1),
            }
            for s in self._ws_clients.values()
        ]

        return web.json_response(
            {
                "config": self.config.to_dict(),
                "monitors": [m.to_dict() for m in monitors],
                "active_rect": active_rect.to_dict(),
                "virtual_driver": vdd_status,
                "vdd_install": self._vdd_install_status,
                "adb": adb_status,
                "network": urls,
                "telemetry": telemetry,
                "stats": {
                    "connected_ws_clients": len(self._ws_clients),
                    "connected_mjpeg_clients": len(self._mjpeg_queues),
                    "clients": clients,
                    "actual_fps": self._actual_fps,
                    "kbps": self._kbps,
                    "encode_ms": self.capturer.last_encode_ms,
                    "capture_error": self.capturer.last_error,
                },
            }
        )

    async def handle_api_config(self, request: web.Request) -> web.Response:
        try:
            payload = await request.json()
        except Exception:
            return web.json_response({"error": "Invalid JSON body"}, status=400)
        if not isinstance(payload, dict):
            return web.json_response({"error": "JSON object expected"}, status=400)

        updated = self.config.update_from_dict(payload)
        self.capturer.request_keyframe()
        return web.json_response({"ok": True, "config": updated})

    async def handle_api_adb_connect(self, request: web.Request) -> web.Response:
        try:
            payload = await request.json()
        except Exception:
            payload = {}
        serial = payload.get("serial") if isinstance(payload, dict) else None
        launch = bool(payload.get("launch_browser", True)) if isinstance(payload, dict) else True
        result = await asyncio.to_thread(self.adb_bridge.setup_reverse, serial, launch)
        return web.json_response(result)

    async def handle_api_adb_wireless(self, request: web.Request) -> web.Response:
        try:
            payload = await request.json()
        except Exception:
            payload = {}
        serial = payload.get("serial") if isinstance(payload, dict) else None
        result = await asyncio.to_thread(self.adb_bridge.enable_wireless_adb, serial)
        return web.json_response(result)

    async def handle_api_firewall(self, request: web.Request) -> web.Response:
        result = await asyncio.to_thread(allow_firewall_port, self.config.port)
        return web.json_response(result)

    async def handle_api_bluetooth_settings(self, request: web.Request) -> web.Response:
        if os.name != "nt":
            return web.json_response({"ok": False, "message": "Windows only"})
        try:
            os.startfile("ms-settings:bluetooth")  # type: ignore[attr-defined]
            return web.json_response({"ok": True})
        except Exception as exc:
            return web.json_response({"ok": False, "message": str(exc)}, status=500)

    async def handle_api_display_settings(self, request: web.Request) -> web.Response:
        if os.name != "nt":
            return web.json_response({"ok": False, "message": "Windows only"})
        try:
            os.startfile("ms-settings:display")  # type: ignore[attr-defined]
            return web.json_response({"ok": True})
        except Exception as exc:
            return web.json_response({"ok": False, "message": str(exc)}, status=500)

    async def handle_api_vdd_install(self, request: web.Request) -> web.Response:
        if os.name != "nt":
            return web.json_response({"ok": False, "message": "Windows only"})
        if self._vdd_install_lock.locked():
            return web.json_response({"ok": False, "message": "Installation already in progress."})

        async with self._vdd_install_lock:
            self._vdd_install_status = {"running": True, "last_result": None}
            try:
                proc = await asyncio.to_thread(
                    subprocess.run,
                    [
                        "winget",
                        "install",
                        "--id=VirtualDrivers.Virtual-Display-Driver",
                        "-e",
                        "--accept-package-agreements",
                        "--accept-source-agreements",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
                ok = proc.returncode == 0
                output = (proc.stdout or "").strip() or (proc.stderr or "").strip()
                res = {
                    "ok": ok,
                    "returncode": proc.returncode,
                    "output": output[-1500:],
                }
                self._vdd_install_status = {"running": False, "last_result": res}
                return web.json_response(res)
            except Exception as exc:
                res = {"ok": False, "output": str(exc)}
                self._vdd_install_status = {"running": False, "last_result": res}
                return web.json_response(res, status=500)

    async def handle_api_qr(self, request: web.Request) -> web.Response:
        urls = await asyncio.to_thread(build_connection_urls, self.config.port)
        target_url = request.query.get("url") or urls.get("primary_wifi_url") or urls["usb_url"]
        png_bytes = await asyncio.to_thread(generate_qr_png_bytes, target_url)
        return web.Response(body=png_bytes, content_type="image/png")
