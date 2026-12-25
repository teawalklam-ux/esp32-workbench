<p align="center">
  <img src="./assets/readme/hero.svg" width="100%" alt="ESP32 Workbench — Physical WS2812B 16-LED AI agent status ring and dual-firmware MicroPython/C++ hardware workbench">
</p>

<p align="center">
  <strong>A 16-LED WS2812B desk beacon that shows what your AI coding agents are doing — plus a local ESP32 hardware workbench.</strong>
</p>

<p align="center">
  <a href="./LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-22c55e"></a>
  <img alt="Board: ESP32" src="https://img.shields.io/badge/board-ESP32-3b82f6">
  <img alt="Firmware: MicroPython or C++" src="https://img.shields.io/badge/firmware-MicroPython%20%7C%20C%2B%2B-f59e0b">
  <img alt="Platform: Windows" src="https://img.shields.io/badge/platform-Windows-64748b">
  <img alt="Requires Python 3.10 or newer" src="https://img.shields.io/badge/python-3.10%2B-3776AB">
</p>

<p align="center">
  <strong>English</strong> | <a href="./README.zh-CN.md">简体中文</a>
</p>

<p align="center">
  <a href="#quick-start">Quick Start</a> ·
  <a href="#priority-light-grammar">Light Grammar</a> ·
  <a href="#connecting-agent-hooks">Agent Hooks</a> ·
  <a href="#hardware-workbench">Hardware Workbench</a> ·
  <a href="#faq">FAQ</a> ·
  <a href="./protocol.md">ESPWB/1 Protocol</a>
</p>

<table>
  <tr>
    <td align="center" width="50%">
      <img src="./assets/readme/photos/esp32-dev-board.jpg" width="240" alt="Reference photo of a common ESP32 development board with a metal-shielded module, pin headers, micro-USB, and EN and BOOT buttons. Not this project's assembled hardware.">
      <br>
      <sub>Common ESP32 development board</sub>
    </td>
    <td align="center" width="50%">
      <img src="./assets/readme/photos/ws2812-16-led-ring.jpg" width="240" alt="Reference photo of an Adafruit NeoPixel ring with 16 WS2812 5050 LEDs. Not this project's assembled hardware.">
      <br>
      <sub>16-LED WS2812 ring</sub>
    </td>
  </tr>
</table>

<p align="center">
  <em>Reference photos of the kind of board and 16-LED addressable ring this project uses. They are not photographs of this repository's assembled hardware, and they do not show the five light states.</em><br>
  Board: <a href="https://commons.wikimedia.org/wiki/File:ESP32.jpg">“ESP32”</a> by <a href="https://commons.wikimedia.org/wiki/User:Edwiyanto">Edwiyanto</a>, <a href="https://creativecommons.org/licenses/by-sa/4.0/">CC BY-SA 4.0</a>.
  Ring: <a href="https://commons.wikimedia.org/wiki/File:12664-01a.jpg">“NeoPixel Ring — 16 × WS2812”</a> by <a href="https://www.sparkfun.com/products/12664">SparkFun Electronics</a>, <a href="https://creativecommons.org/licenses/by/2.0/">CC BY 2.0</a>.
  The ring photo is labeled WS2812; this firmware drives that same 16-LED ring as WS2812B.
  <a href="./assets/readme/photos/CREDITS.md">Image credits</a>.
</p>

---

## What it is for

When running **Antigravity, Codex, and Cursor** in parallel, switching away from your editor makes it easy to miss an approval prompt, a finished run, or an unexpected failure. **ESP32 Workbench** runs a lightweight local daemon that listens to agent lifecycle hooks and OS notifications, driving a 16-LED WS2812B ring over USB serial—**100% local, zero cloud, plug-and-play**.

## Priority Light Grammar

The highest active priority owns the entire ring. When multiple agents share the same priority level, the ring rotates between them every **3.5 seconds**. Returning to the agent's window automatically marks `completed` as read, while `needs_action` and `error` stay active until you respond or clear them manually.

<p align="center">
  <img src="./assets/readme/state-matrix.svg" width="100%" alt="5-tier priority LED ring grammar: P4 Error red double-flash, P3 Needs Action rotating lobes with white and red beacons, P2 Completed 3.6s double-blink clearing on window focus, P1 Running comet chase, and P0 Idle hue-shifting breath">
</p>

