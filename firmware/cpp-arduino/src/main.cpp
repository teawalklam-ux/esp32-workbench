#include <Arduino.h>
#include <ArduinoJson.h>
#include <Adafruit_NeoPixel.h>
#include <WiFi.h>
#include <Preferences.h>
#include <Wire.h>
#include <BLEDevice.h>
#include <BLEScan.h>
#include <esp_chip_info.h>
#include <esp_mac.h>
#include <sys/time.h>
#include <time.h>
#include <math.h>

extern "C" uint8_t temprature_sens_read();

static const char* PROTOCOL = "ESPWB/1";
static const char* RUNTIME = "cpp-arduino";
static const char* BOARD_PROFILE = "yurobot-esp32-ez";

static const uint8_t EXPOSED_PINS[] = {
    36, 39, 34, 35, 32, 33, 25, 26, 27, 14, 12, 13,
    23, 22, 1, 3, 21, 19, 18, 5, 17, 16, 4, 0, 2, 15
};

static bool isProtectedPin(int p) {
    return p == 1 || p == 3 || (p >= 6 && p <= 11);
}
static bool isInputOnlyPin(int p) {
    return p == 34 || p == 35 || p == 36 || p == 39;
}
static bool isAdc1Pin(int p) {
    return p == 32 || p == 33 || p == 34 || p == 35 || p == 36 || p == 39;
}
static bool isTouchPin(int p) {
    return p == 0 || p == 2 || p == 4 || p == 12 || p == 13 ||
           p == 14 || p == 15 || p == 27 || p == 32 || p == 33;
}

static const uint8_t RAINBOW[7][3] = {
    {255, 16, 8},
    {255, 88, 0},
    {245, 180, 0},
    {12, 215, 24},
    {0, 195, 225},
    {24, 90, 255},
    {185, 28, 255}
};

struct LedConfig {
    int pin = 14;
    int numLeds = 16;
    String mode = "ai_indicator"; // ai_indicator | rainbow_flow | breathe | solid | off
    int periodMs = 2400;
    float turnsPerColor = 1.5f;
    float colorSpread = 0.62f;
    int direction = 1;
    int waveCount = 1;
    float brightness = 0.24f;
    float gamma = 2.1f;
    uint8_t color[3] = {20, 125, 255};
    int idlePeriodMs = 5400;
    int doubleBlinkIntervalMs = 3600;
    int rotateMs = 3500;
    int heartbeatTimeoutMs = 12000;
};

struct AiItem {
    String agent;
    String state;
    uint8_t color[3];
};

LedConfig ledCfg;
Adafruit_NeoPixel* strip = nullptr;
uint32_t rotMs = 0;
uint32_t colorMs = 0;
uint32_t prevTickMs = 0;
uint32_t idleMs = 0;
uint32_t aiFxMs = 0;
bool aiConnected = false;
uint32_t lastAiRxMs = 0;
uint32_t aiRotEpochMs = 0;
AiItem aiItems[6];
int aiItemCount = 0;

bool timeSynced = false;
bool bleActive = false;
String bleMacStr = "";
String rxLine = "";
Preferences prefs;
String savedSsid = "";
String savedPass = "";
bool wifiAutoConnect = true;
bool wifiConnecting = false;

static uint8_t clampByte(float v) {
    int iv = (int)(v + 0.5f);
    if (iv < 0) return 0;
    if (iv > 255) return 255;
    return (uint8_t)iv;
}

static void hsvToRgb(float h, float s, float v, float& r, float& g, float& b) {
    h = fmodf(h, 1.0f);
    if (h < 0.0f) h += 1.0f;
    int i = (int)(h * 6.0f);
    float f = (h * 6.0f) - i;
    float p = v * (1.0f - s);
    float q = v * (1.0f - f * s);
    float t = v * (1.0f - (1.0f - f) * s);
    switch (i % 6) {
        case 0: r = v; g = t; b = p; break;
        case 1: r = q; g = v; b = p; break;
        case 2: r = p; g = v; b = t; break;
        case 3: r = p; g = q; b = v; break;
        case 4: r = t; g = p; b = v; break;
        default: r = v; g = p; b = q; break;
    }
    r *= 255.0f; g *= 255.0f; b *= 255.0f;
}

static void saveLedPrefs() {
    prefs.begin("espwb_led", false);
    prefs.putInt("pin", ledCfg.pin);
    prefs.putInt("num_leds", ledCfg.numLeds);
    prefs.putString("mode", ledCfg.mode);
    prefs.putInt("period_ms", ledCfg.periodMs);
    prefs.putFloat("turns", ledCfg.turnsPerColor);
    prefs.putFloat("spread", ledCfg.colorSpread);
    prefs.putInt("dir", ledCfg.direction);
    prefs.putInt("waves", ledCfg.waveCount);
    prefs.putFloat("bright", ledCfg.brightness);
    prefs.putFloat("gamma", ledCfg.gamma);
    prefs.putUChar("c0", ledCfg.color[0]);
    prefs.putUChar("c1", ledCfg.color[1]);
    prefs.putUChar("c2", ledCfg.color[2]);
    prefs.putInt("idle_ms", ledCfg.idlePeriodMs);
    prefs.putInt("dbl_ms", ledCfg.doubleBlinkIntervalMs);
    prefs.putInt("rot_ms", ledCfg.rotateMs);
    prefs.putInt("hb_ms", ledCfg.heartbeatTimeoutMs);
    prefs.end();
}

