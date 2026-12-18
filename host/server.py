import json
import mimetypes
import os
import threading
import time
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from host.agent_monitor import AgentMonitor
from host.serial_bridge import SerialBridge, scan_serial_ports

ROOT_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT_DIR / "web"
DATA_DIR = ROOT_DIR / "data"
PIN_NOTES_FILE = DATA_DIR / "pin_notes.json"
WB_CONFIG_FILE = DATA_DIR / "workbench_config.json"
AI_CONFIG_FILE = DATA_DIR / "ai_config.json"

DEFAULT_PIN_NOTES = {
    "14": {"device": "WS2812B 16颗环形灯带 (AI指示灯)", "bus": "RMT/NeoPixel", "note": "信号线接 IO14"},
    "2": {"device": "板载蓝色状态灯", "bus": "GPIO", "note": "ESP32-EZ 板载 IO2 LED"},
    "21": {"device": "I2C 数据线 (SDA)", "bus": "I2C", "note": "底板右下角 4P I2C 口"},
    "22": {"device": "I2C 时钟线 (SCL)", "bus": "I2C", "note": "底板右下角 4P I2C 口"},
}

DEFAULT_WB_CONFIG = {
    "auto_connect": True,
    "serial_paused": False,
    "last_port": "",
    "baudrate": 115200,
    "mode": "auto",
}

bridge = SerialBridge()
monitor = AgentMonitor(AI_CONFIG_FILE)
notes_lock = threading.Lock()
cfg_lock = threading.Lock()


def load_pin_notes():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not PIN_NOTES_FILE.exists():
        PIN_NOTES_FILE.write_text(json.dumps(DEFAULT_PIN_NOTES, ensure_ascii=False, indent=2), encoding="utf-8")
        return dict(DEFAULT_PIN_NOTES)
    try:
        return json.loads(PIN_NOTES_FILE.read_text(encoding="utf-8"))
    except Exception:
        return dict(DEFAULT_PIN_NOTES)


def save_pin_notes(notes):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    PIN_NOTES_FILE.write_text(json.dumps(notes, ensure_ascii=False, indent=2), encoding="utf-8")


