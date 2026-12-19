<p align="center">
  <img src="./assets/readme/zh-CN/hero.svg" width="100%" alt="ESP32 Workbench — AI Agent 桌面 WS2812B 16-LED 状态指示灯与 MicroPython/C++ 双固件硬件工作台">
</p>

<p align="center">
  <strong>一块 16 颗 WS2812B 的桌面信标，显示 AI 编程助手正在做什么，并附带一套本地 ESP32 硬件工作台。</strong>
</p>

<p align="center">
  <a href="./LICENSE"><img alt="许可证：MIT" src="https://img.shields.io/badge/license-MIT-22c55e"></a>
  <img alt="开发板：ESP32" src="https://img.shields.io/badge/board-ESP32-3b82f6">
  <img alt="固件：MicroPython 或 C++" src="https://img.shields.io/badge/firmware-MicroPython%20%7C%20C%2B%2B-f59e0b">
  <img alt="平台：Windows" src="https://img.shields.io/badge/platform-Windows-64748b">
  <img alt="需要 Python 3.10 或更高版本" src="https://img.shields.io/badge/python-3.10%2B-3776AB">
</p>

<p align="center">
  <a href="./README.md">English</a> | <strong>简体中文</strong>
</p>

<p align="center">
  <a href="#快速开始">快速开始</a> ·
  <a href="#灯效语义与优先级">灯效语义</a> ·
  <a href="#接入-ai-agent-hooks">接入 AI Agent</a> ·
  <a href="#硬件工作台能力">硬件工作台</a> ·
  <a href="#常见问题">常见问题</a> ·
  <a href="./protocol.md">ESPWB/1 协议</a>
</p>

<table>
  <tr>
    <td align="center" width="50%">
      <img src="./assets/readme/photos/esp32-dev-board.jpg" width="240" alt="常见 ESP32 开发板的参考照片：金属屏蔽模块、排针、Micro-USB，以及 EN 和 BOOT 按键。不是本项目组装好的实物。">
      <br>
      <sub>常见 ESP32 开发板</sub>
    </td>
    <td align="center" width="50%">
      <img src="./assets/readme/photos/ws2812-16-led-ring.jpg" width="240" alt="Adafruit NeoPixel 灯环的参考照片，上面是 16 颗 WS2812 5050 灯珠。不是本项目组装好的实物。">
      <br>
      <sub>16 颗 WS2812 灯环</sub>
    </td>
  </tr>
</table>

<p align="center">
  <em>这是本项目所用那一类开发板和 16 颗可寻址灯环的参考照片，不是本仓库组装好的实物，也没有展示五种灯效。</em><br>
  开发板：<a href="https://commons.wikimedia.org/wiki/User:Edwiyanto">Edwiyanto</a> 的 <a href="https://commons.wikimedia.org/wiki/File:ESP32.jpg">“ESP32”</a>，<a href="https://creativecommons.org/licenses/by-sa/4.0/deed.zh">CC BY-SA 4.0</a>。
  灯环：<a href="https://www.sparkfun.com/products/12664">SparkFun Electronics</a> 的 <a href="https://commons.wikimedia.org/wiki/File:12664-01a.jpg">“NeoPixel Ring — 16 × WS2812”</a>，<a href="https://creativecommons.org/licenses/by/2.0/deed.zh">CC BY 2.0</a>。
  灯环原图标注的是 WS2812；本仓库固件驱动的是同一类 16 颗灯环，写为 WS2812B。
  <a href="./assets/readme/photos/CREDITS.md">图片署名</a>。
</p>

---

## 它解决什么问题

当你在桌面同时开着 **Antigravity、Codex、Cursor** 并行跑任务时，切屏干别的事很容易错过「卡在权限确认」「任务已完成」或「中途报错」。**ESP32 Workbench** 通过本地轻量守护进程监听 Agent 生命周期 Hook 与系统通知，经 USB 串口实时驱动桌面上的 16 颗 WS2812B 环形灯带——**完全本地运行、零云端依赖、插电即用**。

## 灯效语义与优先级

高优先级状态始终独占整环；同优先级存在多个活跃 Agent 时，每 **3.5 秒** 自动轮播。切回对应 IDE / 终端窗口后，「已完成」自动消除；「待授权」与「报错」绝不因切窗误消，直到你真正回应或手动清除。

<p align="center">
  <img src="./assets/readme/zh-CN/state-matrix.svg" width="100%" alt="五级优先级灯效语义：P4 报错红双闪、P3 待授权旋转警示加白红点、P2 完成 3.6 秒双闪且切窗自动已读、P1 进行中彗星追逐、P0 空闲变色呼吸">
</p>