static void loadLedPrefs() {
    prefs.begin("espwb_led", true);
    int p = prefs.getInt("pin", 14);
    if (!isProtectedPin(p) && !isInputOnlyPin(p)) ledCfg.pin = p;
    ledCfg.numLeds = constrain(prefs.getInt("num_leds", 16), 1, 144);
    ledCfg.mode = prefs.getString("mode", "ai_indicator");
    ledCfg.periodMs = constrain(prefs.getInt("period_ms", 2400), 200, 20000);
    ledCfg.turnsPerColor = prefs.getFloat("turns", 1.5f);
    ledCfg.colorSpread = prefs.getFloat("spread", 0.62f);
    ledCfg.direction = prefs.getInt("dir", 1) >= 0 ? 1 : -1;
    ledCfg.waveCount = constrain(prefs.getInt("waves", 1), 1, 4);
    ledCfg.brightness = constrain(prefs.getFloat("bright", 0.24f), 0.02f, 1.0f);
    ledCfg.gamma = constrain(prefs.getFloat("gamma", 2.1f), 1.0f, 4.0f);
    ledCfg.color[0] = prefs.getUChar("c0", 20);
    ledCfg.color[1] = prefs.getUChar("c1", 125);
    ledCfg.color[2] = prefs.getUChar("c2", 255);
    ledCfg.idlePeriodMs = constrain(prefs.getInt("idle_ms", 5400), 1500, 15000);
    ledCfg.doubleBlinkIntervalMs = constrain(prefs.getInt("dbl_ms", 3600), 1200, 10000);
    ledCfg.rotateMs = constrain(prefs.getInt("rot_ms", 3500), 1200, 15000);
    ledCfg.heartbeatTimeoutMs = constrain(prefs.getInt("hb_ms", 12000), 3000, 60000);
    prefs.end();
}

static void sampleRainbow(float pos, float& r, float& g, float& b) {
    float p = fmodf(pos, 7.0f);
    if (p < 0.0f) p += 7.0f;
    int i0 = (int)p;
    if (i0 >= 7) { i0 = 0; p = 0.0f; }
    int i1 = (i0 + 1) % 7;
    float f = p - i0;
    r = RAINBOW[i0][0] + (RAINBOW[i1][0] - RAINBOW[i0][0]) * f;
    g = RAINBOW[i0][1] + (RAINBOW[i1][1] - RAINBOW[i0][1]) * f;
    b = RAINBOW[i0][2] + (RAINBOW[i1][2] - RAINBOW[i0][2]) * f;
}

static void initStrip() {
    if (strip) delete strip;
    strip = new Adafruit_NeoPixel(ledCfg.numLeds, ledCfg.pin, NEO_GRB + NEO_KHZ800);
    strip->begin();
    strip->clear();
    strip->show();
}

static AiItem getEffectiveAiItem(uint32_t now, bool& fallback) {
    AiItem idleItem = {"idle", "idle", {20, 125, 255}};
    if (!aiConnected || (now - lastAiRxMs) > (uint32_t)ledCfg.heartbeatTimeoutMs) {
        aiConnected = false;
        fallback = true;
        return idleItem;
    }
    fallback = false;
    if (aiItemCount <= 0) return idleItem;
    if (aiItemCount == 1) return aiItems[0];
    uint32_t elapsed = now - aiRotEpochMs;
    int idx = (int)((elapsed / (uint32_t)ledCfg.rotateMs) % (uint32_t)aiItemCount);
    return aiItems[idx];
}

