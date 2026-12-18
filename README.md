<p align="center">
  <img src="./assets/readme/hero.svg" width="100%" alt="ESP32 Workbench — Physical WS2812B 16-LED AI agent status ring and dual-firmware MicroPython/C++ hardware workbench">
</p>

<p align="center">
  <strong>Turn an ESP32 and a 16-LED WS2812B ring into a physical status beacon for your AI coding agents—paired with a local dual-firmware hardware workbench.</strong>
</p>

<p align="center">
  <strong>English</strong> | <a href="./README.zh-CN.md">简体中文</a>
</p>

<p align="center">
  <a href="#quick-start">Quick Start</a> ·
  <a href="#priority-light-grammar">Light Grammar</a> ·
  <a href="#connecting-agent-hooks">Agent Hooks</a> ·
  <a href="#hardware-workbench">Hardware Workbench</a> ·
  <a href="./protocol.md">ESPWB/1 Protocol</a>
</p>

---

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

### 1. Hardware & Requirements

- **Board**: ESP32 development board (default pin map targets `ESP32-WROOM-32D`; compatible with standard ESP32 boards)
- **LED Ring**: 16-LED WS2812B ring connected to **`IO14`** by default (reconfigurable in the web UI and persisted to Flash/NVS)
- **Host**: Python 3.10+ (Windows additionally supports window-focus auto-clear, read-only Toast notification fallback, and silent background autostart)

### 2. Flash Firmware (MicroPython or C++)

Both firmware targets implement the exact same [`ESPWB/1`](./protocol.md) serial protocol, all 5 LED states, and power-loss Flash/NVS persistence:

- **MicroPython**: Flash standard MicroPython to your ESP32, upload `firmware/micropython/main.py` to the board root, and reset.
- **C++ (Arduino)**: Open `firmware/cpp-arduino/` in your Arduino/PlatformIO toolchain, build, and upload.

### 3. Run the Local Daemon & Web Console

```bash
python -m venv .venv
pip install -e .
python -m host.server
```

Open `http://127.0.0.1:8765` to scan serial ports, test all 5 LED states live on hardware, and save brightness or timing preferences to Flash.

**Windows silent background mode**:

- Run `start-daemon.vbs` to stay resident via `pythonw.exe` without a console window (automatically reconnects to USB every 2.5s).
- Run `install-autostart.ps1` to enable launch at login (or `uninstall-autostart.ps1` to remove).
- Run `start-workbench.bat` whenever you want to open the web console. Before flashing new firmware, click **Release Port** in the top bar to free the COM port temporarily.

## Connecting Agent Hooks

Attach the bundled fail-open relay script `hooks/report_event.py` to your agent hook configuration. If the local daemon is offline, the hook exits cleanly without ever blocking your workflow:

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
    "PreToolUse": [
      {
        "matcher": "ask_question",
        "hooks": [
          {
            "type": "command",
            "command": "python /path/to/esp32-workbench/hooks/report_event.py --agent antigravity --event PreToolUse --allow-decision",
            "timeout": 5
          }
        ]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "*",
        "hooks": [
          {
            "type": "command",
            "command": "python /path/to/esp32-workbench/hooks/report_event.py --agent antigravity --event PostToolUse",
            "timeout": 5
          }
        ]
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

> Configure Codex (`--agent codex`) and Cursor (`--agent cursor`) the same way. On Windows, the daemon also reads system notification records in read-only mode as a fallback when a tool does not emit a hook.

## Hardware Workbench

Beyond the status ring, the local web console doubles as a zero-install ESP32 diagnostic workbench:

- **Board Overview & RTC Sync**: Live chip info, CPU frequency, RAM/Flash usage, internal temperature, MAC address, one-click host-clock sync, and Wi-Fi NTP sync.
- **Interactive Pinout & I2C Scanner**: Read/write safe GPIOs (digital, ADC voltage, capacitive touch), scan `I2C (SCL=22, SDA=21)` with automatic address identification, and save local pin wiring notes.
- **2.4 GHz Wi-Fi & BLE Controls**: Scan nearby networks, save credentials to Flash for auto-reconnect, toggle SoftAP, and control/scan BLE radio.
- **Dual-Stack Serial Console**: Automatically separates `@WB:` protocol frames from normal firmware logs, with automatic fallback to native MicroPython REPL or raw serial terminal.

## License

Licensed under the [MIT License](./LICENSE).