| Priority | State | Ring Effect | Clear Condition |
| :---: | :--- | :--- | :--- |
| **P4** | Error / Aborted (`error`) | Independent vivid red double-beat flash | Respond to the agent, start a new run, or clear in the web UI |
| **P3** | Needs Action (`needs_action`) | Rotating agent-color warning lobes + white/red beacons | Approve, answer the prompt, or clear in the web UI (never cleared by focus alone) |
| **P2** | Completed (`completed`) | Soft agent-color double-blink every 3.6s + faint ambient glow | Auto-clears after switching back to (or interacting inside) the agent window |
| **P1** | Running (`running`) | Smooth orbiting comet chase in the agent's color | Task finishes, or stale orphan run times out back to idle |
| **P0** | Idle / Offline (`idle`) | Slow hue-shifting breath across adjacent colors | Automatically takes over 12s after USB unplug or host shutdown |

**Default agent palette** (customizable in the web console): `Antigravity` `#147dff` · `Codex` `#a82aff` · `Cursor` `#ffc300` · `Grok Bot` `#ff7300` (disabled by default; opt-in via UI).

## Zero-Cloud Local Architecture

<p align="center">
  <img src="./assets/readme/architecture.svg" width="100%" alt="Zero-cloud local signal pipeline from AI coding agent hooks and Windows Toast notifications to the local Python daemon on 127.0.0.1:8765, over USB serial using ESPWB/1 into MicroPython or C++ ESP32 firmware driving the IO14 16-LED ring">
</p>

All traffic stays strictly between `127.0.0.1:8765` and your local USB serial port—no external servers, no accounts, and no telemetry.

## Quick Start

### 1. Hardware

- **Board**: ESP32 development board (default pin map targets `ESP32-WROOM-32D`; both firmwares report board profile `yurobot-esp32-ez`; compatible with standard ESP32 boards)
- **LED ring**: 16-LED WS2812B, data line on **`IO14`** by default (reconfigurable in the web UI and persisted to Flash/NVS)
- **Serial**: [`ESPWB/1`](./protocol.md) at **115200** baud
- **Host**: Python 3.10+ (`pyproject.toml` depends on `pyserial`). Windows additionally supports window-focus auto-clear, read-only Toast notification fallback, and silent background autostart

The photographs under the title are reference images of a common ESP32 development board and a 16-LED WS2812 ring. They are not this project's build. Details and licenses are in [assets/readme/photos/CREDITS.md](./assets/readme/photos/CREDITS.md).

<p align="center">
  <img src="./assets/readme/wiring.svg" width="100%" alt="Signal diagram: host USB serial at 115200 baud into the ESP32, and GPIO14 (IO14) as the data line of a 16-LED WS2812B ring. Ring power and level shifting are not specified.">
</p>

The drawing is the connection this repository documents: ring **data** to **IO14**, from `firmware/micropython/main.py`, `firmware/cpp-arduino/src/main.cpp`, and `data/pin_notes.json`. It does not specify ring VCC, ground, or a level shifter.

### 2. Flash one firmware

Both firmware trees implement the same [`ESPWB/1`](./protocol.md) protocol, all 5 LED states, and power-loss Flash/NVS persistence. If the daemon is already holding the COM port, open `http://127.0.0.1:8765` and click **释放串口** (Release Port) before flashing. After the upload, click **恢复自动回连** (Resume auto-connect). The web console labels are Chinese.

#### MicroPython

The board program in this repo is the script [`firmware/micropython/main.py`](./firmware/micropython/main.py). A chip firmware image and an esptool command line are not included. `host/server.py` names `esptool` and `mpremote` only as the tools that need the port released.

1. Flash a standard MicroPython build for your ESP32 with the tool you already use.
2. Copy `firmware/micropython/main.py` to the board filesystem root and reset. On boot it prints a line starting with `ESP32 Workbench Agent READY` and starts `LedRingController(pin=14, num_leds=16)`.

#### C++ (Arduino / PlatformIO)

Open [`firmware/cpp-arduino/`](./firmware/cpp-arduino/) and upload the `esp32dev` environment. `platformio.ini` is the project file:

| Setting | Value |
| --- | --- |
| environment | `esp32dev` |
| platform | `espressif32` |
| board | `esp32dev` |
| framework | `arduino` |
| monitor speed | `115200` |
| upload speed | `460800` |
| libraries | `bblanchon/ArduinoJson@^7.2.0`, `adafruit/Adafruit NeoPixel@^1.12.3` |

[`firmware/cpp-arduino/src/main.cpp`](./firmware/cpp-arduino/src/main.cpp) calls `Serial.begin(115200)` and uses LED pin `14` with `16` pixels. This repository does not include a PlatformIO or Arduino CLI invocation, and it does not publish a compiled `.bin`.