static void renderAiIndicator(uint32_t now, uint32_t dt) {
    idleMs = (idleMs + dt) % (uint32_t)(ledCfg.idlePeriodMs * 12);
    aiFxMs = (aiFxMs + dt) % 3600000UL;
    bool fb = false;
    AiItem eff = getEffectiveAiItem(now, fb);
    int n = ledCfg.numLeds;
    float bright = ledCfg.brightness;
    float r0 = eff.color[0], g0 = eff.color[1], b0 = eff.color[2];

    if (eff.state == "error") {
        uint32_t t = aiFxMs % 1050;
        float env = 0.10f;
        if (t < 160) env = 0.08f + 0.92f * powf(sinf(PI * t / 160.0f), 1.4f);
        else if (t < 270) env = 0.08f;
        else if (t < 430) env = 0.08f + 0.92f * powf(sinf(PI * (t - 270) / 160.0f), 1.4f);
        float s = env * bright;
        uint32_t c = strip->Color(clampByte(255.0f * s), clampByte(14.0f * s), clampByte(8.0f * s));
        for (int i = 0; i < n; i++) strip->setPixelColor(i, c);
    } else if (eff.state == "needs_action") {
        float rot = (float)(aiFxMs % 920) / 920.0f;
        float headW = rot * n;
        float headR = fmodf(headW + n * 0.5f, (float)n);
        float pulse = 0.80f + 0.20f * sinf(2.0f * PI * (float)(aiFxMs % 560) / 560.0f);
        for (int i = 0; i < n; i++) {
            float u = fmodf((float)i / n - rot, 1.0f);
            if (u < 0.0f) u += 1.0f;
            float arc = 0.22f + 0.78f * powf(0.5f * (1.0f + cosf(4.0f * PI * u)), 1.5f);
            float bs = arc * pulse * bright;
            float rr = r0 * bs, gg = g0 * bs, bb = b0 * bs;
            float dw = fabsf(i - headW);
            if (dw > n * 0.5f) dw = n - dw;
            if (dw < 1.35f) {
                float w = powf(1.0f - dw / 1.35f, 1.6f);
                float ws = w * bright * 1.15f;
                rr = rr * (1.0f - w) + 255.0f * ws;
                gg = gg * (1.0f - w) + 255.0f * ws;
                bb = bb * (1.0f - w) + 255.0f * ws;
            }
            float dr = fabsf(i - headR);
            if (dr > n * 0.5f) dr = n - dr;
            if (dr < 1.35f) {
                float w = powf(1.0f - dr / 1.35f, 1.6f);
                float rs = w * bright * 1.15f;
                rr = rr * (1.0f - w) + 255.0f * rs;
                gg = gg * (1.0f - w) + 18.0f * rs;
                bb = bb * (1.0f - w) + 10.0f * rs;
            }
            strip->setPixelColor(i, strip->Color(clampByte(rr), clampByte(gg), clampByte(bb)));
        }
    } else if (eff.state == "completed") {
        uint32_t interval = (uint32_t)ledCfg.doubleBlinkIntervalMs;
        uint32_t t = aiFxMs % interval;
        float baseR = 0.14f, env = baseR;
        if (t < 170) { float p = sinf(PI * t / 170.0f); env = baseR + (1.0f - baseR) * p * p; }
        else if (t < 290) env = baseR;
        else if (t < 460) { float p = sinf(PI * (t - 290) / 170.0f); env = baseR + (1.0f - baseR) * p * p; }
        else env = baseR + 0.015f * sinf(2.0f * PI * (float)(t - 460) / max(1UL, interval - 460));
        float s = env * bright;
        float rr = r0 * s, gg = g0 * s, bb = b0 * s;
        if (bright >= 0.05f && max(rr, max(gg, bb)) < 3.0f) {
            float m = max(1.0f, max(r0, max(g0, b0)));
            float boost = 3.2f / m;
            rr = r0 * boost; gg = g0 * boost; bb = b0 * boost;
        }
        uint32_t c = strip->Color(clampByte(rr), clampByte(gg), clampByte(bb));
        for (int i = 0; i < n; i++) strip->setPixelColor(i, c);
    } else if (eff.state == "running") {
        float head = ((float)(aiFxMs % 1320) / 1320.0f) * n;
        for (int i = 0; i < n; i++) {
            float dist = (ledCfg.direction >= 0) ? fmodf(head - i, (float)n) : fmodf(i - head, (float)n);
            if (dist < 0.0f) dist += n;
            float tail = 0.035f, tip = 0.0f;
            if (dist < 0.75f) { tail = 1.0f - 0.12f * dist; tip = 0.22f * (1.0f - dist / 0.75f); }
            else if (dist <= 8.5f) { tail = expf(-(dist - 0.55f) * 0.54f); }
            float s = max(0.035f, tail) * bright;
            float rr = (r0 * (1.0f - tip) + 255.0f * tip) * s;
            float gg = (g0 * (1.0f - tip) + 255.0f * tip) * s;
            float bb = (b0 * (1.0f - tip) + 255.0f * tip) * s;
            strip->setPixelColor(i, strip->Color(clampByte(rr), clampByte(gg), clampByte(bb)));
        }
    } else {
        float ip = (float)ledCfg.idlePeriodMs;
        float phase = (float)(idleMs % (uint32_t)ledCfg.idlePeriodMs) / ip;
        float wave = 0.5f * (1.0f - cosf(2.0f * PI * phase));
        float level = (0.06f + 0.84f * wave * wave) * bright;
        float baseHue = fmodf((float)idleMs / (ip * 12.0f), 1.0f);
        for (int i = 0; i < n; i++) {
            float rc, gc, bc;
            hsvToRgb(baseHue + 0.028f * sinf(2.0f * PI * i / n), 0.90f, 1.0f, rc, gc, bc);
            strip->setPixelColor(i, strip->Color(clampByte(rc * level), clampByte(gc * level), clampByte(bc * level)));
        }
    }
    strip->show();
}