def load_wb_config():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    cfg = dict(DEFAULT_WB_CONFIG)
    if WB_CONFIG_FILE.exists():
        try:
            raw = json.loads(WB_CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                cfg.update(raw)
        except Exception:
            pass
    else:
        WB_CONFIG_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return cfg


def save_wb_config(cfg):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    WB_CONFIG_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


wb_config = load_wb_config()


class AutoSyncSupervisor:
    """Maintains plug-and-play serial auto-reconnect and pushes AI status + heartbeats to ESP32."""

    def __init__(self) -> None:
        self._stop_evt = threading.Event()
        self._wake_evt = threading.Event()
        self._lock = threading.Lock()
        self._last_pushed_version = -1
        self._last_sync_at = 0.0
        self._last_reconnect_attempt = 0.0
        self._last_esp_ai: dict = {}
        self._last_sync_error: str = ""
        self._thread = threading.Thread(target=self._run, name="AutoSyncSupervisor", daemon=True)
        self._thread.start()

    def trigger_now(self) -> None:
        self._wake_evt.set()

    def stop(self) -> None:
        self._stop_evt.set()
        self._wake_evt.set()
        if self._thread.is_alive():
            self._thread.join(timeout=1.5)

    def get_meta(self) -> dict:
        with cfg_lock:
            cfg = dict(wb_config)
        with self._lock:
            return {
                "auto_connect": bool(cfg.get("auto_connect", True)),
                "serial_paused": bool(cfg.get("serial_paused", False)),
                "last_port": cfg.get("last_port", ""),
                "baudrate": int(cfg.get("baudrate", 115200)),
                "last_sync_age_ms": int((time.time() - self._last_sync_at) * 1000) if self._last_sync_at else None,
                "last_sync_error": self._last_sync_error,
                "esp_ai": dict(self._last_esp_ai),
            }

    def _try_auto_connect(self) -> None:
        with cfg_lock:
            auto_conn = bool(wb_config.get("auto_connect", True))
            paused = bool(wb_config.get("serial_paused", False))
            last_port = str(wb_config.get("last_port", "") or "").strip()
            baudrate = int(wb_config.get("baudrate", 115200))
            mode = str(wb_config.get("mode", "auto"))

        if not auto_conn or paused or bridge.connected:
            return
        now = time.time()
        if now - self._last_reconnect_attempt < 2.5:
            return
        self._last_reconnect_attempt = now

        ports = scan_serial_ports()
        if not ports:
            return
        target = ""
        if last_port and any(p["device"].upper() == last_port.upper() for p in ports):
            target = last_port
        else:
            likely = [p["device"] for p in ports if p.get("likely_esp32")]
            if len(likely) == 1:
                target = likely[0]
        if not target:
            return

        try:
            st = bridge.connect(target, baudrate=baudrate, mode=mode)
            if st.get("connected"):
                with cfg_lock:
                    wb_config["last_port"] = target
                    save_wb_config(wb_config)
                with self._lock:
                    self._last_pushed_version = -1
                    self._last_sync_error = ""
                # Sync host clock once on reconnect so ESP32 RTC stays accurate
                if st.get("adapter_mode") == "espwb":
                    try:
                        now_dt = datetime.now()
                        bridge.rpc(
                            "time.set",
                            {
                                "year": now_dt.year,
                                "month": now_dt.month,
                                "day": now_dt.day,
                                "weekday": now_dt.weekday(),
                                "hour": now_dt.hour,
                                "minute": now_dt.minute,
                                "second": now_dt.second,
                            },
                            timeout=2.0,
                        )
                    except Exception:
                        pass
        except Exception as exc:
            with self._lock:
                self._last_sync_error = str(exc)

    def _push_ai_sync_if_needed(self) -> None:
        if not bridge.connected or bridge.adapter_mode != "espwb":
            return
        ver = monitor.get_version()
        now = time.time()
        need_push = (ver != self._last_pushed_version) or ((now - self._last_sync_at) >= 3.0)
        if not need_push:
            return

        payload = monitor.build_esp_sync_payload()
        try:
            res = bridge.rpc("ai.sync", payload, timeout=2.5)
            with self._lock:
                self._last_pushed_version = ver
                self._last_sync_at = time.time()
                self._last_esp_ai = res
                self._last_sync_error = ""
        except Exception as exc:
            msg = str(exc)
            with self._lock:
                self._last_sync_error = msg
            if "写入失败" in msg or "未连接" in msg or "ClearCommError" in msg or "PermissionError" in msg:
                bridge.disconnect()

    def _run(self) -> None:
        while not self._stop_evt.is_set():
            try:
                if not bridge.connected:
                    self._try_auto_connect()
                if bridge.connected:
                    self._push_ai_sync_if_needed()
            except Exception:
                pass
            self._wake_evt.wait(timeout=0.35)
            self._wake_evt.clear()


supervisor = AutoSyncSupervisor()


class WorkbenchHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        pass

    def _send_json(self, payload, status=HTTPStatus.OK):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self):
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def _serve_static(self, rel_path: str):
        if rel_path in ("", "/"):
            rel_path = "index.html"
        rel_path = rel_path.lstrip("/")
        target = (WEB_DIR / rel_path).resolve()
        if not str(target).startswith(str(WEB_DIR.resolve())) or not target.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "Not Found")
            return
        ctype, _ = mimetypes.guess_type(str(target))
        if not ctype:
            ctype = "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        data = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        try:
            if path == "/api/ports":
                self._send_json({"ok": True, "ports": scan_serial_ports()})
                return
            if path == "/api/status":
                self._send_json({
                    "ok": True,
                    "status": bridge.get_status(),
                    "auto_sync": supervisor.get_meta(),
                    "host_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                })
                return
            if path == "/api/ai/status":
                self._send_json({
                    "ok": True,
                    "ai": monitor.get_snapshot(),
                    "auto_sync": supervisor.get_meta(),
                    "connected": bridge.connected,
                })
                return
            if path == "/api/logs":
                since = int((qs.get("since") or ["0"])[0])
                self._send_json({"ok": True, **bridge.get_logs(since)})
                return
            if path == "/api/pin-notes":
                with notes_lock:
                    self._send_json({"ok": True, "notes": load_pin_notes()})
                return
            if path.startswith("/api/"):
                self._send_json({"ok": False, "error": "Unknown endpoint"}, HTTPStatus.NOT_FOUND)
                return
            self._serve_static(path)
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            body = self._read_json_body()
            if path == "/api/connect":
                port = body.get("port", "")
                baudrate = int(body.get("baudrate", 115200))
                mode = body.get("mode", "auto")
                with cfg_lock:
                    wb_config["serial_paused"] = False
                    if port:
                        wb_config["last_port"] = port
                    wb_config["baudrate"] = baudrate
                    wb_config["mode"] = mode
                    save_wb_config(wb_config)
                status = bridge.connect(port, baudrate=baudrate, mode=mode)
                supervisor.trigger_now()
                self._send_json({"ok": True, "status": status, "auto_sync": supervisor.get_meta()})
                return
            if path == "/api/disconnect":
                # Manual disconnect pauses auto-reconnect so flashing tools (esptool/mpremote) aren't interrupted
                pause = bool(body.get("pause_auto", True))
                with cfg_lock:
                    if pause:
                        wb_config["serial_paused"] = True
                        save_wb_config(wb_config)
                status = bridge.disconnect()
                self._send_json({"ok": True, "status": status, "auto_sync": supervisor.get_meta()})
                return
            if path == "/api/serial/autoconnect":
                with cfg_lock:
                    if "auto_connect" in body:
                        wb_config["auto_connect"] = bool(body["auto_connect"])
                    if "serial_paused" in body:
                        wb_config["serial_paused"] = bool(body["serial_paused"])
                    if "last_port" in body and body["last_port"]:
                        wb_config["last_port"] = str(body["last_port"])
                    paused_now = bool(wb_config.get("serial_paused", False))
                    save_wb_config(wb_config)
                if paused_now and bridge.connected:
                    bridge.disconnect()
                else:
                    supervisor.trigger_now()
                self._send_json({
                    "ok": True,
                    "status": bridge.get_status(),
                    "auto_sync": supervisor.get_meta(),
                })
                return
            if path == "/api/ai/event":
                snap = monitor.ingest_hook_event(body)
                supervisor.trigger_now()
                self._send_json({"ok": True, "ai": snap})
                return
            if path == "/api/ai/config":
                snap = monitor.update_config(body)
                supervisor.trigger_now()
                self._send_json({"ok": True, "ai": snap})
                return
            if path == "/api/ai/test":
                agent = str(body.get("agent", "antigravity"))
                state = str(body.get("state", "idle"))
                reason = str(body.get("reason", "工作台一键测试灯效"))
                snap = monitor.set_manual_state(agent, state, reason=reason)
                if bridge.connected and bridge.adapter_mode == "espwb":
                    try:
                        # Ensure ESP32 is in ai_indicator mode when testing AI effects
                        bridge.rpc("ai.sync", {**monitor.build_esp_sync_payload(), "force_mode": True}, timeout=2.5)
                    except Exception:
                        pass
                supervisor.trigger_now()
                self._send_json({"ok": True, "ai": snap})
                return
            if path == "/api/ai/clear":
                agent = str(body.get("agent", "all"))
                snap = monitor.clear_agent(agent)
                supervisor.trigger_now()
                self._send_json({"ok": True, "ai": snap})
                return
            if path == "/api/rpc":
                cmd = body.get("cmd", "")
                args = body.get("args") or {}
                timeout = float(body.get("timeout", 6.0))
                if cmd in ("wifi.connect", "wifi.scan", "ble.scan", "time.ntp"):
                    timeout = max(timeout, 15.0)
                data = bridge.rpc(cmd, args, timeout=timeout)
                self._send_json({"ok": True, "data": data})
                return
            if path == "/api/time/sync-pc":
                now = datetime.now()
                data = bridge.rpc(
                    "time.set",
                    {
                        "year": now.year,
                        "month": now.month,
                        "day": now.day,
                        "weekday": now.weekday(),
                        "hour": now.hour,
                        "minute": now.minute,
                        "second": now.second,
                    },
                    timeout=5.0,
                )
                self._send_json({"ok": True, "data": data})
                return
            if path == "/api/serial/raw":
                text = body.get("text", "")
                append_nl = bool(body.get("newline", True))
                bridge.write_raw(text + ("\n" if append_nl else ""))
                self._send_json({"ok": True})
                return
            if path == "/api/serial/reset":
                bridge.pulse_reset()
                self._send_json({"ok": True})
                return
            if path == "/api/logs/clear":
                bridge.clear_logs()
                self._send_json({"ok": True})
                return
            if path == "/api/pin-notes":
                pin = str(body.get("pin", "")).strip()
                if not pin:
                    raise ValueError("Missing pin")
                with notes_lock:
                    notes = load_pin_notes()
                    if body.get("delete"):
                        notes.pop(pin, None)
                    else:
                        notes[pin] = {
                            "device": str(body.get("device", "")).strip(),
                            "bus": str(body.get("bus", "")).strip(),
                            "note": str(body.get("note", "")).strip(),
                        }
                    save_pin_notes(notes)
                self._send_json({"ok": True, "notes": notes})
                return
            self._send_json({"ok": False, "error": "Unknown endpoint"}, HTTPStatus.NOT_FOUND)
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)


def main():
    port = int(os.environ.get("ESP32_WB_PORT", "8765"))
    host = os.environ.get("ESP32_WB_HOST", "127.0.0.1")
    server = ThreadingHTTPServer((host, port), WorkbenchHandler)
    print(f"ESP32 Visual Workbench + AI Indicator running at http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        supervisor.stop()
        monitor.stop()
        bridge.disconnect()
        server.server_close()


if __name__ == "__main__":
    main()
