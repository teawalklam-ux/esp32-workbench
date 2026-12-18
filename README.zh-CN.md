<p align="center">
  <img src="./assets/readme/zh-CN/hero.svg" width="100%" alt="ESP32 Workbench — AI Agent 桌面 WS2812B 16-LED 状态指示灯与 MicroPython/C++ 双固件硬件工作台">
</p>

<p align="center">
  <strong>把一块 ESP32 + 16 颗 WS2812B 灯环变成 AI 编程助手的桌面物理状态灯，同时提供免依赖的浏览器硬件工作台。</strong>
</p>

<p align="center">
  <a href="./README.md">English</a> | <strong>简体中文</strong>
</p>

<p align="center">
  <a href="#快速开始">快速开始</a> ·
  <a href="#灯效语义与优先级">灯效语义</a> ·
  <a href="#接入-ai-agent-hooks">接入 AI Agent</a> ·
  <a href="#硬件工作台能力">硬件工作台</a> ·
  <a href="./protocol.md">ESPWB/1 协议</a>
</p>

---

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

- **开发板**：ESP32 开发板（默认引脚图对应 `ESP32-WROOM-32D`，兼容常见 ESP32 开发板）
- **灯环**：16 颗 WS2812B 环形灯带，信号线默认接 **`IO14`**（可在网页控制台修改并写入 Flash/NVS 断电记忆）
- **系统**：Python 3.10+（Windows 支持切窗自动已读、Toast 通知兜底与无黑窗开机自启）

### 2. 烧录固件（MicroPython / C++ 二选一）

两种固件共用同一套 [`ESPWB/1`](./protocol.md) 串口协议与全部 5 种 AI 灯效，均内置 Flash/NVS 断电记忆：

- **MicroPython（即插即用）**：开发板刷入标准 MicroPython 固件后，将 `firmware/micropython/main.py` 上传至板载根目录并复位。
- **C++ (Arduino)**：使用对应的 Arduino / PlatformIO 工具链打开 `firmware/cpp-arduino/` 执行编译与上传。

### 3. 启动本地后台与控制台

```bash
python -m venv .venv
pip install -e .
python -m host.server
```

浏览器打开 `http://127.0.0.1:8765`，即可扫描串口、一键实机测试 5 种灯效并调整亮度与周期。

**Windows 日常无感运行**：

- 双击 `start-daemon.vbs`：以 `pythonw.exe` 静默驻留后台（无黑窗，插拔 USB 自动每 2.5 秒重连）。
- 右键运行 `install-autostart.ps1`：加入 Windows 开机自启（卸载运行 `uninstall-autostart.ps1`）。
- 双击 `start-workbench.bat`：按需打开网页控制台；烧录新固件前在顶部点击 **「释放串口」** 即可让出 COM 口。

## 接入 AI Agent Hooks

将随仓库提供的轻量化 Fail-Open 转发脚本 `hooks/report_event.py` 挂载到你的 AI 工具 Hook 配置中（即使后台未启动也直接放行，绝不阻塞 Agent）：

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

> 同理可为 Codex（`--agent codex`）与 Cursor（`--agent cursor`）配置 Hook；在 Windows 上还会自动以只读模式监听系统通知数据库作为未触发 Hook 时的补充兜底。

## 硬件工作台能力

除 AI 状态指示灯外，浏览器控制台同时是一套免安装的本地 ESP32 调试台：

- **硬件总览与 RTC 校时**：实时读取芯片型号、主频、RAM/Flash 水位、内核温度与 MAC，一键同步电脑时间或经 Wi-Fi 执行 NTP 校时。
- **交互式引脚图与 I2C 探测**：可视化点选安全暴露 GPIO 读写数字电平、ADC 电压与电容触摸，一键扫描 `I2C (SCL=22, SDA=21)` 自动识别常见传感器地址，并本地标注各引脚外接设备。
- **2.4 GHz Wi-Fi 与 BLE 调试**：扫描周边热点、配网（支持 Flash 记忆自动回连）、开关板载 SoftAP，以及控制 BLE 射频与扫描周边蓝牙设备。
- **双架构串口终端**：自动分流 `@WB:` 协议帧与普通 `print` / `Serial.println` 日志，未烧录协议固件时也能以 MicroPython 原生 REPL 或纯串口模式连接。

## 许可证

本项目基于 [MIT 许可证](./LICENSE) 开源。