static void tickLed(bool force = false) {
    uint32_t now = millis();
    uint32_t dt = now - prevTickMs;
    prevTickMs = now;
    if (!strip) return;

    if (ledCfg.mode == "ai_indicator") {
        renderAiIndicator(now, dt);
        return;
    }
    if (ledCfg.mode == "off") {
        if (force) { strip->clear(); strip->show(); }
        return;
    }
    if (ledCfg.mode == "solid") {
        if (force) {
            uint8_t r = clampByte(ledCfg.color[0] * ledCfg.brightness);
            uint8_t g = clampByte(ledCfg.color[1] * ledCfg.brightness);
            uint8_t b = clampByte(ledCfg.color[2] * ledCfg.brightness);
            for (int i = 0; i < ledCfg.numLeds; i++) strip->setPixelColor(i, strip->Color(r, g, b));
            strip->show();
        }
        return;
    }

    uint32_t stepMs = max(1, (int)(ledCfg.periodMs * ledCfg.turnsPerColor + 0.5f));
    uint32_t totalColorMs = stepMs * 7;
    rotMs = (rotMs + dt) % ledCfg.periodMs;
    colorMs = (colorMs + dt) % totalColorMs;

    float rotFrac = (float)rotMs / (float)ledCfg.periodMs;
    float baseColor = (float)colorMs / (float)stepMs;

    for (int i = 0; i < ledCfg.numLeds; i++) {
        float u = fmodf(rotFrac + ledCfg.direction * ledCfg.waveCount * (float)i / (float)ledCfg.numLeds, 1.0f);
        if (u < 0.0f) u += 1.0f;
        float wave = 0.5f * (1.0f - cosf(2.0f * PI * u));
        float scale = powf(wave, ledCfg.gamma) * ledCfg.brightness;

        float rb, gb, bb;
        if (ledCfg.mode == "breathe") {
            rb = ledCfg.color[0]; gb = ledCfg.color[1]; bb = ledCfg.color[2];
        } else {
            sampleRainbow(baseColor + ledCfg.colorSpread * (0.5f - u), rb, gb, bb);
        }
        strip->setPixelColor(i, strip->Color(
            clampByte(rb * scale),
            clampByte(gb * scale),
            clampByte(bb * scale)
        ));
    }
    strip->show();
}

static void fillTimeJson(JsonObject obj) {
    time_t now = time(nullptr);
    struct tm tmInfo;
    localtime_r(&now, &tmInfo);
    int year = tmInfo.tm_year + 1900;
    int mon = tmInfo.tm_mon + 1;
    int day = tmInfo.tm_mday;
    int wd = (tmInfo.tm_wday + 6) % 7;
    char buf[32];
    snprintf(buf, sizeof(buf), "%04d-%02d-%02d %02d:%02d:%02d",
             year, mon, day, tmInfo.tm_hour, tmInfo.tm_min, tmInfo.tm_sec);
    obj["year"] = year;
    obj["month"] = mon;
    obj["day"] = day;
    obj["weekday"] = wd;
    obj["hour"] = tmInfo.tm_hour;
    obj["minute"] = tmInfo.tm_min;
    obj["second"] = tmInfo.tm_sec;
    obj["iso"] = buf;
    obj["synced"] = timeSynced || (year >= 2024);
    obj["uptime_ms"] = (uint64_t)millis();
}

static void fillWifiStatus(JsonObject data) {
    bool connected = (WiFi.status() == WL_CONNECTED);
    if (connected) wifiConnecting = false;
    JsonObject sta = data["sta"].to<JsonObject>();
    sta["active"] = (WiFi.getMode() == WIFI_MODE_STA || WiFi.getMode() == WIFI_MODE_APSTA);
    sta["connected"] = connected;
    sta["connecting"] = (wifiConnecting && !connected);
    sta["ssid"] = connected ? WiFi.SSID() : "";
    sta["ip"] = connected ? WiFi.localIP().toString() : "";
    sta["netmask"] = connected ? WiFi.subnetMask().toString() : "";
    sta["gateway"] = connected ? WiFi.gatewayIP().toString() : "";
    sta["dns"] = connected ? WiFi.dnsIP().toString() : "";
    if (connected) sta["rssi"] = WiFi.RSSI();
    else sta["rssi"] = nullptr;
    sta["mac"] = WiFi.macAddress();

    bool apOn = (WiFi.getMode() == WIFI_MODE_AP || WiFi.getMode() == WIFI_MODE_APSTA);
    JsonObject ap = data["ap"].to<JsonObject>();
    ap["active"] = apOn;
    ap["ssid"] = apOn ? WiFi.softAPSSID() : "";
    ap["ip"] = apOn ? WiFi.softAPIP().toString() : "";

    JsonObject saved = data["saved"].to<JsonObject>();
    saved["ssid"] = savedSsid;
    saved["auto_connect"] = wifiAutoConnect;
}

static void fillLedJson(JsonObject obj) {
    obj["pin"] = ledCfg.pin;
    obj["num_leds"] = ledCfg.numLeds;
    obj["mode"] = ledCfg.mode;
    obj["period_ms"] = ledCfg.periodMs;
    obj["turns_per_color"] = ledCfg.turnsPerColor;
    obj["color_spread"] = ledCfg.colorSpread;
    obj["direction"] = ledCfg.direction;
    obj["wave_count"] = ledCfg.waveCount;
    obj["brightness"] = ledCfg.brightness;
    obj["gamma"] = ledCfg.gamma;
    obj["idle_period_ms"] = ledCfg.idlePeriodMs;
    obj["double_blink_interval_ms"] = ledCfg.doubleBlinkIntervalMs;
    obj["rotate_ms"] = ledCfg.rotateMs;
    obj["heartbeat_timeout_ms"] = ledCfg.heartbeatTimeoutMs;
    JsonArray col = obj["color"].to<JsonArray>();
    col.add(ledCfg.color[0]);
    col.add(ledCfg.color[1]);
    col.add(ledCfg.color[2]);
}

