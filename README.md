# OmniDisplay — Universal Secondary Display

Turn **any** phone, tablet (Android / iPad / Verizon / Samsung / Fire), or secondary laptop into a touch-, mouse-, and keyboard-enabled secondary Windows monitor over **USB (ADB)** or **Wi-Fi**.

## Quick Start

1. Double-click **`start.bat`** (or run `.venv\Scripts\python.exe main.py`).
2. The **OmniDisplay Control Center** opens at `http://127.0.0.1:8765/`.

## Supported Devices & Modes

- **Android Tablets & Phones (USB ADB or Wi-Fi)**:
  - Open `http://127.0.0.1:8765/tablet` (USB via ADB reverse) or scan the Wi-Fi QR code.
  - Use **Touch** mode or pop open the **Floating Precision Trackpad + Mouse** and **Full QWERTY Keyboard** widgets.
- **iPhones & iPads (Wi-Fi)**:
  - Scan the QR code in Safari (`http://<LAN-IP>:8765/client`) and tap **Share → Add to Home Screen** for fullscreen portrait or landscape use.
- **Secondary Laptops & Desktops (Wi-Fi)**:
  - Open `http://<LAN-IP>:8765/display` in any browser. Automatically enters **Mouse** mode (hover, left/middle/right click, scroll wheel) and supports **Physical Keyboard Capture**.

## Client Widgets

Tap the top-right floating pill to open:
- **Widgets Hub**: Live FPS, Bandwidth, Host Battery & RAM telemetry, Display & Region switcher, Screen Fit (`Contain` / `Cover` / `Stretch`), Stream engine (`WS` / `MJPEG`), and Quick Actions / Media keys.
- **Mouse & Trackpad Widget**: Relative cursor pad with sensitivity selector (`1.0x`, `1.6x`, `2.4x`), scroll strip, Left / Middle / Right click buttons, and **Drag Lock**.
- **Keyboard & Shortcuts Widget**: Full on-screen QWERTY + `F1–F12` + sticky `Ctrl` / `Alt` / `Shift` / `Win` modifiers, text sender, physical keyboard capture toggle, and 1-tap hotkeys (`Copy`, `Paste`, `Undo`, `Alt+Tab`, `Win+D`, `Ctrl+W`).

## True Extended 2nd Display on Windows

Click **Install Virtual Display Driver** on the Host Control Center (or run `winget install --id=VirtualDrivers.Virtual-Display-Driver -e`), then open **Windows Display Settings** (`Win + P`) and choose **Extend these displays**.
