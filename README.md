# Tablet Secondary Display

Turn your old Verizon 4G LTE Android tablet into a touch-enabled secondary display for your Windows laptop over **USB (ADB)** or **Wi-Fi** — with zero APK compilation required.

## Quick Start

1. Double-click **`start.bat`** (or run `.venv\Scripts\python.exe main.py`).
2. Your browser will open the **Laptop Host Dashboard** at `http://127.0.0.1:8765/`.

## Connecting Your Verizon 4G LTE Tablet

### Option A: USB Cable (Lowest Latency, Works Offline)
1. On your tablet, open **Settings → About tablet** and tap **Build number** 7 times to enable Developer Options.
2. Open **Settings → Developer options** and turn on **USB debugging**.
3. Plug the tablet into your laptop via USB and tap **Allow USB debugging** on the tablet screen.
4. On the Laptop Dashboard, click **Connect & Open on Tablet** (or open `http://127.0.0.1:8765/tablet` in Chrome on the tablet).

### Option B: Wi-Fi (Wireless)
1. Make sure your laptop and tablet are on the same Wi-Fi network.
2. Scan the QR code shown on the Laptop Dashboard (or type the `http://<LAN-IP>:8765/tablet` URL into Chrome on the tablet).

> **Tip:** On the tablet browser, tap Chrome's menu → **Add to Home screen** so it launches fullscreen like a native app.

## Enabling a True Extended 2nd Display on Windows

By default, if your laptop only has its built-in screen, Windows mirrors your screen (or captures Left Half / Right Half). To drag windows onto your tablet as an independent **Display 2**:

1. Click **Install Virtual Display Driver** in the Laptop Dashboard (or run `winget install --id=VirtualDrivers.Virtual-Display-Driver -e`).
2. Click **Open Windows Display Settings** (or press `Win + P`) and choose **Extend these displays**.
3. The app automatically detects and streams Display 2 to your tablet.

## Tablet Controls

Tap the top-right status pill on the tablet to expand controls:
- **Fullscreen**: Enters fullscreen and requests Wake Lock so the screen stays awake.
- **Mode (`Touch` / `Scroll` / `View`)**:
  - *Touch*: Tap = Left Click, Double-Tap = Double Click, Long-Press = Right Click, Drag = Mouse Drag.
  - *Scroll*: Swipe to scroll the window under the cursor.
  - *View*: Disables touch input.
- **Fit (`Contain` / `Cover`)**: Switch between full aspect ratio and edge-to-edge fill.
- **Stream (`WS` / `MJPEG`)**: Switch to MJPEG fallback for very old Android WebViews/browsers.
- **Keys**: Send text, `Esc`, `Backspace`, `Tab`, `Enter`, `Alt+Tab`, or `Win+D`.