static void fillAiJson(JsonObject obj) {
    uint32_t now = millis();
    bool fb = false;
    AiItem eff = getEffectiveAiItem(now, fb);
    obj["mode"] = ledCfg.mode;
    obj["pin"] = ledCfg.pin;
    obj["num_leds"] = ledCfg.numLeds;
    obj["brightness"] = ledCfg.brightness;
    obj["host_linked"] = aiConnected;
    if (lastAiRxMs) obj["heartbeat_age_ms"] = (uint32_t)(now - lastAiRxMs);
    else obj["heartbeat_age_ms"] = nullptr;
    obj["heartbeat_timeout_ms"] = ledCfg.heartbeatTimeoutMs;
    obj["double_blink_interval_ms"] = ledCfg.doubleBlinkIntervalMs;
    obj["rotate_ms"] = ledCfg.rotateMs;
    JsonObject e = obj["effective"].to<JsonObject>();
    e["agent"] = eff.agent;
    e["state"] = eff.state;
    e["fallback"] = fb;
    JsonArray ec = e["color"].to<JsonArray>();
    ec.add(eff.color[0]); ec.add(eff.color[1]); ec.add(eff.color[2]);
}

static void handleCommand(const String& line) {
    if (!line.startsWith("@WB:")) return;
    JsonDocument req;
    DeserializationError err = deserializeJson(req, line.substring(4));
    JsonDocument resp;
    if (err) {
        resp["id"] = nullptr;
        resp["ok"] = false;
        resp["error"] = String("JSON parse error: ") + err.c_str();
        Serial.print("@WB:");
        serializeJson(resp, Serial);
        Serial.println();
        return;
    }

    resp["id"] = req["id"];
    String cmd = req["cmd"] | "";
    JsonObject args = req["args"].as<JsonObject>();
    bool rebootAfter = false;

    if (cmd == "ping") {
        resp["ok"] = true;
        JsonObject d = resp["data"].to<JsonObject>();
        d["pong"] = true;
        d["protocol"] = PROTOCOL;
        d["runtime"] = RUNTIME;
        d["board"] = BOARD_PROFILE;
        d["led_pin"] = ledCfg.pin;
        d["led_mode"] = ledCfg.mode;
    } else if (cmd == "sys.info") {
        resp["ok"] = true;
        JsonObject d = resp["data"].to<JsonObject>();
        uint8_t mac[6];
        esp_efuse_mac_get_default(mac);
        char macBuf[24];
        snprintf(macBuf, sizeof(macBuf), "%02x:%02x:%02x:%02x:%02x:%02x",
                 mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
        d["protocol"] = PROTOCOL;
        d["runtime"] = RUNTIME;
        d["runtime_version"] = String("Arduino-ESP32 ") + ESP.getSdkVersion();
        d["chip"] = String(ESP.getChipModel()) + " (rev " + String(ESP.getChipRevision()) + ")";
        d["board"] = BOARD_PROFILE;
        d["cpu_mhz"] = ESP.getCpuFreqMHz();
        d["flash_bytes"] = ESP.getFlashChipSize();
        d["fs_total_bytes"] = ESP.getFreeSketchSpace() + ESP.getSketchSize();
        d["fs_free_bytes"] = ESP.getFreeSketchSpace();
        d["ram_free_bytes"] = ESP.getFreeHeap();
        d["ram_alloc_bytes"] = ESP.getHeapSize() - ESP.getFreeHeap();
        d["ram_total_bytes"] = ESP.getHeapSize();
        d["mac"] = macBuf;
        d["uptime_ms"] = (uint64_t)millis();
        d["temp_c"] = roundf(((temprature_sens_read() - 32.0f) / 1.8f) * 10.0f) / 10.0f;
        JsonObject cap = d["capabilities"].to<JsonObject>();
        cap["wifi_24g"] = true;
        cap["ble"] = true;
        cap["classic_bt_hw"] = true;
        cap["espnow"] = true;
        cap["dac"] = true;
        cap["touch"] = true;
        cap["rmt"] = true;
        cap["i2s"] = true;
    } else if (cmd == "sys.reboot") {
        resp["ok"] = true;
        resp["data"]["rebooting"] = true;
        rebootAfter = true;
    } else if (cmd == "time.get") {
        resp["ok"] = true;
        fillTimeJson(resp["data"].to<JsonObject>());
    } else if (cmd == "time.set") {
        struct tm t = {};
        t.tm_year = (args["year"] | 2026) - 1900;
        t.tm_mon = (args["month"] | 1) - 1;
        t.tm_mday = args["day"] | 1;
        t.tm_hour = args["hour"] | 0;
        t.tm_min = args["minute"] | 0;
        t.tm_sec = args["second"] | 0;
        struct timeval tv = { .tv_sec = mktime(&t), .tv_usec = 0 };
        settimeofday(&tv, nullptr);
        timeSynced = true;
        resp["ok"] = true;
        fillTimeJson(resp["data"].to<JsonObject>());
    } else if (cmd == "time.ntp") {
        if (WiFi.status() != WL_CONNECTED) {
            resp["ok"] = false;
            resp["error"] = "Wi-Fi not connected";
        } else {
            const char* host = args["host"] | "pool.ntp.org";
            int tz = args["tz_offset"] | 8;
            configTime(tz * 3600L, 0, host);
            struct tm tmInfo;
            if (getLocalTime(&tmInfo, 5000)) {
                timeSynced = true;
                resp["ok"] = true;
                fillTimeJson(resp["data"].to<JsonObject>());
            } else {
                resp["ok"] = false;
                resp["error"] = "NTP sync timeout";
            }
        }
    } else if (cmd == "gpio.snapshot") {
        resp["ok"] = true;
        JsonArray pins = resp["data"]["pins"].to<JsonArray>();
        for (size_t i = 0; i < sizeof(EXPOSED_PINS); i++) {
            int p = EXPOSED_PINS[i];
            JsonObject po = pins.add<JsonObject>();
            po["pin"] = p;
            if (p == 1 || p == 3) po["value"] = nullptr;
            else po["value"] = digitalRead(p);
            String role = "";
            if (p == 1) role = "UART_TX";
            else if (p == 3) role = "UART_RX";
            else if (p == 2) role = "ONBOARD_LED";
            else if (p == ledCfg.pin) role = "LED_RING";
            else if (p == 21) role = "I2C_SDA";
            else if (p == 22) role = "I2C_SCL";
            po["role"] = role;
            po["input_only"] = isInputOnlyPin(p);
            po["protected"] = isProtectedPin(p);
            po["adc1"] = isAdc1Pin(p);
            po["touch"] = isTouchPin(p);
        }
    } else if (cmd == "gpio.set") {
        int p = args["pin"] | -1;
        int v = (args["value"] | 0) ? HIGH : LOW;
        if (p < 0 || isProtectedPin(p) || isInputOnlyPin(p)) {
            resp["ok"] = false;
            resp["error"] = "Pin is protected or input-only";
        } else {
            pinMode(p, OUTPUT);
            digitalWrite(p, v);
            resp["ok"] = true;
            resp["data"]["pin"] = p;
            resp["data"]["value"] = digitalRead(p);
        }
    } else if (cmd == "gpio.read") {
        int p = args["pin"] | -1;
        String mode = args["mode"] | "digital";
        if (p < 0 || isProtectedPin(p)) {
            resp["ok"] = false;
            resp["error"] = "Protected pin";
        } else if (mode == "adc") {
            resp["ok"] = true;
            resp["data"]["pin"] = p;
            resp["data"]["mode"] = "adc";
            resp["data"]["raw"] = analogRead(p);
            resp["data"]["mv"] = analogReadMilliVolts(p);
        } else if (mode == "touch") {
            resp["ok"] = true;
            resp["data"]["pin"] = p;
            resp["data"]["mode"] = "touch";
            resp["data"]["raw"] = touchRead(p);
        } else {
            resp["ok"] = true;
            resp["data"]["pin"] = p;
            resp["data"]["mode"] = "digital";
            resp["data"]["value"] = digitalRead(p);
        }
    } else if (cmd == "i2c.scan") {
        int scl = args["scl"] | 22;
        int sda = args["sda"] | 21;
        Wire.begin(sda, scl, 100000);
        resp["ok"] = true;
        resp["data"]["scl"] = scl;
        resp["data"]["sda"] = sda;
        JsonArray devs = resp["data"]["devices"].to<JsonArray>();
        for (uint8_t addr = 1; addr < 127; addr++) {
            Wire.beginTransmission(addr);
            if (Wire.endTransmission() == 0) {
                char hexBuf[8];
                snprintf(hexBuf, sizeof(hexBuf), "0x%02x", addr);
                JsonObject d = devs.add<JsonObject>();
                d["addr"] = hexBuf;
                d["dec"] = addr;
            }
        }
    } else if (cmd == "wifi.status") {
        resp["ok"] = true;
        fillWifiStatus(resp["data"].to<JsonObject>());
    } else if (cmd == "wifi.scan") {
        WiFi.mode(WIFI_STA);
        int n = WiFi.scanNetworks();
        resp["ok"] = true;
        JsonArray nets = resp["data"]["networks"].to<JsonArray>();
        for (int i = 0; i < n && i < 25; i++) {
            JsonObject o = nets.add<JsonObject>();
            o["ssid"] = WiFi.SSID(i);
            o["bssid"] = WiFi.BSSIDstr(i);
            o["channel"] = WiFi.channel(i);
            o["rssi"] = WiFi.RSSI(i);
            o["auth"] = (WiFi.encryptionType(i) == WIFI_AUTH_OPEN) ? "OPEN" : "WPA/WPA2";
        }
        resp["data"]["count"] = nets.size();
        WiFi.scanDelete();
    } else if (cmd == "wifi.connect") {
        String ssid = args["ssid"] | "";
        String pass = args["password"] | "";
        int timeoutS = args["timeout_s"] | 12;
        bool remember = args["remember"].is<bool>() ? args["remember"].as<bool>() : true;
        WiFi.mode(WIFI_STA);
        WiFi.setAutoReconnect(true);
        wifiConnecting = true;
        WiFi.begin(ssid.c_str(), pass.c_str());
        uint32_t st = millis();
        while (WiFi.status() != WL_CONNECTED && (millis() - st) < (uint32_t)timeoutS * 1000) {
            tickLed();
            delay(50);
        }
        wifiConnecting = false;
        if (WiFi.status() == WL_CONNECTED) {
            if (remember) {
                savedSsid = ssid;
                savedPass = pass;
                wifiAutoConnect = true;
                prefs.begin("espwb_wifi", false);
                prefs.putString("ssid", savedSsid);
                prefs.putString("pass", savedPass);
                prefs.putBool("auto", wifiAutoConnect);
                prefs.end();
            }
            resp["ok"] = true;
            fillWifiStatus(resp["data"].to<JsonObject>());
        } else {
            resp["ok"] = false;
            resp["error"] = "Wi-Fi connect timeout";
        }
    } else if (cmd == "wifi.disconnect") {
        wifiConnecting = false;
        WiFi.disconnect();
        resp["ok"] = true;
        fillWifiStatus(resp["data"].to<JsonObject>());
    } else if (cmd == "wifi.autoconnect") {
        if (args["forget"] | false) {
            savedSsid = "";
            savedPass = "";
            wifiAutoConnect = true;
            prefs.begin("espwb_wifi", false);
            prefs.clear();
            prefs.end();
        } else {
            if (args["auto_connect"].is<bool>()) {
                wifiAutoConnect = args["auto_connect"].as<bool>();
                prefs.begin("espwb_wifi", false);
                prefs.putBool("auto", wifiAutoConnect);
                prefs.end();
            }
            if ((args["connect_now"] | false) && savedSsid.length() > 0) {
                WiFi.mode(WIFI_STA);
                WiFi.setAutoReconnect(true);
                wifiConnecting = true;
                WiFi.begin(savedSsid.c_str(), savedPass.c_str());
            }
        }
        resp["ok"] = true;
        fillWifiStatus(resp["data"].to<JsonObject>());
    } else if (cmd == "wifi.ap") {
        bool en = args["enable"] | true;
        if (en) {
            String ssid = args["ssid"] | "ESP32-Workbench";
            String pass = args["password"] | "";
            WiFi.softAP(ssid.c_str(), pass.length() >= 8 ? pass.c_str() : nullptr);
        } else {
            WiFi.softAPdisconnect(true);
        }
        resp["ok"] = true;
        fillWifiStatus(resp["data"].to<JsonObject>());
    } else if (cmd == "ble.status") {
        resp["ok"] = true;
        JsonObject d = resp["data"].to<JsonObject>();
        d["active"] = bleActive;
        d["mac"] = bleMacStr;
        d["classic_bt_hw"] = true;
        d["runtime_note"] = "C++ Arduino/PlatformIO 架构就绪：可直接挂载 NimBLE HID / Classic BT 触发 iOS 快捷指令。";
    } else if (cmd == "ble.toggle") {
        bool en = args["active"] | (!bleActive);
        if (en && !bleActive) {
            BLEDevice::init("ESP32-Workbench");
            bleMacStr = BLEDevice::getAddress().toString().c_str();
            bleActive = true;
        } else if (!en && bleActive) {
            BLEDevice::deinit(false);
            bleActive = false;
        }
        resp["ok"] = true;
        resp["data"]["active"] = bleActive;
        resp["data"]["mac"] = bleMacStr;
        resp["data"]["classic_bt_hw"] = true;
    } else if (cmd == "ble.scan") {
        int durS = max(1, min(5, (int)((args["duration_ms"] | 2500) / 1000)));
        if (!bleActive) {
            BLEDevice::init("ESP32-Workbench");
            bleMacStr = BLEDevice::getAddress().toString().c_str();
            bleActive = true;
        }
        BLEScan* scan = BLEDevice::getScan();
        scan->setActiveScan(true);
        BLEScanResults* res = scan->start(durS, false);
        resp["ok"] = true;
        JsonArray devs = resp["data"]["devices"].to<JsonArray>();
        if (res) {
            int cnt = min(20, res->getCount());
            for (int i = 0; i < cnt; i++) {
                BLEAdvertisedDevice dev = res->getDevice(i);
                JsonObject o = devs.add<JsonObject>();
                o["mac"] = dev.getAddress().toString().c_str();
                o["name"] = dev.haveName() ? dev.getName().c_str() : "";
                o["rssi"] = dev.getRSSI();
            }
        }
        resp["data"]["count"] = devs.size();
        resp["data"]["mac"] = bleMacStr;
        scan->clearResults();
    } else if (cmd == "led.get") {
        resp["ok"] = true;
        fillLedJson(resp["data"].to<JsonObject>());
    } else if (cmd == "led.set") {
        bool reinit = false;
        if (args["pin"].is<int>()) { ledCfg.pin = args["pin"]; reinit = true; }
        if (args["num_leds"].is<int>()) { ledCfg.numLeds = constrain((int)args["num_leds"], 1, 144); reinit = true; }
        if (reinit) initStrip();
        if (args["mode"].is<const char*>()) ledCfg.mode = args["mode"].as<String>();
        if (args["period_ms"].is<int>()) ledCfg.periodMs = constrain((int)args["period_ms"], 200, 20000);
        if (args["turns_per_color"].is<float>()) ledCfg.turnsPerColor = args["turns_per_color"];
        if (args["color_spread"].is<float>()) ledCfg.colorSpread = args["color_spread"];
        if (args["direction"].is<int>()) ledCfg.direction = ((int)args["direction"] >= 0) ? 1 : -1;
        if (args["brightness"].is<float>()) ledCfg.brightness = constrain((float)args["brightness"], 0.02f, 1.0f);
        if (args["idle_period_ms"].is<int>()) ledCfg.idlePeriodMs = constrain((int)args["idle_period_ms"], 1500, 15000);
        if (args["double_blink_interval_ms"].is<int>()) ledCfg.doubleBlinkIntervalMs = constrain((int)args["double_blink_interval_ms"], 1200, 10000);
        if (args["rotate_ms"].is<int>()) ledCfg.rotateMs = constrain((int)args["rotate_ms"], 1200, 15000);
        if (args["heartbeat_timeout_ms"].is<int>()) ledCfg.heartbeatTimeoutMs = constrain((int)args["heartbeat_timeout_ms"], 3000, 60000);
        if (args["color"].is<JsonArray>() && args["color"].size() == 3) {
            ledCfg.color[0] = args["color"][0];
            ledCfg.color[1] = args["color"][1];
            ledCfg.color[2] = args["color"][2];
        }
        bool save = args["save"].is<bool>() ? args["save"].as<bool>() : true;
        if (save) saveLedPrefs();
        tickLed(true);
        resp["ok"] = true;
        fillLedJson(resp["data"].to<JsonObject>());
    } else if (cmd == "ai.get") {
        resp["ok"] = true;
        fillAiJson(resp["data"].to<JsonObject>());
    } else if (cmd == "ai.sync") {
        uint32_t now = millis();
        lastAiRxMs = now;
        aiConnected = true;
        if (args["rotate_ms"].is<int>()) ledCfg.rotateMs = constrain((int)args["rotate_ms"], 1200, 15000);
        if (args["double_blink_interval_ms"].is<int>()) ledCfg.doubleBlinkIntervalMs = constrain((int)args["double_blink_interval_ms"], 1200, 10000);
        if (args["heartbeat_timeout_ms"].is<int>()) ledCfg.heartbeatTimeoutMs = constrain((int)args["heartbeat_timeout_ms"], 3000, 60000);
        int newCount = 0;
        if (args["items"].is<JsonArray>()) {
            JsonArray arr = args["items"].as<JsonArray>();
            for (JsonObject it : arr) {
                if (newCount >= 6) break;
                aiItems[newCount].agent = it["agent"] | "agent";
                aiItems[newCount].state = it["state"] | "idle";
                JsonArray c = it["color"].as<JsonArray>();
                if (c.size() == 3) {
                    aiItems[newCount].color[0] = c[0];
                    aiItems[newCount].color[1] = c[1];
                    aiItems[newCount].color[2] = c[2];
                } else {
                    aiItems[newCount].color[0] = 20; aiItems[newCount].color[1] = 125; aiItems[newCount].color[2] = 255;
                }
                newCount++;
            }
        }
        aiItemCount = newCount;
        aiRotEpochMs = now;
        if (args["force_mode"] | false) ledCfg.mode = "ai_indicator";
        tickLed(true);
        resp["ok"] = true;
        fillAiJson(resp["data"].to<JsonObject>());
    } else {
        resp["ok"] = false;
        resp["error"] = "Unknown command: " + cmd;
    }

    Serial.print("@WB:");
    serializeJson(resp, Serial);
    Serial.println();
    if (rebootAfter) {
        delay(120);
        ESP.restart();
    }
}

void setup() {
    Serial.begin(115200);
    pinMode(2, OUTPUT);
    loadLedPrefs();
    initStrip();
    prevTickMs = millis();

    prefs.begin("espwb_wifi", true);
    savedSsid = prefs.getString("ssid", "");
    savedPass = prefs.getString("pass", "");
    wifiAutoConnect = prefs.getBool("auto", true);
    prefs.end();
    if (wifiAutoConnect && savedSsid.length() > 0) {
        WiFi.mode(WIFI_STA);
        WiFi.setAutoReconnect(true);
        wifiConnecting = true;
        WiFi.begin(savedSsid.c_str(), savedPass.c_str());
    }

    Serial.printf("ESP32 Workbench Agent READY | protocol=%s runtime=%s led=IO%d(%d) mode=%s\n",
                  PROTOCOL, RUNTIME, ledCfg.pin, ledCfg.numLeds, ledCfg.mode.c_str());
}

void loop() {
    while (Serial.available()) {
        char c = (char)Serial.read();
        if (c == '\n') {
            rxLine.trim();
            if (rxLine.length() > 0) handleCommand(rxLine);
            rxLine = "";
        } else if (c != '\r' && rxLine.length() < 1024) {
            rxLine += c;
        }
    }
    tickLed();
    delay(16);
}
