import gc
import json
import math
import os
import select
import sys
import time
import bluetooth
import esp
import esp32
import machine
import network
from machine import I2C, Pin, RTC, TouchPad
from neopixel import NeoPixel

PROTOCOL = "ESPWB/1"
RUNTIME = "micropython"
BOARD_PROFILE = "yurobot-esp32-ez"
WIFI_CFG_FILE = "/wifi_cfg.json"
LED_CFG_FILE = "/led_cfg.json"

# Safe exposed pins on YUROBOT ESP32-EZ Board (excluding Flash SPI 6..11)
EXPOSED_PINS = (
    36, 39, 34, 35, 32, 33, 25, 26, 27, 14, 12, 13,
    23, 22, 1, 3, 21, 19, 18, 5, 17, 16, 4, 0, 2, 15,
)
INPUT_ONLY_PINS = (34, 35, 36, 39)
PROTECTED_PINS = (1, 3, 6, 7, 8, 9, 10, 11)
ADC1_PINS = (32, 33, 34, 35, 36, 39)
TOUCH_PINS = (0, 2, 4, 12, 13, 14, 15, 27, 32, 33)

RAINBOW_COLORS = (
    (255, 16, 8),
    (255, 88, 0),
    (245, 180, 0),
    (12, 215, 24),
    (0, 195, 225),
    (24, 90, 255),
    (185, 28, 255),
)
NUM_COLORS = len(RAINBOW_COLORS)
TWO_PI = 2.0 * math.pi
VALID_LED_MODES = ("ai_indicator", "rainbow_flow", "breathe", "solid", "off")
VALID_AI_STATES = ("idle", "running", "completed", "needs_action", "error")

AUTH_NAMES = {
    0: "OPEN",
    1: "WEP",
    2: "WPA-PSK",
    3: "WPA2-PSK",
    4: "WPA/WPA2",
    5: "WPA2-ENT",
    6: "WPA3-PSK",
    7: "WPA2/WPA3",
}


def hsv_to_rgb(h, s, v):
    h = h % 1.0
    i = int(h * 6.0)
    f = (h * 6.0) - i
    p = v * (1.0 - s)
    q = v * (1.0 - f * s)
    t = v * (1.0 - (1.0 - f) * s)
    i = i % 6
    if i == 0:
        r, g, b = v, t, p
    elif i == 1:
        r, g, b = q, v, p
    elif i == 2:
        r, g, b = p, v, t
    elif i == 3:
        r, g, b = p, q, v
    elif i == 4:
        r, g, b = t, p, v
    else:
        r, g, b = v, p, q
    return (r * 255.0, g * 255.0, b * 255.0)


def clamp_byte(val):
    iv = int(val + 0.5)
    if iv < 0:
        return 0
    if iv > 255:
        return 255
    return iv


