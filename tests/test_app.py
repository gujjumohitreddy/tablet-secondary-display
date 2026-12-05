"""Unit and integration tests for Tablet Display."""

from __future__ import annotations

import asyncio
import ctypes
import json
from pathlib import Path
import sys

from aiohttp import WSMsgType
from aiohttp.test_utils import TestClient, TestServer
import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import numpy as np
from PIL import Image

from app.adb_bridge import find_adb_executable, parse_adb_devices_output
from app.config import AppConfig
from app.display import (
    CaptureRect,
    MonitorInfo,
    ScreenCapturer,
    _draw_cursor_on_array,
    _encode_array_jpeg,
    compute_capture_rect,
    get_system_telemetry,
    select_monitor,
)
from app.input_controller import (
    HOTKEY_COMBOS,
    INPUT,
    InputController,
    map_normalized_to_virtual_desktop,
    resolve_virtual_key,
)
from app.network import build_connection_urls, generate_qr_png_bytes
from app.server import TabletDisplayApp


def test_config_validation_and_clamping() -> None:
    cfg = AppConfig()
    updated = cfg.update_from_dict(
        {
            "target_fps": 120,
            "jpeg_quality": 5,
            "max_width": 200,
            "region_mode": "invalid_mode",
            "touch_enabled": False,
        }
    )
    assert updated["target_fps"] == 60
    assert updated["jpeg_quality"] == 20
    assert updated["max_width"] == 480
    assert updated["region_mode"] == "full"
    assert updated["touch_enabled"] is False

    cfg.update_from_dict({"max_width": 0, "region_mode": "right_half"})
    assert cfg.max_width == 0
    assert cfg.region_mode == "right_half"


def test_monitor_selection_prefers_secondary_or_virtual() -> None:
    primary = MonitorInfo(id=1, name="Display 1", left=0, top=0, width=1366, height=768, is_primary=True)
    virtual = MonitorInfo(
        id=2, name="Display 2 (VDD)", left=1366, top=0, width=1280, height=800, is_primary=False, is_virtual=True
    )
    assert select_monitor([primary], 0) == primary
    assert select_monitor([primary, virtual], 0) == virtual
    assert select_monitor([primary, virtual], 1) == primary

    left_rect = compute_capture_rect(primary, "left_half")
    assert left_rect.left == 0 and left_rect.width == 683
    right_rect = compute_capture_rect(primary, "right_half")
    assert right_rect.left == 683 and right_rect.width == 683


def test_virtual_desktop_coordinate_mapping_and_struct_size() -> None:
    # On 64-bit Windows, Win32 INPUT struct must be 40 bytes.
    if ctypes.sizeof(ctypes.c_void_p) == 8:
        assert ctypes.sizeof(INPUT) == 40

    # Display 2 placed to the LEFT of Display 1: virtual bounds [-1280, 0, 2646, 800]
    rect = CaptureRect(monitor_id=2, left=-1280, top=0, width=1280, height=800, label="Display 2")
    bounds = (-1280, 0, 2646, 800)

    top_left = map_normalized_to_virtual_desktop(0.0, 0.0, rect, bounds)
    assert top_left == (0, 0)

    # Right edge of Display 2 is pixel -1, which is ~1279/2645 of virtual width
    bottom_right_mon2 = map_normalized_to_virtual_desktop(1.0, 1.0, rect, bounds)
    assert 31000 < bottom_right_mon2[0] < 32500
    assert bottom_right_mon2[1] == 65535


def test_parse_adb_devices_and_qr() -> None:
    sample = (
        "List of devices attached\n"
        "R52M1234567            device product:gts4lv model:SM_T597V device:gts4lvwifi transport_id:2\n"
        "XYZ999                 unauthorized usb:1-2 transport_id:3\n"
    )
    devices = parse_adb_devices_output(sample)
    assert len(devices) == 2
    assert devices[0].serial == "R52M1234567"
    assert devices[0].state == "device"
    assert devices[0].model == "SM T597V"
    assert devices[1].state == "unauthorized"

    urls = build_connection_urls(8765)
    assert urls["usb_url"] == "http://127.0.0.1:8765/tablet"
    png = generate_qr_png_bytes(urls["usb_url"])
    assert png.startswith(b"\x89PNG\r\n\x1a\n")

    # adb is optional in generic environments, but verify helper returns str or None cleanly
    adb_path = find_adb_executable()
    assert adb_path is None or Path(adb_path).is_file()


def test_encode_pil_frame_resizes_and_outputs_jpeg() -> None:
    cfg = AppConfig(max_width=640, jpeg_quality=75, show_cursor=True)
    capturer = ScreenCapturer(cfg)
    rect = CaptureRect(monitor_id=1, left=0, top=0, width=1280, height=720, label="Test")
    img = Image.new("RGB", (1280, 720), color=(30, 60, 90))
    jpeg_bytes = capturer.encode_pil_frame(img, rect)
    assert jpeg_bytes[:2] == b"\xff\xd8"
    assert jpeg_bytes[-2:] == b"\xff\xd9"

    # Also test zero-copy BGRA numpy cursor overlay + SIMD encode path
    bgra = np.zeros((720, 1280, 4), dtype=np.uint8)
    _draw_cursor_on_array(bgra, (100, 100), rect)
    assert int(bgra[102, 101, 0]) == 255  # white fill inside pointer
    bgra_jpeg = _encode_array_jpeg(bgra, 72, "BGRA")
    assert bgra_jpeg[:2] == b"\xff\xd8"
    assert bgra_jpeg[-2:] == b"\xff\xd9"


