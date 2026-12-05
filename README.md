<div align="center">

# OmniDisplay

**Turn any old tablet, phone, iPad, or spare laptop into a silky-smooth, lag-free secondary Windows display — with zero APK installs.**

![Platform](https://img.shields.io/badge/Windows-10%20%2F%2011-0078D4?style=flat-square&logo=windows)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![Clients](https://img.shields.io/badge/Works%20On-Android%20%E2%80%A2%20iOS%20%E2%80%A2%20Laptops-22C55E?style=flat-square)
![Transport](https://img.shields.io/badge/Connect-Wi--Fi%20%E2%80%A2%20USB%20ADB%20%E2%80%A2%20Bluetooth-6366F1?style=flat-square)

</div>

---

Got an old 4G LTE tablet sitting in a drawer, a phone on your desk, or a second laptop? **OmniDisplay** streams your Windows desktop (or a virtual extended 2nd monitor) directly to any browser at high frame rates with full **touch, trackpad, desktop mouse, and keyboard control**.

## Why OmniDisplay?

- **Zero APK / Zero App Store Hassle**: Runs as an instant fullscreen PWA in Chrome, Safari, or legacy Android WebViews — works even on older Android 5–9 tablets.
- **Built for Zero Lag**:
  - SIMD-accelerated JPEG encoding (`simplejpeg` / `libjpeg-turbo` fast DCT) with zero-copy BGRA capture.
  - Sub-millisecond **frame-diff skipping** — skips encoding & network traffic when the screen is idle.
  - `TCP_NODELAY` WebSocket transport + single-slot `createImageBitmap` client buffer so stale frames never pile up.
- **3 Effortless Ways to Connect**:
  | Mode | Best For | Setup |
  | :--- | :--- | :--- |
  | **Same Wi-Fi (Auto)** | Phones, iPads, Tablets, Laptops | Scan QR code or open `http://<PC-NAME>.local:8765/tablet` (+ 1-click Firewall allow) |
  | **USB Cable (ADB)** | Android Tablets & Phones | Plug in USB with USB Debugging on — auto-bridges `adb reverse` & launches display (plus 1-click Wireless ADB) |
  | **Bluetooth (PAN)** | Travel / No Wi-Fi / No Cable | Pair via Bluetooth + enable Bluetooth Tethering — auto-detects PAN IP & QR code |
- **True Extended 2nd Screen**: Automatically detects multi-monitor setups and includes a 1-click installer for Windows' open-source [Virtual Display Driver](https://github.com/VirtualDrivers/Virtual-Display-Driver) so you can drag windows onto your tablet as an independent Display 2.
- **Rich Interactive Client Widgets**:
  - **Touch & Desktop Mouse Modes**: Tap, double-tap, long-press right click, drag, or native hover + scroll wheel on laptops.
  - **Floating Precision Trackpad**: Tactile cursor pad (`1.0x` / `1.6x` / `2.4x`), dedicated scroll strip, Left/Middle/Right buttons, and **Drag Lock** for small phone screens.
  - **Full QWERTY Keyboard & Hotkey Deck**: On-screen keyboard + `F1–F12` + sticky `Ctrl` / `Alt` / `Shift` / `Win` modifiers, physical keyboard capture, text sender, and 1-tap shortcuts (`Copy`, `Paste`, `Alt+Tab`, `Win+D`, `Snap L/R`, `Vol -/+`, `Play/Pause`).
  - **Live Telemetry & Legacy Fallback**: Real-time FPS, bandwidth, Host Battery/RAM widget, and 1-tap **MJPEG** fallback for very old browsers.

---

## Quick Start (30 Seconds)

1. **Clone & Launch**
   ```bash
   git clone https://github.com/gujjumohitreddy/tablet-secondary-display.git
   cd tablet-secondary-display
   start.bat
   ```
   *(First run automatically creates `.venv`, installs dependencies, and opens the Control Center at `http://127.0.0.1:8765/`.)*

2. **Connect Any Device**
   - **Wi-Fi**: Scan the QR code on the dashboard (if devices can't reach the PC, click **Allow Wi-Fi Access (1-Click)** to open Windows Firewall TCP `8765`).
   - **USB**: Plug in your Android tablet/phone with **USB Debugging** enabled — OmniDisplay bridges and launches the screen automatically.
   - **Bluetooth**: Pair and enable **Bluetooth Tethering** on your device; the dashboard automatically shows your Bluetooth QR code.

3. **Optional — Add a True Extended Monitor**
   - Click **Add Virtual 2nd Screen** in the dashboard (or run `winget install --id=VirtualDrivers.Virtual-Display-Driver -e`), then press `Win + P` → **Extend**.

---

## CLI Options

```bash
.venv\Scripts\python.exe main.py --port 8765 --fps 30 --quality 72 --max-width 1280
```

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--port` | `8765` | HTTP/WebSocket server port |
| `--monitor` | `0` | `0` = auto-pick 2nd/virtual display, `1` = primary, `2` = secondary |
| `--fps` | `30` | Target frame rate (`5–60`) |
| `--quality` | `72` | JPEG quality (`20–95`) |
| `--max-width` | `1280` | Max stream width in px (`0` = native) |
| `--no-browser` | `false` | Don't auto-open dashboard on startup |
| `--no-auto-adb` | `false` | Disable background USB ADB auto-bridging |

## Running Tests

```bash
.venv\Scripts\python.exe -m pytest tests -v
```
