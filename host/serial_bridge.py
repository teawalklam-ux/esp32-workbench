import json
import re
import threading
import time
from collections import deque
from datetime import datetime
from typing import Any, Dict, List, Optional

import serial
import serial.tools.list_ports

USB_CHIP_HINTS = {
    0x1A86: "WCH CH340/CH341",
    0x10C4: "Silicon Labs CP210x",
    0x0403: "FTDI USB-UART",
    0x303A: "Espressif Native USB (ESP32-C3/S3)",
    0x2341: "Arduino USB",
}

KNOWN_I2C_DEVICES = {
    0x20: "PCF8574 / MCP23017 IO 扩展",
    0x23: "BH1750 光照传感器",
    0x27: "PCF8574 LCD1602 屏幕",
    0x29: "VL53L0X 激光测距 / TCS34725 颜色",
    0x38: "AHT20 温湿度传感器",
    0x39: "APDS-9960 手势传感器",
    0x3C: "SSD1306 / SH1106 OLED 屏幕",
    0x3D: "SSD1306 OLED 屏幕 (备选地址)",
    0x40: "INA219 电流检测 / PCA9685 舵机驱动",
    0x44: "SHT30 / SHT31 温湿度传感器",
    0x48: "ADS1115 ADC / TMP102 温度",
    0x58: "SGP30 空气质量 (eCO2/TVOC)",
    0x5A: "MLX90614 红外测温 / CCS811",
    0x68: "MPU6050 六轴陀螺仪 / DS3231 时钟",
    0x69: "MPU6050 (AD0=HIGH)",
    0x76: "BME280 / BMP280 温湿度气压",
    0x77: "BME280 / BMP280 (SDO=HIGH)",
}


def scan_serial_ports() -> List[Dict[str, Any]]:
    ports = []
    for p in serial.tools.list_ports.comports():
        chip = USB_CHIP_HINTS.get(p.vid, "")
        desc = p.description or ""
        likely = bool(chip) or bool(re.search(r"CH340|CP210|FTDI|ESP32|USB.*Serial|UART", desc, re.I))
        ports.append({
            "device": p.device,
            "description": desc,
            "hwid": p.hwid or "",
            "vid": f"0x{p.vid:04X}" if p.vid is not None else "",
            "pid": f"0x{p.pid:04X}" if p.pid is not None else "",
            "manufacturer": p.manufacturer or "",
            "chip_hint": chip or ("USB-Serial" if likely else "Serial Port"),
            "likely_esp32": likely,
        })
    ports.sort(key=lambda x: (not x["likely_esp32"], x["device"]))
    return ports


class PendingRPC:
    def __init__(self) -> None:
        self.event = threading.Event()
        self.response: Optional[Dict[str, Any]] = None