def test_keyboard_and_telemetry_helpers() -> None:
    assert resolve_virtual_key("a") == ord("A")
    assert resolve_virtual_key("Enter") == 0x0D
    assert resolve_virtual_key("F5") == 0x74
    assert resolve_virtual_key("VolumeMute") == 0xAD
    assert "copy" in HOTKEY_COMBOS and "play_pause" in HOTKEY_COMBOS

    urls = build_connection_urls(8765)
    assert urls["mdns_url"] is None or urls["mdns_url"].endswith(".local:8765/tablet")
    assert "wifi" in urls and "bluetooth" in urls and "firewall" in urls

    ctrl = InputController()
    captured_inputs: list[int] = []
    ctrl._send_inputs = lambda inputs: captured_inputs.append(len(inputs))  # type: ignore[method-assign]
    ctrl.handle_event({"action": "rel_move", "dx": 15, "dy": -10}, None)
    ctrl.handle_event({"action": "here_click", "button": "right"}, None)
    ctrl.handle_event({"action": "key", "key": "c", "modifiers": ["ctrl"]}, None)
    ctrl.handle_event({"action": "shortcut", "combo": "win_d"}, None)
    assert captured_inputs == [1, 2, 4, 4]

    tele = get_system_telemetry()
    assert "ram_percent" in tele
    assert "battery_percent" in tele


def test_server_http_and_websocket_stream() -> None:
    async def _run() -> None:
        cfg = AppConfig(port=0, target_fps=15, max_width=640, auto_adb=False)
        app_host = TabletDisplayApp(cfg)
        web_app = app_host.create_web_app()

        async with TestClient(TestServer(web_app)) as client:
            resp = await client.get("/")
            assert resp.status == 200
            assert "OmniDisplay" in await resp.text()

            resp_tab = await client.get("/tablet")
            assert resp_tab.status == 200
            assert "screenCanvas" in await resp_tab.text()

            resp_client = await client.get("/client")
            assert resp_client.status == 200

            resp_display = await client.get("/display")
            assert resp_display.status == 200

            resp_preview = await client.get("/api/preview.jpg")
            assert resp_preview.status == 200
            assert (await resp_preview.read())[:2] == b"\xff\xd8"

            resp_manifest = await client.get("/manifest.json")
            assert resp_manifest.status == 200

            resp_qr = await client.get("/api/qr")
            assert resp_qr.status == 200
            assert (await resp_qr.read()).startswith(b"\x89PNG")

            resp_status = await client.get("/api/status")
            assert resp_status.status == 200
            status_json = await resp_status.json()
            assert len(status_json["monitors"]) >= 1
            assert "bluetooth" in status_json["network"]
            assert "firewall" in status_json["network"]

            resp_cfg = await client.post("/api/config", json={"target_fps": 25, "region_mode": "left_half"})
            assert resp_cfg.status == 200
            cfg_json = await resp_cfg.json()
            assert cfg_json["config"]["target_fps"] == 25
            assert cfg_json["config"]["region_mode"] == "left_half"

            # Connect via WebSocket and verify hello + at least 1 live JPEG frame
            async with client.ws_connect("/ws/stream") as ws:
                hello_msg = await ws.receive(timeout=5.0)
                assert hello_msg.type == WSMsgType.TEXT
                hello = json.loads(hello_msg.data)
                assert hello["type"] == "hello"
                assert hello["capture_rect"]["width"] > 0

                frame_msg = await ws.receive(timeout=5.0)
                assert frame_msg.type == WSMsgType.BINARY
                # Valid JPEG SOI (FF D8) and EOI (FF D9)
                assert frame_msg.data[:2] == b"\xff\xd8"
                assert frame_msg.data[-2:] == b"\xff\xd9"

                await ws.send_str(
                    json.dumps(
                        {
                            "type": "hello_client",
                            "device_type": "mobile",
                            "device_name": "Pixel Phone",
                            "screen_size": "412x915",
                        }
                    )
                )
                await ws.send_str(json.dumps({"type": "config", "config": {"jpeg_quality": 68}}))
                await ws.send_str(json.dumps({"type": "ack"}))
                await ws.send_str(json.dumps({"type": "ping", "t": 12345}))
                # Drain frames until pong arrives
                got_pong = False
                for _ in range(15):
                    msg = await ws.receive(timeout=3.0)
                    if msg.type == WSMsgType.TEXT:
                        payload = json.loads(msg.data)
                        if payload.get("type") == "pong":
                            assert payload["t"] == 12345
                            assert "telemetry" in payload
                            assert payload["config"]["jpeg_quality"] == 68
                            got_pong = True
                            break
                assert got_pong

    asyncio.run(_run())
