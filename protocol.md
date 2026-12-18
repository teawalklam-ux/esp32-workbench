# ESPWB/1 统一串口调试协议规范

为了同时兼容 **MicroPython** 与 **C++ (Arduino / PlatformIO / ESP-IDF)** 固件，工作台采用极简、行分隔的 JSON-over-Serial 协议 `ESPWB/1`（波特率默认 `115200`）。

## 帧格式

- **PC -> ESP32 请求帧**：单行以 `@WB:` 开头、`\n` 结尾
  ```text
  @WB:{"id":1,"cmd":"sys.info","args":{}}
  ```
- **ESP32 -> PC 应答帧**：单行以 `@WB:` 开头、`\n` 结尾
  ```text
  @WB:{"id":1,"ok":true,"data":{"protocol":"ESPWB/1","runtime":"micropython",...}}
  ```
- 普通日志行（不以 `@WB:` 开头）会原样进入工作台「串口终端」视图，不会干扰协议通信。

## 核心指令集（MicroPython 与 C++ 双固件保持一致）

| 指令 `cmd` | 参数 `args` | 说明 |
|---|---|---|
| `ping` | `{}` | 协议握手，返回 `protocol`、`runtime`、`board`、`led_pin`、`led_mode` |
| `sys.info` | `{}` | 返回芯片型号、主频、Flash/FS、RAM、MAC、内核温度、运行时间、能力列表 |
| `sys.reboot` | `{}` | 软重启开发板 |
| `time.get` | `{}` | 读取 ESP32 板载 RTC 时间 |
| `time.set` | `{year,month,day,weekday,hour,minute,second}` | 由电脑写入当前系统时间到 RTC |
| `time.ntp` | `{host,tz_offset}` | 通过已连接 Wi-Fi 执行 NTP 校时 |
| `gpio.snapshot` | `{}` | 读取所有安全暴露引脚的电平、角色、ADC/Touch 能力 |
| `gpio.set` | `{pin,value}` | 控制输出电平（自动保护串口/Flash/Input-Only 引脚） |
| `gpio.read` | `{pin,mode}` | `mode`: `digital` / `adc` / `touch` |
| `i2c.scan` | `{scl,sda}` | 扫描 I2C 总线设备地址（默认 `SCL=22, SDA=21`） |
| `wifi.status` | `{}` | 返回 STA/AP 连接状态、IP、RSSI、MAC 及 Flash 已存自连信息 |
| `wifi.scan` | `{}` | 扫描周边 2.4GHz Wi-Fi 热点 |
| `wifi.connect` | `{ssid,password,timeout_s,remember}` | 连接 2.4GHz Wi-Fi，默认保存到 Flash 开机自动回连 |
| `wifi.disconnect` | `{}` | 断开当前 STA |
| `wifi.autoconnect` | `{auto_connect,forget,connect_now}` | 开关自动连网或清除已存 Wi-Fi 凭证 |
| `wifi.ap` | `{enable,ssid,password}` | 开关板载 SoftAP 热点 |
| `ble.status` / `ble.toggle` / `ble.scan` | `{active}` / `{duration_ms}` | 控制 BLE 射频与扫描周边蓝牙设备 |
| `led.get` / `led.set` | `{pin,num_leds,mode,brightness,double_blink_interval_ms,rotate_ms,heartbeat_timeout_ms,save,...}` | 读取/设置环形灯带配置（默认 `IO14`, `16 LED`, `mode="ai_indicator"`），`save=true` 时写入 Flash 断电记忆 |
| `ai.get` | `{}` | 查询 ESP32 当前 AI 状态灯实时态、心跳延迟与离线兜底状态 |
| `ai.sync` | `{state,items:[{agent,state,color:[r,g,b]}],rotate_ms,double_blink_interval_ms,heartbeat_timeout_ms,force_mode}` | PC 端状态变更或每 3 秒心跳推送；超时未收到心跳自动退回 `idle` 渐变呼吸，恢复通信后自动接管 |