| 优先级 | 状态 | 灯环表现 | 解除方式 |
| :---: | :--- | :--- | :--- |
| **P4** | 报错 / 异常中断 (`error`) | 独立鲜红双拍闪烁 | 回应 Agent、发起新交互或在网页手动清除 |
| **P3** | 待授权 / 待回答 (`needs_action`) | Agent 主色旋转警示 + 白/红光点 | 授权、回答问题或在网页手动清除（切窗不消） |
| **P2** | 任务已完成 (`completed`) | Agent 主色每 3.6 秒柔和双闪 + 微弱底光 | 切回对应软件窗口（或已聚焦后键鼠操作）自动已读 |
| **P1** | 正在运行 (`running`) | Agent 主色平滑彗星追逐 | 任务结束，或孤儿任务超时自动归位 |
| **P0** | 空闲 / 断连兜底 (`idle`) | 缓慢相近色渐变呼吸 | 拔掉 USB 或关闭 PC 服务 12 秒后自动接管 |

**默认 Agent 配色**（可在网页控制台自定义色板与开关）：`Antigravity` `#147dff` · `Codex` `#a82aff` · `Cursor` `#ffc300` · `Grok Bot` `#ff7300`（默认关闭，按需勾选）。

## 零云端本地链路

<p align="center">
  <img src="./assets/readme/zh-CN/architecture.svg" width="100%" alt="零云端本地链路架构：AI Agent 钩子与系统通知经 127.0.0.1:8765 本地守护进程与 ESPWB/1 USB 串口驱动 ESP32 双固件及 IO14 16 颗灯环">
</p>

所有通信仅发生在 `127.0.0.1:8765` 与本机 USB 串口之间，不连接任何第三方服务器，不上传会话内容。

## 快速开始

### 1. 硬件准备

- **开发板**：ESP32 开发板（默认引脚图对应 `ESP32-WROOM-32D`；两套固件上报的板型是 `yurobot-esp32-ez`；兼容常见 ESP32 开发板）
- **灯环**：16 颗 WS2812B 环形灯带，信号线默认接 **`IO14`**（可在网页控制台修改并写入 Flash/NVS 断电记忆）
- **串口**：[`ESPWB/1`](./protocol.md)，波特率 **115200**
- **系统**：Python 3.10+（`pyproject.toml` 依赖 `pyserial`）。Windows 额外支持切窗自动已读、Toast 通知兜底与无黑窗开机自启

标题下方的两张照片是常见 ESP32 开发板和 16 颗 WS2812 灯环的参考图，不是本项目组装好的实物。出处和许可证见 [assets/readme/photos/CREDITS.md](./assets/readme/photos/CREDITS.md)。

<p align="center">
  <img src="./assets/readme/zh-CN/wiring.svg" width="100%" alt="信号示意图：主机以 115200 波特率 USB 串口连接 ESP32，GPIO14（IO14）作为 16 颗 WS2812B 灯环的信号线。灯环供电和电平转换未作规定。">
</p>

这张图只画了仓库里写明的连接：灯环**信号线**接 **IO14**。依据是 `firmware/micropython/main.py`、`firmware/cpp-arduino/src/main.cpp` 和 `data/pin_notes.json`。灯环的供电、地线和电平转换没有写在仓库里。

### 2. 烧录固件（MicroPython / C++ 二选一）

两种固件共用同一套 [`ESPWB/1`](./protocol.md) 串口协议与全部 5 种 AI 灯效，均内置 Flash/NVS 断电记忆。如果守护进程已经占用 COM 口，先打开 `http://127.0.0.1:8765`，点击顶部 **「释放串口」** 再烧录。烧完后点击 **「恢复自动回连」**。

#### MicroPython

仓库里的板端程序是脚本 [`firmware/micropython/main.py`](./firmware/micropython/main.py)。这里没有附带 MicroPython 芯片固件，也没有 esptool 命令行。`host/server.py` 只是把 `esptool` 和 `mpremote` 记为需要先让出串口的烧录工具。

1. 用你现有的工具，给 ESP32 烧入一份标准 MicroPython。
2. 把 `firmware/micropython/main.py` 复制到板载文件系统根目录并复位。启动时它会打印一行以 `ESP32 Workbench Agent READY` 开头的日志，并创建 `LedRingController(pin=14, num_leds=16)`。

#### C++（Arduino / PlatformIO）

打开 [`firmware/cpp-arduino/`](./firmware/cpp-arduino/)，上传其中的 `esp32dev` 环境。工程文件是 `platformio.ini`：

| 设置 | 值 |
| --- | --- |
| environment | `esp32dev` |
| platform | `espressif32` |
| board | `esp32dev` |
| framework | `arduino` |
| 监视波特率 | `115200` |
| 上传波特率 | `460800` |
| 库 | `bblanchon/ArduinoJson@^7.2.0`、`adafruit/Adafruit NeoPixel@^1.12.3` |

[`firmware/cpp-arduino/src/main.cpp`](./firmware/cpp-arduino/src/main.cpp) 调用 `Serial.begin(115200)`，灯珠引脚为 `14`，数量为 `16`。本仓库没有写 PlatformIO 或 Arduino CLI 的具体命令，也没有发布编译好的 `.bin`。