class SerialBridge:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._write_lock = threading.Lock()
        self._rpc_lock = threading.Lock()
        self._ser: Optional[serial.Serial] = None
        self._stop_evt = threading.Event()
        self._reader_thread: Optional[threading.Thread] = None

        self.port_name: str = ""
        self.baudrate: int = 115200
        self.connected: bool = False
        self.adapter_mode: str = "disconnected"  # disconnected | espwb | mpy_repl | raw_serial
        self.runtime: str = ""
        self.protocol: str = ""
        self.last_sys_info: Dict[str, Any] = {}
        self.boot_info: Dict[str, Any] = {}

        self._rpc_id: int = 0
        self._pending: Dict[int, PendingRPC] = {}
        self._logs: deque = deque(maxlen=400)
        self._log_seq: int = 0
        self._raw_tail: str = ""

    def _append_log(self, direction: str, text: str) -> None:
        with self._lock:
            self._log_seq += 1
            self._logs.append({
                "seq": self._log_seq,
                "ts": datetime.now().strftime("%H:%M:%S.%f")[:-3],
                "dir": direction,  # rx | tx | sys | wb
                "text": text,
            })

    def get_logs(self, since_seq: int = 0) -> Dict[str, Any]:
        with self._lock:
            items = [item for item in self._logs if item["seq"] > since_seq]
            return {"seq": self._log_seq, "items": items}

    def clear_logs(self) -> None:
        with self._lock:
            self._logs.clear()

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "connected": self.connected,
                "port": self.port_name,
                "baudrate": self.baudrate,
                "adapter_mode": self.adapter_mode,
                "runtime": self.runtime,
                "protocol": self.protocol,
                "sys_info": self.last_sys_info,
                "boot_info": self.boot_info,
            }

    def disconnect(self) -> Dict[str, Any]:
        with self._lock:
            self._stop_evt.set()
            ser = self._ser
            self._ser = None
            was_port = self.port_name
            self.connected = False
            self.adapter_mode = "disconnected"
            self.runtime = ""
            self.protocol = ""
            for p in self._pending.values():
                p.response = {"ok": False, "error": "Serial port disconnected"}
                p.event.set()
            self._pending.clear()
        if ser is not None:
            try:
                ser.close()
            except Exception:
                pass
        if self._reader_thread and self._reader_thread.is_alive():
            self._reader_thread.join(timeout=1.0)
        if was_port:
            self._append_log("sys", f"Disconnected from {was_port}")
        return self.get_status()

    def connect(self, port: str, baudrate: int = 115200, mode: str = "auto") -> Dict[str, Any]:
        if not port:
            raise ValueError("请先扫描并选择一个串口")
        self.disconnect()

        # Check if this port is an Espressif Native USB CDC/JTAG device (VID 0x303A, e.g. ESP32-C3/S3)
        is_native_usb = False
        for p_info in serial.tools.list_ports.comports():
            if p_info.device.upper() == port.upper() and p_info.vid == 0x303A:
                is_native_usb = True
                break

        ser = serial.Serial()
        ser.port = port
        ser.baudrate = int(baudrate)
        ser.timeout = 0.08
        ser.write_timeout = 1.5
        # Native USB-CDC/JTAG (ESP32-C3/S3) requires DTR=True to assert terminal ready without pulsing RTS reset
        ser.dtr = True if is_native_usb else False
        ser.rts = False
        try:
            ser.open()
        except Exception as exc:
            raise RuntimeError(f"无法打开串口 {port}: {exc}")

        with self._lock:
            self._ser = ser
            self.port_name = port
            self.baudrate = int(baudrate)
            self.connected = True
            self.adapter_mode = "detecting"
            self.runtime = ""
            self.protocol = ""
            self.last_sys_info = {}
            self.boot_info = {}
            self._raw_tail = ""
            self._stop_evt.clear()
            self._reader_thread = threading.Thread(target=self._read_loop, daemon=True)
            self._reader_thread.start()

        self._append_log("sys", f"Opened {port} @ {baudrate} bps (mode={mode})")

        # Allow CH340 auto-reset boot log to settle briefly before handshake
        time.sleep(0.35)
        if "ets " in self._raw_tail or "rst:" in self._raw_tail:
            time.sleep(1.35)

        if mode in ("auto", "espwb"):
            ping_ok = self._probe_espwb(attempts=3)
            if ping_ok:
                with self._lock:
                    self.adapter_mode = "espwb"
                    self.runtime = ping_ok.get("runtime", "unknown")
                    self.protocol = ping_ok.get("protocol", "ESPWB/1")
                self._append_log(
                    "sys",
                    f"ESPWB handshake OK -> runtime={self.runtime}, protocol={self.protocol}",
                )
                try:
                    info = self.rpc("sys.info", {}, timeout=3.0)
                    with self._lock:
                        self.last_sys_info = info
                except Exception as exc:
                    self._append_log("sys", f"sys.info warning: {exc}")
                return self.get_status()
            if mode == "espwb":
                self._append_log(
                    "sys",
                    "未收到 @WB 协议应答，已回落至纯串口模式（可检查固件是否集成 ESPWB Agent）",
                )

        if mode in ("auto", "mpy_repl"):
            if self._probe_mpy_repl(force_interrupt=(mode == "mpy_repl")):
                with self._lock:
                    self.adapter_mode = "mpy_repl"
                    self.runtime = "micropython"
                    self.protocol = "REPL"
                self._append_log("sys", "Detected native MicroPython REPL (no ESPWB agent loaded)")
                try:
                    info = self._mpy_repl_sys_info()
                    with self._lock:
                        self.last_sys_info = info
                except Exception as exc:
                    self._append_log("sys", f"REPL probe warning: {exc}")
                return self.get_status()

        with self._lock:
            self.adapter_mode = "raw_serial"
            self.runtime = "generic-serial"
            self.protocol = "RAW"
        self._append_log(
            "sys",
            "Connected in Raw Serial mode (compatible with any C++/Arduino/ESP-IDF firmware)",
        )
        return self.get_status()

    def _read_loop(self) -> None:
        buf = bytearray()
        while not self._stop_evt.is_set():
            ser = self._ser
            if ser is None or not ser.is_open:
                break
            try:
                chunk = ser.read(256)
            except Exception as exc:
                if not self._stop_evt.is_set():
                    self._append_log("sys", f"Serial read error: {exc}")
                    with self._lock:
                        self.connected = False
                        self.adapter_mode = "disconnected"
                break
            if not chunk:
                continue
            text_chunk = chunk.decode("utf-8", errors="replace")
            with self._lock:
                self._raw_tail = (self._raw_tail + text_chunk)[-1024:]
            buf.extend(chunk)
            while b"\n" in buf:
                idx = buf.index(b"\n")
                raw_line = bytes(buf[:idx]).rstrip(b"\r")
                del buf[: idx + 1]
                line = raw_line.decode("utf-8", errors="replace")
                self._handle_line(line)

    def _handle_line(self, line: str) -> None:
        if line.startswith("@WB:"):
            payload_str = line[4:].strip()
            try:
                msg = json.loads(payload_str)
            except Exception:
                self._append_log("rx", line)
                return
            req_id = msg.get("id")
            with self._lock:
                pending = self._pending.pop(req_id, None)
            if pending is not None:
                pending.response = msg
                pending.event.set()
            else:
                self._append_log("wb", payload_str)
            return

        if line:
            self._parse_boot_hints(line)
            self._append_log("rx", line)

    def _parse_boot_hints(self, line: str) -> None:
        with self._lock:
            m_rst = re.search(r"rst:(0x[0-9a-fA-F]+)\s*\(([^)]+)\),boot:(0x[0-9a-fA-F]+)\s*\(([^)]+)\)", line)
            if m_rst:
                self.boot_info["reset_code"] = m_rst.group(1)
                self.boot_info["reset_reason"] = m_rst.group(2)
                self.boot_info["boot_code"] = m_rst.group(3)
                self.boot_info["boot_mode"] = m_rst.group(4)
            m_mode = re.search(r"mode:(\w+),\s*clock div:(\d+)", line)
            if m_mode:
                self.boot_info["flash_mode"] = m_mode.group(1)
                self.boot_info["clock_div"] = m_mode.group(2)
            if "MicroPython" in line:
                self.boot_info["banner"] = line.strip()

    def _probe_espwb(self, attempts: int = 3) -> Optional[Dict[str, Any]]:
        for attempt in range(attempts):
            try:
                res = self.rpc("ping", {}, timeout=1.1)
                if res and res.get("pong"):
                    return res
            except Exception:
                if attempt < attempts - 1:
                    time.sleep(0.45)
        return None

    def _probe_mpy_repl(self, force_interrupt: bool = False) -> bool:
        if ">>>" in self._raw_tail:
            return True
        if not force_interrupt:
            self.write_raw("\r\n", log=False)
            time.sleep(0.25)
            return ">>>" in self._raw_tail
        self.write_raw("\x03\x03\r\n", log=False)
        time.sleep(0.35)
        return ">>>" in self._raw_tail

    def _mpy_repl_sys_info(self) -> Dict[str, Any]:
        # Lightweight single-line probe for stock MicroPython boards without agent
        code = (
            "import gc,os,sys,esp,machine,network;gc.collect();"
            "st=os.statvfs('/');uid=':'.join('%02x'%b for b in machine.unique_id());"
            "import json;print('@WB:'+json.dumps({'id':999999,'ok':True,'data':{"
            "'protocol':'REPL','runtime':'micropython','chip':'ESP32',"
            "'runtime_version':sys.version,'cpu_mhz':machine.freq()//1000000,"
            "'flash_bytes':esp.flash_size(),'fs_total_bytes':st[0]*st[2],"
            "'fs_free_bytes':st[0]*st[3],'ram_free_bytes':gc.mem_free(),"
            "'ram_alloc_bytes':gc.mem_alloc(),'ram_total_bytes':gc.mem_free()+gc.mem_alloc(),"
            "'mac':uid}}))\r\n"
        )
        pending = PendingRPC()
        with self._lock:
            self._pending[999999] = pending
        self.write_raw(code, log=False)
        if not pending.event.wait(2.0):
            with self._lock:
                self._pending.pop(999999, None)
            raise TimeoutError("REPL info timeout")
        resp = pending.response or {}
        return resp.get("data", {})

    def write_raw(self, data: str, log: bool = True) -> None:
        ser = self._ser
        if ser is None or not ser.is_open:
            raise RuntimeError("串口未连接")
        with self._write_lock:
            ser.write(data.encode("utf-8"))
            ser.flush()
        if log:
            self._append_log("tx", data.rstrip("\r\n"))

    def pulse_reset(self) -> None:
        ser = self._ser
        if ser is None or not ser.is_open:
            raise RuntimeError("串口未连接")
        with self._write_lock:
            ser.dtr = False
            ser.rts = True
            time.sleep(0.1)
            ser.rts = False
        self._append_log("sys", "Hardware RTS reset pulse sent")

    def rpc(self, cmd: str, args: Optional[Dict[str, Any]] = None, timeout: float = 5.0) -> Dict[str, Any]:
        with self._rpc_lock:
            ser = self._ser
            if ser is None or not ser.is_open:
                raise RuntimeError("请先手动扫描并连接开发板串口")

            pending = PendingRPC()
            with self._lock:
                self._rpc_id += 1
                req_id = self._rpc_id
                self._pending[req_id] = pending

            payload = json.dumps({"id": req_id, "cmd": cmd, "args": args or {}}, separators=(",", ":"))
            frame = ("@WB:" + payload + "\n").encode("utf-8")
            try:
                with self._write_lock:
                    if len(frame) <= 64:
                        ser.write(frame)
                        ser.flush()
                    else:
                        # Pace >64B writes so ESP32 UART0 RX FIFO never overflows during NeoPixel RMT writes
                        for off in range(0, len(frame), 64):
                            ser.write(frame[off : off + 64])
                            ser.flush()
                            if off + 64 < len(frame):
                                time.sleep(0.008)
            except Exception as exc:
                with self._lock:
                    self._pending.pop(req_id, None)
                raise RuntimeError(f"串口写入失败: {exc}")

            if not pending.event.wait(timeout):
                with self._lock:
                    self._pending.pop(req_id, None)
                raise TimeoutError(f"指令 {cmd} 响应超时 ({timeout}s)")

            resp = pending.response or {}
            if not resp.get("ok"):
                raise RuntimeError(resp.get("error") or f"指令 {cmd} 执行失败")

            data = resp.get("data") or {}
            if cmd == "i2c.scan" and "devices" in data:
                for d in data["devices"]:
                    dec = d.get("dec", -1)
                    d["guess"] = KNOWN_I2C_DEVICES.get(dec, "未知 I2C 设备")
            if cmd == "sys.info":
                with self._lock:
                    self.last_sys_info = data
            return data