class LedRingController:
    def __init__(self, pin=14, num_leds=16):
        self.pin = pin
        self.num_leds = num_leds
        self.mode = "ai_indicator"  # ai_indicator | rainbow_flow | breathe | solid | off
        self.period_ms = 2400
        self.turns_per_color = 1.5
        self.color_spread = 0.62
        self.direction = 1
        self.wave_count = 1
        self.brightness = 0.24
        self.gamma = 2.1
        self.color = [20, 125, 255]

        # AI indicator persistent parameters
        self.idle_period_ms = 5400
        self.double_blink_interval_ms = 3600
        self.rotate_ms = 3500
        self.heartbeat_timeout_ms = 12000

        self._load_cfg()

        # Live AI indicator state (RAM-only, updated by ai.sync)
        self.ai_items = []  # [{"agent": "...", "state": "...", "color": [r,g,b]}]
        self.ai_connected = False
        self._last_ai_rx_ms = 0
        self._ai_rot_epoch_ms = time.ticks_ms()
        self._ai_fx_ms = 0
        self._idle_ms = 0

        self.np = NeoPixel(Pin(self.pin, Pin.OUT), self.num_leds)
        self.rot_ms = 0
        self.color_ms = 0
        self._prev_ms = time.ticks_ms()

    def _load_cfg(self):
        try:
            with open(LED_CFG_FILE, "r") as f:
                cfg = json.load(f)
            if not isinstance(cfg, dict):
                return
            if "pin" in cfg:
                p = int(cfg["pin"])
                if p not in PROTECTED_PINS and p not in INPUT_ONLY_PINS:
                    self.pin = p
            if "num_leds" in cfg:
                self.num_leds = max(1, min(144, int(cfg["num_leds"])))
            if cfg.get("mode") in VALID_LED_MODES:
                self.mode = cfg["mode"]
            if "period_ms" in cfg:
                self.period_ms = max(200, min(20000, int(cfg["period_ms"])))
            if "turns_per_color" in cfg:
                self.turns_per_color = max(0.25, min(10.0, float(cfg["turns_per_color"])))
            if "color_spread" in cfg:
                self.color_spread = max(0.0, min(2.0, float(cfg["color_spread"])))
            if "direction" in cfg:
                self.direction = 1 if int(cfg["direction"]) >= 0 else -1
            if "wave_count" in cfg:
                self.wave_count = max(1, min(4, int(cfg["wave_count"])))
            if "brightness" in cfg:
                self.brightness = max(0.02, min(1.0, float(cfg["brightness"])))
            if "gamma" in cfg:
                self.gamma = max(1.0, min(4.0, float(cfg["gamma"])))
            if isinstance(cfg.get("color"), list) and len(cfg["color"]) == 3:
                self.color = [max(0, min(255, int(c))) for c in cfg["color"]]
            if "idle_period_ms" in cfg:
                self.idle_period_ms = max(1500, min(15000, int(cfg["idle_period_ms"])))
            if "double_blink_interval_ms" in cfg:
                self.double_blink_interval_ms = max(1200, min(10000, int(cfg["double_blink_interval_ms"])))
            if "rotate_ms" in cfg:
                self.rotate_ms = max(1200, min(15000, int(cfg["rotate_ms"])))
            if "heartbeat_timeout_ms" in cfg:
                self.heartbeat_timeout_ms = max(3000, min(60000, int(cfg["heartbeat_timeout_ms"])))
        except Exception:
            pass

    def _save_cfg(self):
        data = {
            "pin": self.pin,
            "num_leds": self.num_leds,
            "mode": self.mode,
            "period_ms": self.period_ms,
            "turns_per_color": self.turns_per_color,
            "color_spread": self.color_spread,
            "direction": self.direction,
            "wave_count": self.wave_count,
            "brightness": round(self.brightness, 3),
            "gamma": self.gamma,
            "color": list(self.color),
            "idle_period_ms": self.idle_period_ms,
            "double_blink_interval_ms": self.double_blink_interval_ms,
            "rotate_ms": self.rotate_ms,
            "heartbeat_timeout_ms": self.heartbeat_timeout_ms,
        }
        try:
            with open(LED_CFG_FILE, "w") as f:
                json.dump(data, f)
        except Exception:
            pass

    def _effective_ai_item(self, now_ms):
        if not self.ai_connected:
            return {"agent": "idle", "state": "idle", "color": [20, 125, 255], "fallback": True}
        age_ms = time.ticks_diff(now_ms, self._last_ai_rx_ms)
        if age_ms > self.heartbeat_timeout_ms:
            self.ai_connected = False
            return {"agent": "idle", "state": "idle", "color": [20, 125, 255], "fallback": True}
        if not self.ai_items:
            return {"agent": "idle", "state": "idle", "color": [20, 125, 255], "fallback": False}
        if len(self.ai_items) == 1:
            it = self.ai_items[0]
            return {"agent": it["agent"], "state": it["state"], "color": it["color"], "fallback": False}
        elapsed = time.ticks_diff(now_ms, self._ai_rot_epoch_ms)
        if elapsed < 0:
            elapsed = 0
        idx = (elapsed // self.rotate_ms) % len(self.ai_items)
        it = self.ai_items[idx]
        return {"agent": it["agent"], "state": it["state"], "color": it["color"], "fallback": False}

    def get_ai_state(self):
        now_ms = time.ticks_ms()
        eff = self._effective_ai_item(now_ms)
        age_ms = time.ticks_diff(now_ms, self._last_ai_rx_ms) if self._last_ai_rx_ms else None
        return {
            "mode": self.mode,
            "pin": self.pin,
            "num_leds": self.num_leds,
            "brightness": round(self.brightness, 3),
            "host_linked": self.ai_connected,
            "heartbeat_age_ms": age_ms,
            "heartbeat_timeout_ms": self.heartbeat_timeout_ms,
            "double_blink_interval_ms": self.double_blink_interval_ms,
            "rotate_ms": self.rotate_ms,
            "effective": eff,
            "items": self.ai_items,
        }

    def sync_ai(self, payload):
        now_ms = time.ticks_ms()
        self._last_ai_rx_ms = now_ms
        self.ai_connected = True

        if "rotate_ms" in payload:
            self.rotate_ms = max(1200, min(15000, int(payload["rotate_ms"])))
        if "double_blink_interval_ms" in payload:
            self.double_blink_interval_ms = max(1200, min(10000, int(payload["double_blink_interval_ms"])))
        if "heartbeat_timeout_ms" in payload:
            self.heartbeat_timeout_ms = max(3000, min(60000, int(payload["heartbeat_timeout_ms"])))

        raw_items = payload.get("items")
        parsed = []
        if isinstance(raw_items, list):
            for it in raw_items[:6]:
                if not isinstance(it, dict):
                    continue
                st = str(it.get("state", "idle"))
                if st not in VALID_AI_STATES:
                    st = "idle"
                col = it.get("color")
                if isinstance(col, list) and len(col) == 3:
                    rgb = [max(0, min(255, int(c))) for c in col]
                else:
                    rgb = [20, 125, 255]
                parsed.append({
                    "agent": str(it.get("agent", "agent")),
                    "state": st,
                    "color": rgb,
                })
        elif payload.get("state") in VALID_AI_STATES and payload.get("state") != "idle":
            col = payload.get("color")
            rgb = [max(0, min(255, int(c))) for c in col] if (isinstance(col, list) and len(col) == 3) else [20, 125, 255]
            parsed.append({
                "agent": str(payload.get("agent", "agent")),
                "state": str(payload.get("state")),
                "color": rgb,
            })

        # Reset rotation epoch only when the item signature changes
        old_sig = [(x["agent"], x["state"]) for x in self.ai_items]
        new_sig = [(x["agent"], x["state"]) for x in parsed]
        self.ai_items = parsed
        if old_sig != new_sig:
            self._ai_rot_epoch_ms = now_ms
            self._ai_fx_ms = 0

        if payload.get("force_mode"):
            self.mode = "ai_indicator"

        self.tick(force=True)
        return self.get_ai_state()

    def get_state(self):
        return {
            "pin": self.pin,
            "num_leds": self.num_leds,
            "mode": self.mode,
            "period_ms": self.period_ms,
            "turns_per_color": self.turns_per_color,
            "color_spread": self.color_spread,
            "direction": self.direction,
            "wave_count": self.wave_count,
            "brightness": round(self.brightness, 3),
            "gamma": self.gamma,
            "color": list(self.color),
            "idle_period_ms": self.idle_period_ms,
            "double_blink_interval_ms": self.double_blink_interval_ms,
            "rotate_ms": self.rotate_ms,
            "heartbeat_timeout_ms": self.heartbeat_timeout_ms,
        }

    def update_config(self, cfg):
        reinit = False
        if "pin" in cfg:
            p = int(cfg["pin"])
            if p not in PROTECTED_PINS and p not in INPUT_ONLY_PINS and p != self.pin:
                self.pin = p
                reinit = True
        if "num_leds" in cfg:
            n = max(1, min(144, int(cfg["num_leds"])))
            if n != self.num_leds:
                self.num_leds = n
                reinit = True
        if reinit:
            self.np = NeoPixel(Pin(self.pin, Pin.OUT), self.num_leds)

        if "mode" in cfg and cfg["mode"] in VALID_LED_MODES:
            self.mode = cfg["mode"]
        if "period_ms" in cfg:
            self.period_ms = max(200, min(20000, int(cfg["period_ms"])))
        if "turns_per_color" in cfg:
            self.turns_per_color = max(0.25, min(10.0, float(cfg["turns_per_color"])))
        if "color_spread" in cfg:
            self.color_spread = max(0.0, min(2.0, float(cfg["color_spread"])))
        if "direction" in cfg:
            self.direction = 1 if int(cfg["direction"]) >= 0 else -1
        if "wave_count" in cfg:
            self.wave_count = max(1, min(4, int(cfg["wave_count"])))
        if "brightness" in cfg:
            self.brightness = max(0.02, min(1.0, float(cfg["brightness"])))
        if "gamma" in cfg:
            self.gamma = max(1.0, min(4.0, float(cfg["gamma"])))
        if "color" in cfg and isinstance(cfg["color"], list) and len(cfg["color"]) == 3:
            self.color = [max(0, min(255, int(c))) for c in cfg["color"]]
        if "idle_period_ms" in cfg:
            self.idle_period_ms = max(1500, min(15000, int(cfg["idle_period_ms"])))
        if "double_blink_interval_ms" in cfg:
            self.double_blink_interval_ms = max(1200, min(10000, int(cfg["double_blink_interval_ms"])))
        if "rotate_ms" in cfg:
            self.rotate_ms = max(1200, min(15000, int(cfg["rotate_ms"])))
        if "heartbeat_timeout_ms" in cfg:
            self.heartbeat_timeout_ms = max(3000, min(60000, int(cfg["heartbeat_timeout_ms"])))

        if cfg.get("save", True):
            self._save_cfg()

        self.tick(force=True)
        return self.get_state()

    @staticmethod
    def _sample_rainbow(pos):
        pos = pos % NUM_COLORS
        i0 = int(pos)
        if i0 >= NUM_COLORS:
            i0 = 0
            f = 0.0
        else:
            f = pos - i0
        i1 = (i0 + 1) % NUM_COLORS
        c0 = RAINBOW_COLORS[i0]
        c1 = RAINBOW_COLORS[i1]
        return (
            c0[0] + (c1[0] - c0[0]) * f,
            c0[1] + (c1[1] - c0[1]) * f,
            c0[2] + (c1[2] - c0[2]) * f,
        )

    def _render_ai_indicator(self, now_ms, dt):
        self._idle_ms = (self._idle_ms + dt) % (self.idle_period_ms * 12)
        self._ai_fx_ms = (self._ai_fx_ms + dt) % 3600000

        eff = self._effective_ai_item(now_ms)
        st = eff["state"]
        r0, g0, b0 = eff["color"]
        n = self.num_leds
        bright = self.brightness

        if st == "error":
            # Independent vivid red urgent double-beat flash
            t = self._ai_fx_ms % 1050
            if t < 160:
                p = math.sin(math.pi * t / 160.0)
                env = 0.08 + 0.92 * (p ** 1.4)
            elif t < 270:
                env = 0.08
            elif t < 430:
                p = math.sin(math.pi * (t - 270) / 160.0)
                env = 0.08 + 0.92 * (p ** 1.4)
            else:
                env = 0.10
            s = env * bright
            rgb = (clamp_byte(255.0 * s), clamp_byte(14.0 * s), clamp_byte(8.0 * s))
            for i in range(n):
                self.np[i] = rgb

        elif st == "needs_action":
            # Rotating warning sweep in Agent color + bright white & red accents
            period = 920.0
            rot = (self._ai_fx_ms % 920) / period
            head_white = rot * n
            head_red = (head_white + n * 0.5) % n
            pulse = 0.80 + 0.20 * math.sin(TWO_PI * ((self._ai_fx_ms % 560) / 560.0))

            for i in range(n):
                u = ((i / n) - rot) % 1.0
                # Two rotating Agent-colored warning lobes
                arc = 0.22 + 0.78 * ((0.5 * (1.0 + math.cos(TWO_PI * 2.0 * u))) ** 1.5)
                base_s = arc * pulse * bright
                rr = r0 * base_s
                gg = g0 * base_s
                bb = b0 * base_s

                # White beacon dot
                dw = abs(i - head_white)
                if dw > n * 0.5:
                    dw = n - dw
                if dw < 1.35:
                    w = (1.0 - dw / 1.35) ** 1.6
                    ws = w * bright * 1.15
                    rr = rr * (1.0 - w) + 255.0 * ws
                    gg = gg * (1.0 - w) + 255.0 * ws
                    bb = bb * (1.0 - w) + 255.0 * ws

                # Red alert beacon dot on opposite side
                dr = abs(i - head_red)
                if dr > n * 0.5:
                    dr = n - dr
                if dr < 1.35:
                    w = (1.0 - dr / 1.35) ** 1.6
                    rs = w * bright * 1.15
                    rr = rr * (1.0 - w) + 255.0 * rs
                    gg = gg * (1.0 - w) + 18.0 * rs
                    bb = bb * (1.0 - w) + 10.0 * rs

                self.np[i] = (clamp_byte(rr), clamp_byte(gg), clamp_byte(bb))

        elif st == "completed":
            # Occasional double-blink every 3~4s with very faint Agent ambient base glow in between
            interval = self.double_blink_interval_ms
            t = self._ai_fx_ms % interval
            base_ratio = 0.14
            if t < 170:
                p = math.sin(math.pi * t / 170.0)
                env = base_ratio + (1.0 - base_ratio) * (p * p)
            elif t < 290:
                env = base_ratio
            elif t < 460:
                p = math.sin(math.pi * (t - 290) / 170.0)
                env = base_ratio + (1.0 - base_ratio) * (p * p)
            else:
                drift = 0.015 * math.sin(TWO_PI * (t - 460) / max(1, interval - 460))
                env = base_ratio + drift

            s = env * bright
            rr = r0 * s
            gg = g0 * s
            bb = b0 * s
            # Guarantee subtle visible base glow even at low brightness (15-25%)
            if bright >= 0.05 and max(rr, gg, bb) < 3.0:
                m = max(1, r0, g0, b0)
                boost = 3.2 / m
                rr = r0 * boost
                gg = g0 * boost
                bb = b0 * boost
            rgb = (clamp_byte(rr), clamp_byte(gg), clamp_byte(bb))
            for i in range(n):
                self.np[i] = rgb

        elif st == "running":
            # Smooth orbiting comet chase in Agent color
            period = 1320.0
            head = ((self._ai_fx_ms % 1320) / period) * n
            d_dir = self.direction
            for i in range(n):
                if d_dir >= 0:
                    dist = (head - i) % n
                else:
                    dist = (i - head) % n
                if dist < 0.75:
                    tail = 1.0 - 0.12 * dist
                    tip = 0.22 * (1.0 - dist / 0.75)
                elif dist <= 8.5:
                    tail = math.exp(-(dist - 0.55) * 0.54)
                    tip = 0.0
                else:
                    tail = 0.035
                    tip = 0.0
                s = max(0.035, tail) * bright
                rr = (r0 * (1.0 - tip) + 255.0 * tip) * s
                gg = (g0 * (1.0 - tip) + 255.0 * tip) * s
                bb = (b0 * (1.0 - tip) + 255.0 * tip) * s
                self.np[i] = (clamp_byte(rr), clamp_byte(gg), clamp_byte(bb))

        else:
            # Idle: slow breathing with gradual adjacent-color hue shifting each breath
            ip = float(self.idle_period_ms)
            phase = (self._idle_ms % self.idle_period_ms) / ip
            wave = 0.5 * (1.0 - math.cos(TWO_PI * phase))
            level = (0.06 + 0.84 * (wave ** 2.0)) * bright
            # ~30 degrees shift per full breath cycle (12 breaths per 360° wheel)
            base_hue = (self._idle_ms / (ip * 12.0)) % 1.0
            for i in range(n):
                hue = (base_hue + 0.028 * math.sin(TWO_PI * i / n)) % 1.0
                rc, gc_c, bc = hsv_to_rgb(hue, 0.90, 1.0)
                self.np[i] = (clamp_byte(rc * level), clamp_byte(gc_c * level), clamp_byte(bc * level))

        self.np.write()

    def tick(self, force=False):
        now_ms = time.ticks_ms()
        dt = time.ticks_diff(now_ms, self._prev_ms)
        self._prev_ms = now_ms
        if dt < 0:
            dt = 0

        if self.mode == "ai_indicator":
            self._render_ai_indicator(now_ms, dt)
            return

        if self.mode == "off":
            if force:
                for i in range(self.num_leds):
                    self.np[i] = (0, 0, 0)
                self.np.write()
            return

        if self.mode == "solid":
            if force:
                s = self.brightness
                rgb = (
                    clamp_byte(self.color[0] * s),
                    clamp_byte(self.color[1] * s),
                    clamp_byte(self.color[2] * s),
                )
                for i in range(self.num_leds):
                    self.np[i] = rgb
                self.np.write()
            return

        step_ms = max(1, int(self.period_ms * self.turns_per_color + 0.5))
        total_color_ms = step_ms * NUM_COLORS
        self.rot_ms = (self.rot_ms + dt) % self.period_ms
        self.color_ms = (self.color_ms + dt) % total_color_ms

        rot_frac = self.rot_ms / self.period_ms
        base_color_pos = self.color_ms / step_ms
        n = self.num_leds
        gamma = self.gamma
        bright = self.brightness
        direction = self.direction
        waves = self.wave_count

        if self.mode == "breathe":
            r0, g0, b0 = self.color
            for i in range(n):
                u = (rot_frac + direction * waves * i / n) % 1.0
                wave = 0.5 * (1.0 - math.cos(TWO_PI * u))
                scale = (wave ** gamma) * bright
                self.np[i] = (
                    clamp_byte(r0 * scale),
                    clamp_byte(g0 * scale),
                    clamp_byte(b0 * scale),
                )
        else:
            spread = self.color_spread
            for i in range(n):
                u = (rot_frac + direction * waves * i / n) % 1.0
                wave = 0.5 * (1.0 - math.cos(TWO_PI * u))
                scale = (wave ** gamma) * bright
                r_b, g_b, b_b = self._sample_rainbow(base_color_pos + spread * (0.5 - u))
                self.np[i] = (
                    clamp_byte(r_b * scale),
                    clamp_byte(g_b * scale),
                    clamp_byte(b_b * scale),
                )

        self.np.write()


class WorkbenchAgent:
    def __init__(self, led_ctrl):
        self.led = led_ctrl
        self.boot_ms = time.ticks_ms()
        self.rtc = RTC()
        self.time_synced = False
        self._sta = None
        self._ap = None
        self._wifi_cfg = self._load_wifi_cfg()
        self._last_wifi = (
            (self._wifi_cfg["ssid"], self._wifi_cfg.get("password", ""))
            if self._wifi_cfg.get("ssid")
            else None
        )
        self._wifi_connecting = False
        self._ble = None
        self.ble_active = False
        self.ble_mac = ""
        self._scan_results = {}
        self._scan_done = True
        self._output_pins = {2: Pin(2, Pin.OUT)}
        self._pin_roles = {1: "UART_TX", 3: "UART_RX", 2: "ONBOARD_LED", 14: "LED_RING", 21: "I2C_SDA", 22: "I2C_SCL"}
        gc.collect()
        self._boot_auto_connect_wifi()

    def _get_sta(self):
        if self._sta is None:
            gc.collect()
            self._sta = network.WLAN(network.STA_IF)
        return self._sta

    def _get_ap(self):
        if self._ap is None:
            gc.collect()
            self._ap = network.WLAN(network.AP_IF)
        return self._ap

    def _get_ble(self):
        if self._ble is None:
            gc.collect()
            self._ble = bluetooth.BLE()
            self._ble.irq(self._ble_irq)
        return self._ble

    def _load_wifi_cfg(self):
        try:
            with open(WIFI_CFG_FILE, "r") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return {
                        "ssid": str(data.get("ssid", "")),
                        "password": str(data.get("password", "")),
                        "auto_connect": bool(data.get("auto_connect", True)),
                    }
        except Exception:
            pass
        return {"ssid": "", "password": "", "auto_connect": True}

    def _save_wifi_cfg(self):
        try:
            with open(WIFI_CFG_FILE, "w") as f:
                json.dump(self._wifi_cfg, f)
        except Exception:
            pass

    def _boot_auto_connect_wifi(self):
        ssid = self._wifi_cfg.get("ssid", "")
        if not ssid or not self._wifi_cfg.get("auto_connect", True):
            return
        try:
            gc.collect()
            sta = self._get_sta()
            sta.active(True)
            sta.connect(ssid, self._wifi_cfg.get("password", ""))
            self._wifi_connecting = True
            print("Wi-Fi auto-connecting to:", ssid)
        except Exception as exc:
            self._wifi_connecting = False
            print("Wi-Fi auto-connect start error:", exc)

    def _ble_irq(self, event, data):
        if event == 5:  # _IRQ_SCAN_RESULT
            addr_type, addr, adv_type, rssi, adv_data = data
            mac = ":".join("%02x" % b for b in bytes(addr))
            name = self._parse_ble_name(bytes(adv_data))
            prev = self._scan_results.get(mac)
            if prev is None:
                if len(self._scan_results) < 40:
                    self._scan_results[mac] = {
                        "mac": mac,
                        "name": name,
                        "rssi": int(rssi),
                        "addr_type": int(addr_type),
                    }
            else:
                if rssi > prev["rssi"]:
                    prev["rssi"] = int(rssi)
                if name and not prev["name"]:
                    prev["name"] = name
        elif event == 6:  # _IRQ_SCAN_DONE
            self._scan_done = True

    @staticmethod
    def _parse_ble_name(adv):
        i = 0
        n = len(adv)
        while i + 1 < n:
            length = adv[i]
            if length == 0 or i + length >= n:
                break
            ad_type = adv[i + 1]
            if ad_type in (0x08, 0x09):
                try:
                    return adv[i + 2 : i + 1 + length].decode("utf-8")
                except Exception:
                    return ""
            i += 1 + length
        return ""

    def uptime_ms(self):
        return time.ticks_diff(time.ticks_ms(), self.boot_ms)

    def _fmt_time(self):
        y, mo, d, wd, h, mi, s, _ = self.rtc.datetime()
        synced = self.time_synced or (y >= 2024)
        return {
            "year": y,
            "month": mo,
            "day": d,
            "weekday": wd,
            "hour": h,
            "minute": mi,
            "second": s,
            "iso": "%04d-%02d-%02d %02d:%02d:%02d" % (y, mo, d, h, mi, s),
            "synced": synced,
            "uptime_ms": self.uptime_ms(),
        }

    def cmd_ping(self, args):
        return {
            "pong": True,
            "protocol": PROTOCOL,
            "runtime": RUNTIME,
            "board": BOARD_PROFILE,
            "led_pin": self.led.pin,
            "led_mode": self.led.mode,
        }

    def cmd_sys_info(self, args):
        gc.collect()
        st = os.statvfs("/")
        fs_total = st[0] * st[2]
        fs_free = st[0] * st[3]
        raw_f = esp32.raw_temperature() if hasattr(esp32, "raw_temperature") else None
        temp_c = round((raw_f - 32.0) * 5.0 / 9.0, 1) if raw_f is not None else None
        uid = machine.unique_id()
        mac = ":".join("%02x" % b for b in uid)
        return {
            "protocol": PROTOCOL,
            "runtime": RUNTIME,
            "runtime_version": "MicroPython v%d.%d.%d" % sys.implementation.version[:3],
            "chip": "ESP32-D0WD (WROOM-32D)",
            "board": BOARD_PROFILE,
            "cpu_mhz": machine.freq() // 1_000_000,
            "flash_bytes": esp.flash_size(),
            "fs_total_bytes": fs_total,
            "fs_free_bytes": fs_free,
            "ram_free_bytes": gc.mem_free(),
            "ram_alloc_bytes": gc.mem_alloc(),
            "ram_total_bytes": gc.mem_free() + gc.mem_alloc(),
            "mac": mac,
            "uptime_ms": self.uptime_ms(),
            "temp_c": temp_c,
            "capabilities": {
                "wifi_24g": True,
                "ble": True,
                "classic_bt_hw": True,
                "espnow": True,
                "dac": True,
                "touch": True,
                "rmt": True,
                "i2s": True,
            },
        }

    def cmd_sys_reboot(self, args):
        return {"rebooting": True}

    def cmd_time_get(self, args):
        return self._fmt_time()

    def cmd_time_set(self, args):
        y = int(args["year"])
        mo = int(args["month"])
        d = int(args["day"])
        wd = int(args.get("weekday", 0))
        h = int(args["hour"])
        mi = int(args["minute"])
        s = int(args["second"])
        self.rtc.datetime((y, mo, d, wd, h, mi, s, 0))
        self.time_synced = True
        return self._fmt_time()

    def cmd_time_ntp(self, args):
        if self._sta is None or not self._sta.isconnected():
            raise RuntimeError("Wi-Fi 未连接，无法进行 NTP 校时")
        import ntptime

        host = args.get("host") or "pool.ntp.org"
        tz_offset = int(args.get("tz_offset", 8))
        ntptime.host = host
        ntptime.settime()
        local_sec = time.time() + tz_offset * 3600
        y, mo, d, h, mi, s, wd, _ = time.localtime(local_sec)
        self.rtc.datetime((y, mo, d, wd, h, mi, s, 0))
        self.time_synced = True
        res = self._fmt_time()
        res["ntp_host"] = host
        res["tz_offset"] = tz_offset
        return res

    def cmd_gpio_snapshot(self, args):
        pins = []
        for p in EXPOSED_PINS:
            val = None
            role = self._pin_roles.get(p, "")
            if p == self.led.pin:
                role = "LED_RING"
            elif role == "LED_RING":
                role = ""
            if p not in (1, 3):
                try:
                    val = Pin(p).value()
                except Exception:
                    val = None
            pins.append({
                "pin": p,
                "value": val,
                "role": role,
                "input_only": p in INPUT_ONLY_PINS,
                "protected": p in PROTECTED_PINS,
                "adc1": p in ADC1_PINS,
                "touch": p in TOUCH_PINS,
            })
        return {"pins": pins}

    def cmd_gpio_set(self, args):
        p = int(args["pin"])
        v = 1 if int(args["value"]) else 0
        if p in PROTECTED_PINS:
            raise RuntimeError("IO%d 为串口或 Flash 保留引脚，禁止输出操作" % p)
        if p in INPUT_ONLY_PINS:
            raise RuntimeError("IO%d 为仅输入引脚 (Input-Only)" % p)
        if p == self.led.pin and self.led.mode != "off":
            raise RuntimeError("IO%d 正被灯环占用，请先关闭灯环再手动拉高/拉低" % p)
        pin_obj = self._output_pins.get(p)
        if pin_obj is None:
            pin_obj = Pin(p, Pin.OUT)
            self._output_pins[p] = pin_obj
        pin_obj.value(v)
        return {"pin": p, "value": pin_obj.value()}

    def cmd_gpio_read(self, args):
        p = int(args["pin"])
        mode = args.get("mode", "digital")
        if p in PROTECTED_PINS:
            raise RuntimeError("IO%d 为串口或 Flash 保留引脚" % p)
        if mode == "adc":
            if p not in ADC1_PINS:
                raise RuntimeError("建议使用 ADC1 引脚 (32/33/34/35/36/39)，避免与 Wi-Fi 冲突")
            adc = machine.ADC(Pin(p))
            adc.atten(machine.ADC.ATTN_11DB)
            raw = adc.read()
            mv = adc.read_uv() // 1000 if hasattr(adc, "read_uv") else int(raw * 3300 / 4095)
            return {"pin": p, "mode": "adc", "raw": raw, "mv": mv}
        if mode == "touch":
            if p not in TOUCH_PINS:
                raise RuntimeError("IO%d 不支持电容触摸" % p)
            if p == self.led.pin and self.led.mode != "off":
                raise RuntimeError("IO%d 正被灯环占用" % p)
            tp = TouchPad(Pin(p))
            return {"pin": p, "mode": "touch", "raw": tp.read()}
        return {"pin": p, "mode": "digital", "value": Pin(p).value()}

    def cmd_i2c_scan(self, args):
        scl = int(args.get("scl", 22))
        sda = int(args.get("sda", 21))
        if scl in PROTECTED_PINS or sda in PROTECTED_PINS or scl in INPUT_ONLY_PINS or sda in INPUT_ONLY_PINS:
            raise RuntimeError("I2C 引脚配置不合法")
        i2c = I2C(0, scl=Pin(scl), sda=Pin(sda), freq=100000)
        devs = i2c.scan()
        return {
            "scl": scl,
            "sda": sda,
            "devices": [{"addr": "0x%02x" % d, "dec": d} for d in devs],
        }

    def cmd_wifi_status(self, args):
        sta = self._sta
        sta_active = bool(sta.active()) if sta is not None else False
        connected = bool(sta_active and sta.isconnected())
        if connected or not sta_active:
            self._wifi_connecting = False
        if sta is not None:
            sta_mac = ":".join("%02x" % b for b in sta.config("mac"))
        else:
            sta_mac = ":".join("%02x" % b for b in machine.unique_id())
        ip, mask, gw, dns = sta.ifconfig() if connected else ("", "", "", "")
        ssid = ""
        rssi = None
        if connected:
            try:
                ssid = sta.config("essid")
            except Exception:
                ssid = ""
            try:
                rssi = sta.status("rssi")
            except Exception:
                rssi = None
        ap = self._ap
        ap_active = bool(ap.active()) if ap is not None else False
        ap_ip = ap.ifconfig()[0] if ap_active else ""
        ap_ssid = ""
        if ap_active:
            try:
                ap_ssid = ap.config("essid")
            except Exception:
                ap_ssid = ""
        return {
            "sta": {
                "active": sta_active,
                "connected": connected,
                "connecting": bool(self._wifi_connecting and sta_active and not connected),
                "ssid": ssid,
                "ip": ip,
                "netmask": mask,
                "gateway": gw,
                "dns": dns,
                "rssi": rssi,
                "mac": sta_mac,
            },
            "ap": {
                "active": ap_active,
                "ssid": ap_ssid,
                "ip": ap_ip,
            },
            "saved": {
                "ssid": self._wifi_cfg.get("ssid", ""),
                "auto_connect": bool(self._wifi_cfg.get("auto_connect", True)),
            },
        }

    def _prepare_wifi(self):
        if self.ble_active and self._ble is not None:
            try:
                self._ble.active(False)
            except Exception:
                pass
            self.ble_active = False
            gc.collect()
            time.sleep_ms(150)

    def cmd_wifi_scan(self, args):
        self._prepare_wifi()
        gc.collect()
        sta = self._get_sta()
        was_active = sta.active()
        if not was_active:
            sta.active(True)
        try:
            raw = sta.scan()
        finally:
            if not was_active and not sta.isconnected():
                sta.active(False)
                time.sleep_ms(120)
        seen = {}
        for item in raw:
            ssid_b, bssid_b, ch, rssi, auth, hidden = item
            try:
                ssid = ssid_b.decode("utf-8")
            except Exception:
                ssid = repr(ssid_b)
            bssid = ":".join("%02x" % b for b in bssid_b)
            entry = {
                "ssid": ssid if ssid else "<Hidden>",
                "bssid": bssid,
                "channel": ch,
                "rssi": rssi,
                "auth": AUTH_NAMES.get(auth, str(auth)),
                "hidden": bool(hidden),
            }
            key = entry["ssid"]
            if key not in seen or rssi > seen[key]["rssi"]:
                seen[key] = entry
        nets = sorted(seen.values(), key=lambda x: x["rssi"], reverse=True)[:25]
        return {"networks": nets, "count": len(nets)}

    def cmd_wifi_connect(self, args):
        ssid = args.get("ssid", "")
        password = args.get("password", "")
        timeout_s = max(3, min(20, int(args.get("timeout_s", 12))))
        remember = bool(args.get("remember", True))
        if not ssid:
            raise RuntimeError("请填写 Wi-Fi 名称 (SSID)")
        self._prepare_wifi()
        gc.collect()
        sta = self._get_sta()
        sta.active(True)
        if sta.isconnected():
            sta.disconnect()
            time.sleep_ms(150)
        self._wifi_connecting = True
        sta.connect(ssid, password)
        start = time.ticks_ms()
        while not sta.isconnected():
            self.led.tick()
            if time.ticks_diff(time.ticks_ms(), start) > timeout_s * 1000:
                self._wifi_connecting = False
                raise RuntimeError("连接 Wi-Fi 超时，请检查密码或是否为 2.4GHz 频段")
            time.sleep_ms(50)
        self._wifi_connecting = False
        self._last_wifi = (ssid, password)
        if remember:
            self._wifi_cfg["ssid"] = ssid
            self._wifi_cfg["password"] = password
            self._wifi_cfg["auto_connect"] = True
            self._save_wifi_cfg()
        return self.cmd_wifi_status({})

    def cmd_wifi_disconnect(self, args):
        self._wifi_connecting = False
        if self._sta is not None and self._sta.active():
            try:
                self._sta.disconnect()
            except Exception:
                pass
            try:
                self._sta.active(False)
            except Exception:
                pass
        return self.cmd_wifi_status({})

    def cmd_wifi_autoconnect(self, args):
        if args.get("forget"):
            self._wifi_cfg = {"ssid": "", "password": "", "auto_connect": True}
            self._last_wifi = None
            try:
                os.remove(WIFI_CFG_FILE)
            except Exception:
                pass
        else:
            if "auto_connect" in args:
                self._wifi_cfg["auto_connect"] = bool(args["auto_connect"])
                self._save_wifi_cfg()
            if args.get("connect_now") and self._wifi_cfg.get("ssid"):
                return self.cmd_wifi_connect({
                    "ssid": self._wifi_cfg["ssid"],
                    "password": self._wifi_cfg.get("password", ""),
                    "remember": False,
                })
        return self.cmd_wifi_status({})

    def cmd_wifi_ap(self, args):
        enable = bool(args.get("enable", True))
        ap = self._get_ap()
        if enable:
            self._prepare_wifi()
            ssid = args.get("ssid") or "ESP32-Workbench"
            password = args.get("password") or ""
            ap.active(True)
            if len(password) >= 8:
                ap.config(essid=ssid, password=password, authmode=3)
            else:
                ap.config(essid=ssid, authmode=0)
        else:
            ap.active(False)
        return self.cmd_wifi_status({})

    def cmd_ble_status(self, args):
        return {
            "active": self.ble_active,
            "mac": self.ble_mac,
            "classic_bt_hw": True,
            "runtime_note": "MicroPython 支持 BLE 扫描/GATT；若需经典蓝牙或高稳 iOS BLE HID，可无缝切换至仓库内 C++ 固件并继续复用本工作台。",
        }

    def _release_wifi_for_ble(self):
        paused = {"sta_was_connected": False, "ap_was_active": False}
        if self._sta is not None and self._sta.active():
            paused["sta_was_connected"] = bool(self._sta.isconnected())
            try:
                self._sta.disconnect()
            except Exception:
                pass
            try:
                self._sta.active(False)
            except Exception:
                pass
        if self._ap is not None and self._ap.active():
            paused["ap_was_active"] = True
            try:
                self._ap.active(False)
            except Exception:
                pass
        if paused["sta_was_connected"] or paused["ap_was_active"]:
            gc.collect()
            time.sleep_ms(220)
        return paused

    def _ensure_ble_active(self):
        ble = self._get_ble()
        if self.ble_active and ble.active():
            return {"sta_was_connected": False, "ap_was_active": False}
        gc.collect()
        paused = self._release_wifi_for_ble()
        for attempt in range(2):
            try:
                ble.active(True)
                time.sleep_ms(160)
                self.ble_active = bool(ble.active())
                _, addr = ble.config("mac")
                self.ble_mac = ":".join("%02x" % b for b in bytes(addr))
                return paused
            except Exception:
                if attempt == 1:
                    raise
                try:
                    ble.active(False)
                except Exception:
                    pass
                gc.collect()
                time.sleep_ms(320)
        return paused

    def cmd_ble_toggle(self, args):
        enable = bool(args.get("active", not self.ble_active))
        paused = {"sta_was_connected": False, "ap_was_active": False}
        if enable:
            paused = self._ensure_ble_active()
        else:
            gc.collect()
            if self._ble is not None:
                self._ble.active(False)
            self.ble_active = False
            time.sleep_ms(120)
        res = self.cmd_ble_status({})
        res["wifi_paused"] = bool(paused["sta_was_connected"] or paused["ap_was_active"])
        return res

    def cmd_ble_scan(self, args):
        duration_ms = max(1000, min(5000, int(args.get("duration_ms", 2200))))
        was_ble_active = self.ble_active
        paused = self._ensure_ble_active()
        ble = self._get_ble()
        self._scan_results = {}
        self._scan_done = False
        ble.gap_scan(duration_ms, 60000, 30000, False)
        start = time.ticks_ms()
        wifi_resuming = False
        try:
            while not self._scan_done and time.ticks_diff(time.ticks_ms(), start) < duration_ms + 800:
                self.led.tick()
                time.sleep_ms(25)
        finally:
            if not self._scan_done:
                try:
                    ble.gap_scan(None)
                except Exception:
                    pass
            if (not was_ble_active) or paused["sta_was_connected"]:
                try:
                    ble.active(False)
                except Exception:
                    pass
                self.ble_active = False
                gc.collect()
                time.sleep_ms(160)
            if paused["sta_was_connected"] and self._last_wifi is not None:
                try:
                    ssid, pwd = self._last_wifi
                    sta = self._get_sta()
                    sta.active(True)
                    sta.connect(ssid, pwd)
                    wifi_resuming = True
                except Exception:
                    wifi_resuming = False
        devs = sorted(self._scan_results.values(), key=lambda x: x["rssi"], reverse=True)[:20]
        return {
            "devices": devs,
            "count": len(devs),
            "mac": self.ble_mac,
            "active": self.ble_active,
            "wifi_paused": bool(paused["sta_was_connected"] or paused["ap_was_active"]),
            "wifi_resuming": wifi_resuming,
        }

    def cmd_led_get(self, args):
        return self.led.get_state()

    def cmd_led_set(self, args):
        return self.led.update_config(args)

    def cmd_ai_get(self, args):
        return self.led.get_ai_state()

    def cmd_ai_sync(self, args):
        return self.led.sync_ai(args)

    def dispatch(self, line):
        if not line.startswith("@WB:"):
            return False
        raw_json = line[4:].strip()
        req_id = None
        reboot_after = False
        try:
            req = json.loads(raw_json)
            req_id = req.get("id")
            cmd = req.get("cmd", "")
            args = req.get("args") or {}
            table = {
                "ping": self.cmd_ping,
                "sys.info": self.cmd_sys_info,
                "sys.reboot": self.cmd_sys_reboot,
                "time.get": self.cmd_time_get,
                "time.set": self.cmd_time_set,
                "time.ntp": self.cmd_time_ntp,
                "gpio.snapshot": self.cmd_gpio_snapshot,
                "gpio.set": self.cmd_gpio_set,
                "gpio.read": self.cmd_gpio_read,
                "i2c.scan": self.cmd_i2c_scan,
                "wifi.status": self.cmd_wifi_status,
                "wifi.scan": self.cmd_wifi_scan,
                "wifi.connect": self.cmd_wifi_connect,
                "wifi.disconnect": self.cmd_wifi_disconnect,
                "wifi.autoconnect": self.cmd_wifi_autoconnect,
                "wifi.ap": self.cmd_wifi_ap,
                "ble.status": self.cmd_ble_status,
                "ble.toggle": self.cmd_ble_toggle,
                "ble.scan": self.cmd_ble_scan,
                "led.get": self.cmd_led_get,
                "led.set": self.cmd_led_set,
                "ai.get": self.cmd_ai_get,
                "ai.sync": self.cmd_ai_sync,
            }
            handler = table.get(cmd)
            if handler is None:
                raise RuntimeError("Unknown command: " + str(cmd))
            data = handler(args)
            if cmd == "sys.reboot":
                reboot_after = True
            resp = {"id": req_id, "ok": True, "data": data}
        except Exception as exc:
            resp = {"id": req_id, "ok": False, "error": str(exc)}

        sys.stdout.write("@WB:" + json.dumps(resp) + "\n")
        if reboot_after:
            time.sleep_ms(120)
            machine.reset()
        return True


def main():
    led = LedRingController(pin=14, num_leds=16)
    agent = WorkbenchAgent(led)
    poller = select.poll()
    poller.register(sys.stdin, select.POLLIN)
    rx_buf = []

    print(
        "ESP32 Workbench Agent READY | protocol=%s runtime=%s led=IO%d(%d) mode=%s"
        % (PROTOCOL, RUNTIME, led.pin, led.num_leds, led.mode)
    )

    try:
        next_tick = time.ticks_ms()
        while True:
            wait_ms = time.ticks_diff(next_tick, time.ticks_ms())
            if wait_ms < 0:
                wait_ms = 0
            elif wait_ms > 16:
                wait_ms = 16
            if poller.poll(wait_ms):
                budget = 1024
                while budget > 0 and poller.poll(0):
                    ch = sys.stdin.read(1)
                    if not ch:
                        break
                    budget -= 1
                    if ch == "\n":
                        line = "".join(rx_buf).strip()
                        rx_buf = []
                        if line:
                            agent.dispatch(line)
                    elif ch != "\r":
                        if len(rx_buf) < 1024:
                            rx_buf.append(ch)
            now_ms = time.ticks_ms()
            if time.ticks_diff(now_ms, next_tick) >= 0:
                led.tick()
                next_tick = time.ticks_add(now_ms, 16)
    except KeyboardInterrupt:
        for i in range(led.num_leds):
            led.np[i] = (0, 0, 0)
        led.np.write()


if __name__ == "__main__":
    main()