### 3. 启动本地后台与控制台

在 Windows 上，装进 `start-daemon.vbs` 会去找的虚拟环境（`.venv\Scripts\pythonw.exe`）：

```bat
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e .
.venv\Scripts\python.exe -m host.server
```

浏览器打开 `http://127.0.0.1:8765`，扫描串口并连接，然后用页面上的预览把 5 种灯效直接点亮。亮度和周期可以写入 Flash。

在其他系统上，用 Python 3.10+ 的虚拟环境跑同一个入口。仓库里的 `.vbs`、`.bat`、`.ps1` 是 Windows 启动脚本。

```bash
python -m venv .venv
pip install -e .
python -m host.server
```

**Windows 日常无感运行**：

- 运行 `start-daemon.vbs`：用 `.venv\Scripts\pythonw.exe -m host.server` 静默驻留（无黑窗）。守护进程每 2.5 秒尝试重连 USB。
- 运行 `install-autostart.ps1`：在当前用户的「启动」文件夹写入快捷方式 `ESP32-AI-Indicator.lnk`。运行 `uninstall-autostart.ps1` 会删掉这个快捷方式。
- 运行 `start-workbench.bat`：打开网页控制台。如果 `http://127.0.0.1:8765` 还没在听，它会先启动守护进程。

## 接入 AI Agent Hooks

把 `hooks/report_event.py` 挂到你的 AI 工具 Hook 配置里。脚本是 Fail-Open 的：本地守护进程没启动时，Hook 以退出码 0 结束，不会挡住 Agent。

下面只保留一个已启用的 Agent，以及标记「开始」和「结束」的两个事件。Antigravity 的完整示例、Codex / Cursor 的 `--agent` 取值，以及事件对照表在 [docs/agent-hooks.zh-CN.md](./docs/agent-hooks.zh-CN.md)。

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

同理可为 Codex（`--agent codex`）与 Cursor（`--agent cursor`）配置 Hook。在 Windows 上，某个工具没有发出 Hook 时，守护进程还会以只读模式读取系统通知记录作为补充。

## 硬件工作台能力

除 AI 状态指示灯外，浏览器控制台同时是一套免安装的本地 ESP32 调试台：

- **硬件总览与 RTC 校时**：实时读取芯片型号、主频、RAM/Flash 水位、内核温度与 MAC，一键同步电脑时间或经 Wi-Fi 执行 NTP 校时。
- **交互式引脚图与 I2C 探测**：可视化点选安全暴露 GPIO 读写数字电平、ADC 电压与电容触摸，一键扫描 `I2C (SCL=22, SDA=21)` 自动识别常见传感器地址，并本地标注各引脚外接设备。
- **2.4 GHz Wi-Fi 与 BLE 调试**：扫描周边热点、配网（支持 Flash 记忆自动回连）、开关板载 SoftAP，以及控制 BLE 射频与扫描周边蓝牙设备。
- **双架构串口终端**：自动分流 `@WB:` 协议帧与普通 `print` / `Serial.println` 日志，未烧录协议固件时也能以 MicroPython 原生 REPL 或纯串口模式连接。

## 常见问题

**烧录工具打不开 COM 口。**  
守护进程每 2.5 秒重试 USB。点击顶部 **「释放串口」**，它会断开并暂停自动回连，把口让给 `esptool` 或 `mpremote`。烧录完成后点击 **「恢复自动回连」**。

**灯环一直停在空闲呼吸。**  
板子连续 12 秒收不到 `ai.sync` 心跳就会进入空闲（`heartbeat_timeout_ms`，默认 `12000`），拔掉 USB 或关掉主机服务也是这条路径。先确认守护进程在跑、串口已连接、Hook 真的触发了。网页控制台可以不连真实 Agent，直接预览全部 5 种灯效。

**切回编辑器，灯没有灭。**  
切窗只会清掉 `completed`。`needs_action` 和 `error` 会一直留着，直到你回应、发起新的运行，或在网页里手动清除。孤立的 `running` 在 `running_stale_sec`（默认 `1200` 秒）后回到空闲。这个超时不会清掉 `needs_action`、`error` 或 `completed`。

**固件下载在哪里？**  
固件就是源码树里的 `firmware/micropython/main.py` 或 `firmware/cpp-arduino/`。这个仓库没有 GitHub Release，也没有可下载的 `.bin`。`pyproject.toml` 里的 `0.1.0` 是 Python 包版本。

**页面不在 8765 端口。**  
`host/server.py` 监听 `ESP32_WB_HOST`（默认 `127.0.0.1`）和 `ESP32_WB_PORT`（默认 `8765`）。

## 许可证

本项目基于 [MIT 许可证](./LICENSE) 开源。
