# OmniDisplay — Simple Secondary Display

Turn **any** phone, tablet, or secondary laptop into a touch-, mouse-, and keyboard-enabled secondary Windows monitor over **Same Wi-Fi**, **USB (ADB)**, or **Bluetooth**.

## Quick Start

1. Double-click **`start.bat`** (or run `.venv\Scripts\python.exe main.py`).
2. The **OmniDisplay** dashboard opens at `http://127.0.0.1:8765/`.
3. Pick whichever connection method is easiest:

### 1. Same Wi-Fi (Auto Discovery)
- Connect your phone, tablet, or laptop to the same Wi-Fi network (shown on the dashboard).
- Scan the QR code or open `http://<YOUR-PC-NAME>.local:8765/tablet` (or the LAN IP URL).
- If Windows Firewall blocks incoming Wi-Fi connections, click **Allow Wi-Fi Access (1-Click)** right inside the dashboard.

### 2. USB Cable (ADB Plug & Play for Android)
- Enable **USB debugging** on your Android phone/tablet and plug in the USB cable.
- OmniDisplay automatically bridges `adb reverse` and opens the display page on your device.
- Optional: click **Switch USB to Wireless ADB** to unplug the cable afterward.

### 3. Bluetooth (No Wi-Fi / No Cable Needed)
- Pair your tablet, phone, or second laptop via **Open Windows Bluetooth Settings**.
- Turn on **Bluetooth Tethering** on your mobile/tablet (or join its Personal Area Network on Windows).
- OmniDisplay automatically detects the Bluetooth PAN IP and shows a ready-to-scan Bluetooth QR code and URL.

## Client Widgets & Controls

Tap the top-right floating pill on any connected device to access:
- **Mouse & Trackpad Widget**: Relative cursor pad (`1.0x` / `1.6x` / `2.4x`), scroll strip, Left / Middle / Right clicks, and **Drag Lock** (plus native desktop hover & scroll wheel on laptops).
- **Keyboard & Shortcuts Widget**: On-screen QWERTY + `F1–F12` + sticky `Ctrl` / `Alt` / `Shift` / `Win` modifiers, text sender, Physical Keyboard Capture, and 1-tap hotkeys.
- **Widgets Hub**: Live `FPS`, `Bandwidth`, Host `Battery` & `RAM`, Monitor/Region switcher, `Contain / Cover / Stretch` fit, `WS / MJPEG` engine switch (also accessible directly on the connecting screen), quality presets, and media/snap actions.