### 3. Run the local daemon and web console

On Windows, install into the virtualenv that `start-daemon.vbs` looks up (`.venv\Scripts\pythonw.exe`):

```bat
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e .
.venv\Scripts\python.exe -m host.server
```

Open `http://127.0.0.1:8765`. Scan serial ports, connect, and use the on-page preview to light all 5 states on the ring. Brightness and timing can be saved to Flash.

On another system, use the same entry point with a Python 3.10+ virtualenv. The `.vbs`, `.bat`, and `.ps1` files are Windows launchers.

```bash
python -m venv .venv
pip install -e .
python -m host.server
```

**Windows silent background mode**:

- Run `start-daemon.vbs` to stay resident via `.venv\Scripts\pythonw.exe -m host.server` without a console window. The daemon reconnects to USB every 2.5 seconds.
- Run `install-autostart.ps1` to add a per-user Startup shortcut named `ESP32-AI-Indicator.lnk`. Run `uninstall-autostart.ps1` to remove that shortcut.
- Run `start-workbench.bat` to open the web console. It starts the daemon first when `http://127.0.0.1:8765` is not already up.

## Connecting Agent Hooks

Attach `hooks/report_event.py` to your agent hook configuration. The script is fail-open: if the local daemon is offline, the hook exits 0 and does not block the agent.

The block below is one enabled agent and the two events that mark a run as started and finished. The full Antigravity example, Codex and Cursor `--agent` values, and the event table live in [docs/agent-hooks.md](./docs/agent-hooks.md).

```json
{
  "esp32-ai-indicator": {
    "enabled": true,
    "PreInvocation": [
      {
        "type": "command",
        "command": "python /path/to/esp32-workbench/hooks/report_event.py --agent antigravity --event PreInvocation",
        "timeout": 5
      }
    ],
    "Stop": [
      {
        "type": "command",
        "command": "python /path/to/esp32-workbench/hooks/report_event.py --agent antigravity --event Stop",
        "timeout": 5
      }
    ]
  }
}
```

Configure Codex (`--agent codex`) and Cursor (`--agent cursor`) the same way. On Windows, the daemon also reads system notification records in read-only mode as a fallback when a tool does not emit a hook.

## Hardware Workbench

Beyond the status ring, the local web console doubles as a zero-install ESP32 diagnostic workbench:

- **Board Overview & RTC Sync**: Live chip info, CPU frequency, RAM/Flash usage, internal temperature, MAC address, one-click host-clock sync, and Wi-Fi NTP sync.
- **Interactive Pinout & I2C Scanner**: Read/write safe GPIOs (digital, ADC voltage, capacitive touch), scan `I2C (SCL=22, SDA=21)` with automatic address identification, and save local pin wiring notes.
- **2.4 GHz Wi-Fi & BLE Controls**: Scan nearby networks, save credentials to Flash for auto-reconnect, toggle SoftAP, and control/scan BLE radio.
- **Dual-Stack Serial Console**: Automatically separates `@WB:` protocol frames from normal firmware logs, with automatic fallback to native MicroPython REPL or raw serial terminal.

## FAQ

**The flasher cannot open the COM port.**  
The daemon retries USB every 2.5 seconds. Click **释放串口** (Release Port) in the top bar. That disconnects and pauses auto-reconnect so `esptool` or `mpremote` can use the port. After flashing, click **恢复自动回连** (Resume auto-connect).

**The ring stays on the idle breath.**  
Idle takes over when the board has had no `ai.sync` heartbeat for 12 seconds (`heartbeat_timeout_ms`, default `12000`), including after a USB unplug or host shutdown. Check that the daemon is running, the serial port is connected, and a hook is firing. The web console can preview all 5 states without a live agent.

**Focusing the editor did not clear the light.**  
Window focus clears `completed` only. `needs_action` and `error` stay until you respond, start a new run, or clear them in the web UI. An orphaned `running` state returns to idle after `running_stale_sec` (default `1200` seconds). That timeout does not clear `needs_action`, `error`, or `completed`.

**Where is the download?**  
Firmware is the source tree: `firmware/micropython/main.py` or `firmware/cpp-arduino/`. This repository has no GitHub Release and no downloadable `.bin`. The version in `pyproject.toml` is `0.1.0` for the Python package.

**The page is not on port 8765.**  
`host/server.py` listens on `ESP32_WB_HOST` (default `127.0.0.1`) and `ESP32_WB_PORT` (default `8765`).

## License

Licensed under the [MIT License](./LICENSE).
