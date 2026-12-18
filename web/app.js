const LEFT_PINS = [
  { pin: 36, label: "IO36", tags: ["ADC1", "IN"] },
  { pin: 39, label: "IO39", tags: ["ADC1", "IN"] },
  { pin: 34, label: "IO34", tags: ["ADC1", "IN"] },
  { pin: 35, label: "IO35", tags: ["ADC1", "IN"] },
  { pin: 32, label: "IO32", tags: ["ADC1", "Touch"] },
  { pin: 33, label: "IO33", tags: ["ADC1", "Touch"] },
  { pin: 25, label: "IO25", tags: ["DAC1"] },
  { pin: 26, label: "IO26", tags: ["DAC2"] },
  { pin: 27, label: "IO27", tags: ["Touch"] },
  { pin: 14, label: "IO14", tags: ["Touch", "LED"] },
  { pin: 12, label: "IO12", tags: ["Touch", "Strap"] },
  { pin: 13, label: "IO13", tags: ["Touch"] },
];

const RIGHT_PINS = [
  { pin: 23, label: "IO23", tags: ["MOSI"] },
  { pin: 22, label: "IO22", tags: ["SCL"] },
  { pin: 1, label: "TX(1)", tags: ["UART0"] },
  { pin: 3, label: "RX(3)", tags: ["UART0"] },
  { pin: 21, label: "IO21", tags: ["SDA"] },
  { pin: 19, label: "IO19", tags: ["MISO"] },
  { pin: 18, label: "IO18", tags: ["SCK"] },
  { pin: 5, label: "IO5", tags: ["CS", "Strap"] },
  { pin: 17, label: "IO17", tags: ["TX2"] },
  { pin: 16, label: "IO16", tags: ["RX2"] },
  { pin: 4, label: "IO4", tags: ["Touch"] },
  { pin: 0, label: "IO0", tags: ["BOOT", "Strap"] },
  { pin: 2, label: "IO2", tags: ["LED", "Strap"] },
  { pin: 15, label: "IO15", tags: ["Touch", "Strap"] },
];

const ALL_PIN_DEFS = new Map([...LEFT_PINS, ...RIGHT_PINS].map((p) => [p.pin, p]));

const STATE_BADGE_MAP = {
  idle: { label: "空闲", cls: "tag-muted" },
  running: { label: "进行中", cls: "tag-sky" },
  completed: { label: "已完成待看", cls: "tag-emerald" },
  needs_action: { label: "待授权 / 提问", cls: "tag-amber" },
  error: { label: "报错中断", cls: "tag-rose" },
};

const state = {
  connected: false,
  adapterMode: "disconnected",
  runtime: "",
  port: "",
  autoSync: { auto_connect: true, serial_paused: false, last_port: "" },
  aiSnap: null,
  sysInfo: null,
  pinSnapshot: new Map(),
  pinNotes: {},
  selectedPin: 14,
  ledCfg: {
    pin: 14,
    num_leds: 16,
    mode: "ai_indicator",
    brightness: 0.24,
    period_ms: 2400,
    color_spread: 0.62,
    direction: 1,
    color: [20, 125, 255],
    double_blink_interval_ms: 3600,
    rotate_ms: 3500,
  },
  wifiStatus: null,
  bleActive: false,
  logSeq: 0,
  boardEpochOffsetMs: null,
  boardTimeSynced: false,
  boardUptimeBaseMs: null,
  boardUptimeFetchedAt: 0,
  ringDots: [],
};

const $ = (id) => document.getElementById(id);

function showBanner(msg, kind = "info") {
  const el = $("banner");
  el.textContent = msg;
  el.className = `banner is-${kind}`;
  el.classList.remove("hidden");
  clearTimeout(showBanner._timer);
  showBanner._timer = setTimeout(() => el.classList.add("hidden"), 5000);
}

async function apiGet(url) {
  const res = await fetch(url);
  const data = await res.json();
  if (!data.ok) throw new Error(data.error || "请求失败");
  return data;
}

async function apiPost(url, body = {}) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  if (!data.ok) throw new Error(data.error || "操作失败");
  return data;
}

async function rpc(cmd, args = {}) {
  const res = await apiPost("/api/rpc", { cmd, args });
  return res.data;
}

function fmtBytes(n) {
  if (n == null || isNaN(n)) return "--";
  if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(2)} MB`;
  if (n >= 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${n} B`;
}

function fmtUptime(ms) {
  if (ms == null || isNaN(ms)) return "--";
  const sec = Math.floor(ms / 1000);
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function fmtDateObj(d) {
  const pad = (v) => String(v).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

function rssiToPercent(rssi) {
  if (rssi == null) return 0;
  return Math.max(5, Math.min(100, Math.round((rssi + 100) * 1.45)));
}

function escapeHtml(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function hexToRgb(hex) {
  const clean = hex.replace("#", "");
  return [
    parseInt(clean.slice(0, 2), 16),
    parseInt(clean.slice(2, 4), 16),
    parseInt(clean.slice(4, 6), 16),
  ];
}

function hsvToRgb(h, s, v) {
  h = ((h % 1) + 1) % 1;
  const i = Math.floor(h * 6);
  const f = h * 6 - i;
  const p = v * (1 - s);
  const q = v * (1 - f * s);
  const t = v * (1 - (1 - f) * s);
  let r, g, b;
  switch (i % 6) {
    case 0: r = v; g = t; b = p; break;
    case 1: r = q; g = v; b = p; break;
    case 2: r = p; g = v; b = t; break;
    case 3: r = p; g = q; b = v; break;
    case 4: r = t; g = p; b = v; break;
    default: r = v; g = p; b = q; break;
  }
  return [Math.round(r * 255), Math.round(g * 255), Math.round(b * 255)];
}

/* ==================== Tabs ==================== */
document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    const target = btn.dataset.tab;
    document.querySelectorAll(".tab").forEach((b) => {
      b.classList.toggle("active", b === btn);
      b.setAttribute("aria-selected", String(b === btn));
    });
    document.querySelectorAll(".tab-panel").forEach((p) => {
      p.classList.toggle("active", p.id === `tab-${target}`);
    });
  });
});

/* ==================== Live 16-LED Ring SVG Preview ==================== */
function initRingPreviewSvg() {
  const svg = $("ringPreviewSvg");
  const ns = "http://www.w3.org/2000/svg";
  svg.innerHTML = "";
  const track = document.createElementNS(ns, "circle");
  track.setAttribute("cx", "90");
  track.setAttribute("cy", "90");
  track.setAttribute("r", "70");
  track.setAttribute("fill", "none");
  track.setAttribute("stroke", "#253042");
  track.setAttribute("stroke-width", "12");
  svg.appendChild(track);

  state.ringDots = [];
  for (let i = 0; i < 16; i++) {
    const angle = (i / 16) * Math.PI * 2 - Math.PI / 2;
    const x = 90 + Math.cos(angle) * 70;
    const y = 90 + Math.sin(angle) * 70;
    const c = document.createElementNS(ns, "circle");
    c.setAttribute("cx", x.toFixed(1));
    c.setAttribute("cy", y.toFixed(1));
    c.setAttribute("r", "6");
    c.setAttribute("fill", "#1e293b");
    svg.appendChild(c);
    state.ringDots.push(c);
  }
}

function animateRingPreview(ts) {
  if (!state.ringDots.length) {
    requestAnimationFrame(animateRingPreview);
    return;
  }
  const sync = state.aiSnap && state.aiSnap.active_sync;
  const items = (sync && sync.items) || [];
  const rotMs = (sync && sync.rotate_ms) || 3500;
  const dblMs = (sync && sync.double_blink_interval_ms) || 3600;
  let active = { agent: "idle", state: "idle", color: [20, 125, 255] };
  if (items.length === 1) active = items[0];
  else if (items.length > 1) active = items[Math.floor(ts / rotMs) % items.length];

  const [r0, g0, b0] = active.color || [20, 125, 255];
  const st = active.state || "idle";
  const n = 16;

  for (let i = 0; i < n; i++) {
    let r = 20, g = 30, b = 45, alpha = 0.25;
    if (st === "error") {
      const t = ts % 1050;
      let env = 0.14;
      if (t < 160) env = 0.14 + 0.86 * Math.pow(Math.sin((Math.PI * t) / 160), 1.4);
      else if (t >= 270 && t < 430) env = 0.14 + 0.86 * Math.pow(Math.sin((Math.PI * (t - 270)) / 160), 1.4);
      r = 255; g = 24; b = 24; alpha = env;
    } else if (st === "needs_action") {
      const rot = (ts % 920) / 920;
      const headW = rot * n;
      const headR = (headW + n * 0.5) % n;
      const u = ((i / n - rot) % 1 + 1) % 1;
      const arc = 0.25 + 0.75 * Math.pow(0.5 * (1 + Math.cos(4 * Math.PI * u)), 1.4);
      r = r0; g = g0; b = b0; alpha = arc;
      let dw = Math.abs(i - headW); if (dw > 8) dw = 16 - dw;
      let dr = Math.abs(i - headR); if (dr > 8) dr = 16 - dr;
      if (dw < 1.3) { r = 255; g = 255; b = 255; alpha = 1; }
      else if (dr < 1.3) { r = 255; g = 36; b = 24; alpha = 1; }
    } else if (st === "completed") {
      const t = ts % dblMs;
      let env = 0.24;
      if (t < 170) env = 0.24 + 0.76 * Math.pow(Math.sin((Math.PI * t) / 170), 2);
      else if (t >= 290 && t < 460) env = 0.24 + 0.76 * Math.pow(Math.sin((Math.PI * (t - 290)) / 170), 2);
      r = r0; g = g0; b = b0; alpha = env;
    } else if (st === "running") {
      const head = ((ts % 1320) / 1320) * n;
      const dist = ((head - i) % n + n) % n;
      const tail = dist < 0.75 ? 1 : dist <= 8.5 ? Math.exp(-(dist - 0.55) * 0.5) : 0.12;
      r = dist < 0.75 ? Math.round(r0 * 0.78 + 56) : r0;
      g = dist < 0.75 ? Math.round(g0 * 0.78 + 56) : g0;
      b = dist < 0.75 ? Math.round(b0 * 0.78 + 56) : b0;
      alpha = Math.max(0.14, tail);
    } else {
      const phase = (ts % 5400) / 5400;
      const wave = 0.5 * (1 - Math.cos(2 * Math.PI * phase));
      const hue = (ts / (5400 * 12)) % 1;
      const [rh, gh, bh] = hsvToRgb(hue + 0.025 * Math.sin((2 * Math.PI * i) / n), 0.85, 1);
      r = rh; g = gh; b = bh; alpha = 0.16 + 0.8 * wave * wave;
    }
    const dot = state.ringDots[i];
    dot.setAttribute("fill", `rgba(${r},${g},${b},${alpha.toFixed(2)})`);
  }
  requestAnimationFrame(animateRingPreview);
}

/* ==================== AI Status Rendering ==================== */
function renderAiStatus(ai, autoSync) {
  state.aiSnap = ai;
  if (autoSync) state.autoSync = autoSync;

  const sync = ai.active_sync || { state: "idle", items: [] };
  const items = sync.items || [];
  const stateLabelMap = {
    idle: "空闲待机",
    running: "正在进行任务",
    completed: "已完成待查看",
    needs_action: "待授权 / 提问",
    error: "报错 / 中断",
  };
  const fxDescMap = {
    idle: "缓慢变色呼吸",
    running: "彗星追逐",
    completed: "偶尔双闪 + 微底光",
    needs_action: "旋转警示 + 白红点缀",
    error: "独立闪红警示",
  };
  $("aiHeroState").textContent = stateLabelMap[sync.state] || sync.state;
  if (!items.length) {
    $("aiHeroAgent").textContent = fxDescMap.idle;
    $("aiQueueInfo").textContent = "全部空闲 · 缓慢变色呼吸";
  } else {
    const names = items.map((x) => (ai.agents[x.agent] ? ai.agents[x.agent].label : x.agent));
    $("aiHeroAgent").textContent = `${names.join(" / ")} · ${fxDescMap[sync.state] || ""}`;
    $("aiQueueInfo").textContent = items.length > 1
      ? `同级轮播 (${items.length} 个): ${names.join(" ⇄ ")}`
      : `${names[0]} (${stateLabelMap[sync.state]})`;
  }

  // Link status
  const as = state.autoSync || {};
  if (state.connected && state.adapterMode === "espwb") {
    const ageTxt = as.last_sync_age_ms != null ? `上次心跳 ${(as.last_sync_age_ms / 1000).toFixed(1)}s 前` : "已连接";
    $("aiLinkStatus").textContent = `${state.port} 在线 · ${ageTxt}`;
    $("aiLinkStatus").style.color = "#6ee7b7";
  } else if (as.serial_paused) {
    $("aiLinkStatus").textContent = "已手动释放串口（可烧录固件，点顶部「恢复自动回连」恢复）";
    $("aiLinkStatus").style.color = "#fcd34d";
  } else {
    $("aiLinkStatus").textContent = `等待插回 ${as.last_port || "ESP32"}（板端已自动退回变色呼吸待机）`;
    $("aiLinkStatus").style.color = "#94a3b8";
  }

  // Foreground window info
  const fg = ai.foreground || {};
  $("aiFgInfo").textContent = fg.process
    ? `${fg.process}${fg.matched_agent ? ` → 匹配 ${fg.matched_agent}` : ""}`
    : "--";

  // Hook badges
  const hk = ai.hooks_installed || {};
  const badges = [
    ["Antigravity Hook", hk.antigravity],
    ["Codex Hook", hk.codex],
    ["Cursor Hook", hk.cursor],
    ["Windows 通知监听", ai.wpn_status === "ready" && ai.wpn_enabled],
  ];
  $("aiHookBadges").innerHTML = badges
    .map(([name, ok]) => `<span class="tag ${ok ? "tag-emerald" : "tag-muted"}">${name} ${ok ? "✓" : "未就绪"}</span>`)
    .join("");

  // Settings sync (avoid overriding sliders while user drags)
  if (document.activeElement !== $("aiDoubleBlink")) {
    $("aiDoubleBlink").value = ai.double_blink_interval_ms || 3600;
    $("aiDoubleBlinkVal").textContent = `${((ai.double_blink_interval_ms || 3600) / 1000).toFixed(1)} s`;
  }
  if (document.activeElement !== $("aiRotateMs")) {
    $("aiRotateMs").value = ai.rotate_ms || 3500;
    $("aiRotateMsVal").textContent = `${((ai.rotate_ms || 3500) / 1000).toFixed(1)} s`;
  }
  $("chkAutoConnect").checked = !!as.auto_connect;

  // Agent cards
  const cardsBox = $("aiAgentCards");
  const order = ["antigravity", "codex", "cursor", "grok"];
  cardsBox.innerHTML = order
    .filter((k) => ai.agents && ai.agents[k])
    .map((k) => {
      const a = ai.agents[k];
      const badge = STATE_BADGE_MAP[a.state] || STATE_BADGE_MAP.idle;
      const sessTag = a.session_count > 1 ? `<span class="tag tag-muted">${a.session_count} 会话聚合</span>` : "";
      const note = k === "grok" && !a.enabled ? "已按需忽略（勾选可启用）" : escapeHtml(a.reason || "空闲");
      return `<div class="agent-card${a.enabled ? "" : " is-disabled"}" data-agent-card="${k}">
        <div class="agent-card-left">
          <input type="checkbox" class="agent-enable-chk" data-agent="${k}" ${a.enabled ? "checked" : ""} title="启用/忽略该 Agent" />
          <span class="agent-swatch" style="background:${escapeHtml(a.hex)}; box-shadow: 0 0 8px ${escapeHtml(a.hex)};"></span>
          <div class="agent-info">
            <div class="agent-name-row">
              <strong>${escapeHtml(a.label)}</strong>
              <span class="tag ${badge.cls}">${badge.label}</span>
              ${sessTag}
            </div>
            <span class="agent-reason" title="${note}">${note}${a.source ? ` · ${escapeHtml(a.source)}` : ""}</span>
          </div>
        </div>
        <div class="agent-card-right">
          <input type="color" class="agent-color-input" data-agent-color="${k}" value="${escapeHtml(a.hex)}" title="自定义灯效颜色" />
          <button type="button" class="btn btn-ghost btn-sm" data-agent-clear="${k}" ${a.state === "idle" ? "disabled" : ""}>清除</button>
        </div>
      </div>`;
    })
    .join("");

  // Bind card controls
  cardsBox.querySelectorAll(".agent-enable-chk").forEach((chk) => {
    chk.addEventListener("change", async (e) => {
      const ak = e.target.dataset.agent;
      try {
        const res = await apiPost("/api/ai/config", { agents: { [ak]: { enabled: e.target.checked } } });
        renderAiStatus(res.ai, state.autoSync);
      } catch (err) {
        showBanner(err.message, "err");
      }
    });
  });
  cardsBox.querySelectorAll(".agent-color-input").forEach((inp) => {
    inp.addEventListener("change", async (e) => {
      const ak = e.target.dataset.agentColor;
      try {
        const res = await apiPost("/api/ai/config", { agents: { [ak]: { color: hexToRgb(e.target.value) } } });
        renderAiStatus(res.ai, state.autoSync);
        showBanner(`已更新 ${ak} 指示灯颜色`, "ok");
      } catch (err) {
        showBanner(err.message, "err");
      }
    });
  });
  cardsBox.querySelectorAll("[data-agent-clear]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        const res = await apiPost("/api/ai/clear", { agent: btn.dataset.agentClear });
        renderAiStatus(res.ai, state.autoSync);
      } catch (err) {
        showBanner(err.message, "err");
      }
    });
  });

  // Recent events
  const evBox = $("aiEventsBox");
  const evs = ai.recent_events || [];
  if (!evs.length) {
    evBox.innerHTML = `<span class="muted">暂无 Agent 状态事件（当你使用 Antigravity / Codex / Cursor 时将实时出现在此）</span>`;
  } else {
    evBox.innerHTML = evs
      .map(
        (ev) => `<div class="ev-row">
          <span class="ev-ts">${escapeHtml(ev.ts)}</span>
          <span class="ev-src">[${escapeHtml(ev.agent)}/${escapeHtml(ev.source)}]</span>
          <span class="ev-msg">${escapeHtml(ev.state)} · ${escapeHtml(ev.reason)}</span>
        </div>`
      )
      .join("");
  }
}

async function pollAiStatus() {
  try {
    const res = await apiGet("/api/ai/status");
    renderAiStatus(res.ai, res.auto_sync);
    // Reflect auto-reconnect changes in topbar without flickering
    if (res.connected !== state.connected || (res.auto_sync && res.auto_sync.serial_paused !== state.autoSync.serial_paused)) {
      const stRes = await apiGet("/api/status");
      const wasConnected = state.connected;
      applyConnectionStatus(stRes.status, stRes.auto_sync);
      if (!wasConnected && stRes.status.connected && stRes.status.adapter_mode === "espwb") {
        loadAllBoardData();
      }
    }
  } catch (_) {}
}

/* ==================== Port Scan & Connection ==================== */
async function scanPorts(silent = false) {
  const btn = $("btnScanPorts");
  btn.disabled = true;
  try {
    const { ports } = await apiGet("/api/ports");
    const sel = $("portSelect");
    const prev = sel.value || state.port || (state.autoSync && state.autoSync.last_port) || "";
    sel.innerHTML = "";
    if (!ports.length) {
      sel.innerHTML = `<option value="">未发现串口设备（请检查 USB 线）</option>`;
      if (!silent) showBanner("扫描完成：当前未发现任何串口设备", "err");
      return;
    }
    for (const p of ports) {
      const opt = document.createElement("option");
      opt.value = p.device;
      const hint = p.chip_hint ? ` · ${p.chip_hint}` : "";
      opt.textContent = `${p.device}${hint}${p.vid ? ` (${p.vid})` : ""}`;
      sel.appendChild(opt);
    }
    if (prev && ports.some((p) => p.device.toUpperCase() === prev.toUpperCase())) {
      sel.value = ports.find((p) => p.device.toUpperCase() === prev.toUpperCase()).device;
    }
    if (!silent) showBanner(`扫描完成：发现 ${ports.length} 个串口设备`, "info");
  } catch (err) {
    if (!silent) showBanner(`扫描串口失败：${err.message}`, "err");
  } finally {
    btn.disabled = false;
  }
}

function applyConnectionStatus(st, autoSync) {
  state.connected = !!st.connected;
  state.adapterMode = st.adapter_mode || "disconnected";
  state.runtime = st.runtime || "";
  state.port = st.port || "";
  if (autoSync) state.autoSync = autoSync;

  const paused = !!(state.autoSync && state.autoSync.serial_paused);
  $("btnConnect").classList.toggle("hidden", state.connected);
  $("btnDisconnect").classList.toggle("hidden", !state.connected);
  $("btnResumeAuto").classList.toggle("hidden", state.connected || !paused);
  $("emptyPrompt").classList.toggle("hidden", state.connected);

  const pill = $("connPill");
  const pillText = $("connPillText");
  pill.classList.remove("is-online", "is-offline", "is-warn");

  if (!state.connected) {
    if (paused) {
      pill.classList.add("is-warn");
      pillText.textContent = "已释放串口 (可烧录)";
    } else {
      pill.classList.add("is-offline");
      pillText.textContent = state.autoSync.auto_connect ? `等待自动重连 ${state.autoSync.last_port || ""}` : "未连接";
    }
  } else if (state.adapterMode === "espwb") {
    pill.classList.add("is-online");
    const rt = state.runtime === "cpp-arduino" ? "C++" : state.runtime === "micropython" ? "MicroPython" : state.runtime;
    pillText.textContent = `${state.port} · ESPWB (${rt})`;
  } else if (state.adapterMode === "mpy_repl") {
    pill.classList.add("is-warn");
    pillText.textContent = `${state.port} · MPy REPL`;
  } else {
    pill.classList.add("is-warn");
    pillText.textContent = `${state.port} · Raw Serial`;
  }

  if (st.boot_info && Object.keys(st.boot_info).length) {
    $("bootInfoPre").textContent = JSON.stringify(st.boot_info, null, 2);
  }
  if (st.sys_info && Object.keys(st.sys_info).length) {
    renderSysInfo(st.sys_info);
  }
}

async function connectBoard() {
  const port = $("portSelect").value;
  if (!port) {
    showBanner("请先点击「扫描串口」并选择一个 COM 口", "err");
    return;
  }
  const btn = $("btnConnect");
  btn.disabled = true;
  btn.textContent = "正在握手...";
  try {
    const { status, auto_sync } = await apiPost("/api/connect", {
      port,
      baudrate: Number($("baudSelect").value),
      mode: $("modeSelect").value,
    });
    applyConnectionStatus(status, auto_sync);
    if (status.adapter_mode === "espwb") {
      showBanner(`已连接 ${port}（已记住该串口用于插电即用）`, "ok");
      await loadAllBoardData();
    } else {
      showBanner(`已连接 ${port}（${status.adapter_mode} 模式）`, "info");
    }
  } catch (err) {
    showBanner(`连接失败：${err.message}`, "err");
  } finally {
    btn.disabled = false;
    btn.textContent = "连接开发板";
  }
}

async function disconnectBoard() {
  try {
    const { status, auto_sync } = await apiPost("/api/disconnect", { pause_auto: true });
    applyConnectionStatus(status, auto_sync);
    state.boardEpochOffsetMs = null;
    state.boardUptimeBaseMs = null;
    showBanner("已释放串口并暂停自动回连，现在可安全烧录固件；烧录完点「恢复自动回连」即可", "info");
  } catch (err) {
    showBanner(`释放串口失败：${err.message}`, "err");
  }
}

async function resumeAutoConnect() {
  try {
    const { status, auto_sync } = await apiPost("/api/serial/autoconnect", { auto_connect: true, serial_paused: false });
    applyConnectionStatus(status, auto_sync);
    showBanner("已恢复插电即用自动回连，正在重新连接 ESP32...", "ok");
  } catch (err) {
    showBanner(err.message, "err");
  }
}

async function loadAllBoardData() {
  if (!state.connected || state.adapterMode !== "espwb") return;
  await Promise.allSettled([
    refreshSysInfo(),
    refreshBoardTime(),
    refreshGpioSnapshot(),
    refreshLedState(),
    refreshWifiStatus(),
    refreshBleStatus(),
  ]);
}

/* ==================== Hardware & Time ==================== */
function renderSysInfo(info) {
  state.sysInfo = info;
  $("mChip").textContent = info.chip || "--";
  $("mRuntime").textContent = info.runtime_version || info.runtime || "--";
  $("mCpu").textContent = info.cpu_mhz ? `${info.cpu_mhz} MHz` : "--";
  $("mMac").textContent = info.mac || "--";
  $("mFlash").textContent = fmtBytes(info.flash_bytes);
  const tempTxt = info.temp_c != null ? `${info.temp_c}°C` : "--";
  $("mTempUptime").textContent = `${tempTxt} · ${fmtUptime(info.uptime_ms)}`;

  if (info.ram_total_bytes) {
    const pct = Math.min(100, Math.round(((info.ram_alloc_bytes || 0) / info.ram_total_bytes) * 100));
    $("mRamText").textContent = `已用 ${fmtBytes(info.ram_alloc_bytes)} / 总 ${fmtBytes(info.ram_total_bytes)} (${pct}%)`;
    $("mRamBar").style.width = `${pct}%`;
  }
  if (info.fs_total_bytes) {
    const used = info.fs_total_bytes - (info.fs_free_bytes || 0);
    const pct = Math.min(100, Math.round((used / info.fs_total_bytes) * 100));
    $("mFsText").textContent = `剩余 ${fmtBytes(info.fs_free_bytes)} / 总 ${fmtBytes(info.fs_total_bytes)}`;
    $("mFsBar").style.width = `${pct}%`;
  }

  const caps = info.capabilities || {};
  const labels = [
    ["wifi_24g", "Wi-Fi 2.4G"],
    ["ble", "BLE 4.2"],
    ["classic_bt_hw", "Classic BT"],
    ["espnow", "ESP-NOW"],
    ["dac", "双路 DAC"],
    ["touch", "10路触摸"],
    ["rmt", "RMT / NeoPixel"],
    ["i2s", "I2S 音频"],
  ];
  $("capBadges").innerHTML = labels
    .filter(([k]) => caps[k])
    .map(([, txt]) => `<span class="tag tag-emerald">${txt}</span>`)
    .join("");
}

async function refreshSysInfo() {
  const info = await rpc("sys.info");
  renderSysInfo(info);
}

function applyBoardTime(t) {
  const dt = new Date(t.year, t.month - 1, t.day, t.hour, t.minute, t.second);
  state.boardEpochOffsetMs = dt.getTime() - Date.now();
  state.boardTimeSynced = !!t.synced;
  state.boardUptimeBaseMs = t.uptime_ms;
  state.boardUptimeFetchedAt = Date.now();

  const badge = $("timeSyncBadge");
  badge.textContent = t.synced ? "已校时" : "未校时 (默认时间)";
  badge.className = `tag ${t.synced ? "tag-emerald" : "tag-amber"}`;
  tickClocks();
}

async function refreshBoardTime() {
  const t = await rpc("time.get");
  applyBoardTime(t);
}

function tickClocks() {
  const now = new Date();
  $("hostClock").textContent = fmtDateObj(now);
  if (state.connected && state.boardEpochOffsetMs != null) {
    const bNow = new Date(Date.now() + state.boardEpochOffsetMs);
    $("boardClock").textContent = fmtDateObj(bNow);
    const up = (state.boardUptimeBaseMs || 0) + (Date.now() - state.boardUptimeFetchedAt);
    $("boardUptime").textContent = fmtUptime(up);
  } else {
    $("boardClock").textContent = "---- -- -- --:--:--";
    $("boardUptime").textContent = "--";
  }
}

/* ==================== LED Ring Control ==================== */
function renderLedState(cfg) {
  state.ledCfg = { ...state.ledCfg, ...cfg };
  $("ledStatusTag").textContent = `IO${state.ledCfg.pin || 14} · ${state.ledCfg.num_leds || 16} LED`;
  $("aiModeBadge").textContent = state.ledCfg.mode === "ai_indicator" ? "AI 指示灯模式" : `手动模式: ${state.ledCfg.mode}`;
  $("aiModeBadge").className = `tag ${state.ledCfg.mode === "ai_indicator" ? "tag-emerald" : "tag-amber"}`;

  document.querySelectorAll("#ledModePills .pill").forEach((p) => {
    p.classList.toggle("active", p.dataset.ledMode === state.ledCfg.mode);
  });
  const bPct = Math.round((state.ledCfg.brightness || 0) * 100);
  $("ledBrightness").value = bPct;
  $("ledBrightnessVal").textContent = `${bPct}%`;
  if (document.activeElement !== $("aiBrightness")) {
    $("aiBrightness").value = Math.min(80, Math.max(5, bPct));
    $("aiBrightnessVal").textContent = `${bPct}%`;
  }
  $("ledPeriod").value = state.ledCfg.period_ms || 2400;
  $("ledPeriodVal").textContent = `${state.ledCfg.period_ms || 2400} ms`;
  const sp = Math.round((state.ledCfg.color_spread ?? 0.62) * 100);
  $("ledSpread").value = sp;
  $("ledSpreadVal").textContent = (sp / 100).toFixed(2);
  if (Array.isArray(state.ledCfg.color) && state.ledCfg.color.length === 3) {
    const hex = "#" + state.ledCfg.color.map((c) => Number(c).toString(16).padStart(2, "0")).join("");
    $("ledColorPicker").value = hex;
  }
}

async function refreshLedState() {
  const cfg = await rpc("led.get");
  renderLedState(cfg);
}

async function pushLedPatch(patch) {
  if (!state.connected || state.adapterMode !== "espwb") {
    showBanner("请先在 ESPWB 模式下连接开发板", "err");
    return;
  }
  try {
    const cfg = await rpc("led.set", { ...patch, save: true });
    renderLedState(cfg);
  } catch (err) {
    showBanner(`更新灯环失败：${err.message}`, "err");
  }
}

/* ==================== Pinout Map & Inspector ==================== */
async function loadPinNotes() {
  try {
    const { notes } = await apiGet("/api/pin-notes");
    state.pinNotes = notes || {};
    renderBoardPins();
    renderInspector();
  } catch (_) {}
}

function buildPinButton(def) {
  const snap = state.pinSnapshot.get(def.pin);
  const note = state.pinNotes[String(def.pin)];
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = `pin-row${state.selectedPin === def.pin ? " selected" : ""}`;
  btn.dataset.pin = String(def.pin);

  let dotClass = "lvl-dot";
  if (snap) {
    if (snap.protected) dotClass += " protected";
    else if (snap.value === 1) dotClass += " high";
    else if (snap.value === 0) dotClass += " low";
  }

  const noteHtml = note && note.device ? `<span class="pin-note-tag" title="${escapeHtml(note.device)}">${escapeHtml(note.device)}</span>` : "";
  const capHtml = `<span class="pin-cap">${def.tags.join("/")}</span>`;

  btn.innerHTML = `
    <span class="pin-main">
      <span class="${dotClass}"></span>
      <span class="pin-id">${def.label}</span>
      ${noteHtml}
    </span>
    <span class="pin-meta">${capHtml}</span>
  `;
  btn.addEventListener("click", () => {
    state.selectedPin = def.pin;
    renderBoardPins();
    renderInspector();
  });
  return btn;
}

function renderBoardPins() {
  const left = $("leftPinCol");
  const right = $("rightPinCol");
  left.innerHTML = "";
  right.innerHTML = "";
  LEFT_PINS.forEach((d) => left.appendChild(buildPinButton(d)));
  RIGHT_PINS.forEach((d) => right.appendChild(buildPinButton(d)));

  const io2 = state.pinSnapshot.get(2);
  $("io2Dot").className = `led-dot${io2 && io2.value === 1 ? " on-blue" : ""}`;
}

function renderInspector() {
  const pin = state.selectedPin;
  const def = ALL_PIN_DEFS.get(pin);
  const snap = state.pinSnapshot.get(pin);
  const note = state.pinNotes[String(pin)] || {};

  $("inspTitle").textContent = def ? `${def.label} (GPIO ${pin})` : `GPIO ${pin}`;
  $("inspSub").textContent = snap && snap.role ? `当前固件角色：${snap.role}` : "通用 GPIO 引脚";

  const lvlTag = $("inspLevelTag");
  if (!snap || snap.value == null) {
    lvlTag.textContent = snap && snap.protected ? "串口保留" : "未读取";
    lvlTag.className = "tag tag-muted";
  } else if (snap.value === 1) {
    lvlTag.textContent = "HIGH (1)";
    lvlTag.className = "tag tag-emerald";
  } else {
    lvlTag.textContent = "LOW (0)";
    lvlTag.className = "tag tag-muted";
  }

  const caps = [];
  if (def) def.tags.forEach((t) => caps.push(`<span class="tag tag-sky">${t}</span>`));
  if (snap) {
    if (snap.input_only) caps.push(`<span class="tag tag-amber">仅输入 (Input-Only)</span>`);
    if (snap.protected) caps.push(`<span class="tag tag-rose">受保护引脚</span>`);
    if (snap.adc1) caps.push(`<span class="tag tag-emerald">12-bit ADC1</span>`);
    if (snap.touch) caps.push(`<span class="tag tag-emerald">电容触摸</span>`);
  }
  $("inspCaps").innerHTML = caps.join("");

  const canOutput = !(snap && (snap.protected || snap.input_only)) && ![1, 3, 34, 35, 36, 39].includes(pin);
  $("btnPinHigh").disabled = !canOutput;
  $("btnPinLow").disabled = !canOutput;
  $("btnPinReadAdc").disabled = ![32, 33, 34, 35, 36, 39].includes(pin);
  $("btnPinReadTouch").disabled = ![0, 2, 4, 12, 13, 14, 15, 27, 32, 33].includes(pin);

  $("noteDevice").value = note.device || "";
  $("noteBus").value = note.bus || "";
  $("noteRemark").value = note.note || "";
}

async function refreshGpioSnapshot() {
  const data = await rpc("gpio.snapshot");
  state.pinSnapshot.clear();
  for (const p of data.pins || []) {
    state.pinSnapshot.set(p.pin, p);
  }
  renderBoardPins();
  renderInspector();
}

/* ==================== Wi-Fi & BLE ==================== */
function renderWifiStatus(ws) {
  state.wifiStatus = ws;
  const sta = ws.sta || {};
  const ap = ws.ap || {};
  const saved = ws.saved || {};

  if (sta.connected) {
    $("wStaState").textContent = `已连接 · ${sta.ssid}`;
  } else if (sta.connecting) {
    $("wStaState").textContent = `正在自动回连 ${saved.ssid || "..."}`;
    clearTimeout(renderWifiStatus._poll);
    renderWifiStatus._poll = setTimeout(() => {
      if (state.connected && state.adapterMode === "espwb") {
        refreshWifiStatus().catch(() => {});
      }
    }, 2500);
  } else {
    $("wStaState").textContent = sta.active ? "已开启 (未连网)" : "未开启";
  }

  $("wStaIp").textContent = sta.connected ? `${sta.ip} (${sta.rssi ?? "--"} dBm)` : "--";
  $("wStaMac").textContent = sta.mac || "--";
  $("wApState").textContent = ap.active ? `开启 · ${ap.ssid} (${ap.ip})` : "已关闭";

  const savedTag = $("wifiSavedTag");
  if (saved.ssid) {
    savedTag.textContent = `已存：${saved.ssid} · 自动连：${saved.auto_connect ? "开" : "关"}`;
    savedTag.className = `tag ${saved.auto_connect ? "tag-emerald" : "tag-amber"}`;
  } else {
    savedTag.textContent = "未保存 Wi-Fi";
    savedTag.className = "tag tag-muted";
  }
}

async function refreshWifiStatus() {
  const ws = await rpc("wifi.status");
  renderWifiStatus(ws);
}

function renderBleStatus(bs) {
  state.bleActive = !!bs.active;
  $("bActive").textContent = bs.active ? "已开启 (Active)" : "已关闭 (Idle)";
  $("bMac").textContent = bs.mac || "--";
  if (bs.runtime_note) {
    $("bleRuntimeNote").textContent = bs.runtime_note;
  }
}

async function refreshBleStatus() {
  const bs = await rpc("ble.status");
  renderBleStatus(bs);
}

/* ==================== Serial Console Polling ==================== */
async function pollLogs() {
  try {
    const res = await apiGet(`/api/logs?since=${state.logSeq}`);
    if (res.items && res.items.length) {
      const box = $("terminalOut");
      const nearBottom = box.scrollTop + box.clientHeight >= box.scrollHeight - 40;
      const frag = document.createDocumentFragment();
      for (const item of res.items) {
        const div = document.createElement("div");
        div.className = `log-line log-${item.dir}`;
        const prefix = item.dir === "tx" ? ">> " : item.dir === "sys" ? "[SYS] " : item.dir === "wb" ? "[WB] " : "";
        div.innerHTML = `<span class="log-ts">${escapeHtml(item.ts)}</span>${escapeHtml(prefix + item.text)}`;
        frag.appendChild(div);
      }
      box.appendChild(frag);
      while (box.childNodes.length > 350) box.removeChild(box.firstChild);
      if (nearBottom) box.scrollTop = box.scrollHeight;
      state.logSeq = res.seq;
    }
  } catch (_) {}
}

/* ==================== Event Bindings ==================== */
$("btnScanPorts").addEventListener("click", () => scanPorts(false));
$("btnConnect").addEventListener("click", connectBoard);
$("btnDisconnect").addEventListener("click", disconnectBoard);
$("btnResumeAuto").addEventListener("click", resumeAutoConnect);

/* AI Indicator Tab Events */
$("btnAiClearAll").addEventListener("click", async () => {
  try {
    const res = await apiPost("/api/ai/clear", { agent: "all" });
    renderAiStatus(res.ai, state.autoSync);
    showBanner("已清除全部 Agent 状态，恢复空闲渐变呼吸", "ok");
  } catch (err) {
    showBanner(err.message, "err");
  }
});

document.querySelectorAll("[data-ai-test]").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const st = btn.dataset.aiTest;
    const ag = btn.dataset.aiAgent;
    try {
      await apiPost("/api/ai/clear", { agent: "all" });
      const res = await apiPost("/api/ai/test", { agent: ag, state: st, reason: `实机灯效预览: ${btn.textContent.trim()}` });
      renderAiStatus(res.ai, state.autoSync);
      showBanner(`正在实机演示：${btn.textContent.trim()}`, "ok");
    } catch (err) {
      showBanner(err.message, "err");
    }
  });
});

$("btnAiTestRotate").addEventListener("click", async () => {
  try {
    await apiPost("/api/ai/clear", { agent: "all" });
    await apiPost("/api/ai/test", { agent: "antigravity", state: "needs_action", reason: "轮播测试: Antigravity 待授权" });
    const res = await apiPost("/api/ai/test", { agent: "codex", state: "needs_action", reason: "轮播测试: Codex 待授权" });
    renderAiStatus(res.ai, state.autoSync);
    showBanner("已触发多 Agent 同级轮播演示（蓝 ⇄ 紫 每 3.5 秒交替）", "ok");
  } catch (err) {
    showBanner(err.message, "err");
  }
});

$("aiBrightness").addEventListener("input", (e) => {
  $("aiBrightnessVal").textContent = `${e.target.value}%`;
});
$("aiBrightness").addEventListener("change", (e) => {
  pushLedPatch({ brightness: Number(e.target.value) / 100 });
});

$("aiDoubleBlink").addEventListener("input", (e) => {
  $("aiDoubleBlinkVal").textContent = `${(Number(e.target.value) / 1000).toFixed(1)} s`;
});
$("aiDoubleBlink").addEventListener("change", async (e) => {
  const val = Number(e.target.value);
  try {
    const res = await apiPost("/api/ai/config", { double_blink_interval_ms: val });
    renderAiStatus(res.ai, state.autoSync);
    if (state.connected && state.adapterMode === "espwb") {
      await pushLedPatch({ double_blink_interval_ms: val });
    }
  } catch (err) {
    showBanner(err.message, "err");
  }
});

$("aiRotateMs").addEventListener("input", (e) => {
  $("aiRotateMsVal").textContent = `${(Number(e.target.value) / 1000).toFixed(1)} s`;
});
$("aiRotateMs").addEventListener("change", async (e) => {
  const val = Number(e.target.value);
  try {
    const res = await apiPost("/api/ai/config", { rotate_ms: val });
    renderAiStatus(res.ai, state.autoSync);
    if (state.connected && state.adapterMode === "espwb") {
      await pushLedPatch({ rotate_ms: val });
    }
  } catch (err) {
    showBanner(err.message, "err");
  }
});

$("chkAutoConnect").addEventListener("change", async (e) => {
  try {
    const { status, auto_sync } = await apiPost("/api/serial/autoconnect", {
      auto_connect: e.target.checked,
      serial_paused: !e.target.checked,
    });
    applyConnectionStatus(status, auto_sync);
    showBanner(e.target.checked ? "已开启插电即用自动回连" : "已关闭自动回连", "info");
  } catch (err) {
    showBanner(err.message, "err");
  }
});

$("btnForceAiMode").addEventListener("click", () => pushLedPatch({ mode: "ai_indicator" }));

/* Overview & Hardware Events */
$("btnRefreshSys").addEventListener("click", async () => {
  try {
    await refreshSysInfo();
    showBanner("硬件参数已刷新", "ok");
  } catch (err) {
    showBanner(err.message, "err");
  }
});

$("btnRebootBoard").addEventListener("click", async () => {
  try {
    await rpc("sys.reboot");
    showBanner("已发送软重启指令，等待开发板重启（约 2 秒）", "info");
    setTimeout(() => loadAllBoardData(), 2200);
  } catch (err) {
    showBanner(err.message, "err");
  }
});

$("btnReadTime").addEventListener("click", async () => {
  try {
    await refreshBoardTime();
    showBanner("已读取开发板当前 RTC 时间", "ok");
  } catch (err) {
    showBanner(err.message, "err");
  }
});

$("btnSyncPcTime").addEventListener("click", async () => {
  try {
    const { data } = await apiPost("/api/time/sync-pc");
    applyBoardTime(data);
    showBanner(`已将电脑当前时间同步至开发板：${data.iso}`, "ok");
  } catch (err) {
    showBanner(`校时失败：${err.message}`, "err");
  }
});

$("btnSyncNtp").addEventListener("click", async () => {
  const btn = $("btnSyncNtp");
  btn.disabled = true;
  try {
    const data = await rpc("time.ntp", { host: "pool.ntp.org", tz_offset: 8 });
    applyBoardTime(data);
    showBanner(`NTP 网络校时成功 (UTC+8)：${data.iso}`, "ok");
  } catch (err) {
    showBanner(`NTP 校时失败：${err.message}`, "err");
  } finally {
    btn.disabled = false;
  }
});

/* LED Events */
document.querySelectorAll("#ledModePills .pill").forEach((btn) => {
  btn.addEventListener("click", () => pushLedPatch({ mode: btn.dataset.ledMode }));
});

$("ledBrightness").addEventListener("input", (e) => {
  $("ledBrightnessVal").textContent = `${e.target.value}%`;
});
$("ledBrightness").addEventListener("change", (e) => {
  pushLedPatch({ brightness: Number(e.target.value) / 100 });
});

$("ledPeriod").addEventListener("input", (e) => {
  $("ledPeriodVal").textContent = `${e.target.value} ms`;
});
$("ledPeriod").addEventListener("change", (e) => {
  pushLedPatch({ period_ms: Number(e.target.value) });
});

$("ledSpread").addEventListener("input", (e) => {
  $("ledSpreadVal").textContent = (Number(e.target.value) / 100).toFixed(2);
});
$("ledSpread").addEventListener("change", (e) => {
  pushLedPatch({ color_spread: Number(e.target.value) / 100 });
});

$("ledColorPicker").addEventListener("change", (e) => {
  pushLedPatch({ color: hexToRgb(e.target.value) });
});

$("btnLedReverse").addEventListener("click", () => {
  pushLedPatch({ direction: -(state.ledCfg.direction || 1) });
});

/* GPIO & I2C Events */
$("btnRefreshGpio").addEventListener("click", async () => {
  try {
    await refreshGpioSnapshot();
    showBanner("已刷新全部暴露引脚电平状态", "ok");
  } catch (err) {
    showBanner(err.message, "err");
  }
});

$("btnToggleIo2").addEventListener("click", async () => {
  try {
    const cur = state.pinSnapshot.get(2);
    const nextVal = cur && cur.value === 1 ? 0 : 1;
    await rpc("gpio.set", { pin: 2, value: nextVal });
    await refreshGpioSnapshot();
    showBanner(`板载 IO2 蓝色指示灯已设为 ${nextVal ? "亮 (1)" : "灭 (0)"}`, "ok");
  } catch (err) {
    showBanner(err.message, "err");
  }
});

$("btnPcbReset").addEventListener("click", async () => {
  try {
    await apiPost("/api/serial/reset");
    showBanner("已向 CH340 RTS 发送硬件复位脉冲", "info");
    setTimeout(() => loadAllBoardData(), 2000);
  } catch (err) {
    showBanner(err.message, "err");
  }
});

$("btnScanI2c").addEventListener("click", async () => {
  const btn = $("btnScanI2c");
  btn.disabled = true;
  try {
    const res = await rpc("i2c.scan", { scl: 22, sda: 21 });
    const devs = res.devices || [];
    $("i2cSummary").textContent = devs.length
      ? `发现 ${devs.length} 个 I2C 外设`
      : "总线正常，当前未检测到挂接的 I2C 模块";
    $("i2cDevices").innerHTML = devs.length
      ? devs
          .map(
            (d) =>
              `<div class="i2c-chip"><span class="tag tag-sky">${escapeHtml(d.addr)}</span><span>${escapeHtml(d.guess)}</span></div>`
          )
          .join("")
      : `<span class="muted">可将 OLED (0x3C)、BME280 (0x76)、MPU6050 (0x68)、VL53L0X (0x29) 等直接插到右下角 I2C 4P 口后重新扫描</span>`;
  } catch (err) {
    showBanner(`I2C 扫描失败：${err.message}`, "err");
  } finally {
    btn.disabled = false;
  }
});

$("btnPinHigh").addEventListener("click", async () => {
  try {
    const r = await rpc("gpio.set", { pin: state.selectedPin, value: 1 });
    $("inspReadout").textContent = `IO${r.pin} 已输出 HIGH (1)`;
    await refreshGpioSnapshot();
  } catch (err) {
    $("inspReadout").textContent = `错误：${err.message}`;
  }
});

$("btnPinLow").addEventListener("click", async () => {
  try {
    const r = await rpc("gpio.set", { pin: state.selectedPin, value: 0 });
    $("inspReadout").textContent = `IO${r.pin} 已输出 LOW (0)`;
    await refreshGpioSnapshot();
  } catch (err) {
    $("inspReadout").textContent = `错误：${err.message}`;
  }
});

$("btnPinReadDigital").addEventListener("click", async () => {
  try {
    const r = await rpc("gpio.read", { pin: state.selectedPin, mode: "digital" });
    $("inspReadout").textContent = `IO${r.pin} 数字电平 = ${r.value} (${r.value ? "HIGH" : "LOW"})`;
  } catch (err) {
    $("inspReadout").textContent = `错误：${err.message}`;
  }
});

$("btnPinReadAdc").addEventListener("click", async () => {
  try {
    const r = await rpc("gpio.read", { pin: state.selectedPin, mode: "adc" });
    $("inspReadout").textContent = `IO${r.pin} ADC1 读数 = ${r.raw} / 4095  (${r.mv} mV ≈ ${(r.mv / 1000).toFixed(3)} V)`;
  } catch (err) {
    $("inspReadout").textContent = `错误：${err.message}`;
  }
});

$("btnPinReadTouch").addEventListener("click", async () => {
  try {
    const r = await rpc("gpio.read", { pin: state.selectedPin, mode: "touch" });
    $("inspReadout").textContent = `IO${r.pin} 电容触摸值 = ${r.raw}（手指触碰时数值会明显下降）`;
  } catch (err) {
    $("inspReadout").textContent = `错误：${err.message}`;
  }
});

$("btnSavePinNote").addEventListener("click", async () => {
  try {
    const { notes } = await apiPost("/api/pin-notes", {
      pin: state.selectedPin,
      device: $("noteDevice").value,
      bus: $("noteBus").value,
      note: $("noteRemark").value,
    });
    state.pinNotes = notes;
    renderBoardPins();
    showBanner(`已保存 IO${state.selectedPin} 插口标注`, "ok");
  } catch (err) {
    showBanner(err.message, "err");
  }
});

$("btnDeletePinNote").addEventListener("click", async () => {
  try {
    const { notes } = await apiPost("/api/pin-notes", { pin: state.selectedPin, delete: true });
    state.pinNotes = notes;
    renderBoardPins();
    renderInspector();
    showBanner(`已清除 IO${state.selectedPin} 标注`, "info");
  } catch (err) {
    showBanner(err.message, "err");
  }
});

/* Wi-Fi Events */
$("btnWifiStatus").addEventListener("click", async () => {
  try {
    await refreshWifiStatus();
    showBanner("Wi-Fi 状态已更新", "ok");
  } catch (err) {
    showBanner(err.message, "err");
  }
});

$("btnWifiScan").addEventListener("click", async () => {
  const btn = $("btnWifiScan");
  btn.disabled = true;
  btn.textContent = "扫描中...";
  try {
    const res = await rpc("wifi.scan");
    const nets = res.networks || [];
    const tbody = $("wifiListBody");
    if (!nets.length) {
      tbody.innerHTML = `<tr><td colspan="4" class="muted center">未扫描到 2.4GHz 热点</td></tr>`;
    } else {
      tbody.innerHTML = nets
        .map((n) => {
          const pct = rssiToPercent(n.rssi);
          return `<tr class="clickable" data-ssid="${escapeHtml(n.ssid)}">
            <td class="mono">${escapeHtml(n.ssid)}</td>
            <td class="mono">CH ${n.channel}</td>
            <td><span class="tag tag-muted">${escapeHtml(n.auth)}</span></td>
            <td><span class="rssi-bar"><span class="rssi-meter"><span class="rssi-fill" style="width:${pct}%"></span></span>${n.rssi} dBm</span></td>
          </tr>`;
        })
        .join("");
      tbody.querySelectorAll("tr.clickable").forEach((tr) => {
        tr.addEventListener("click", () => {
          if (tr.dataset.ssid !== "<Hidden>") {
            $("wifiSsid").value = tr.dataset.ssid;
            $("wifiPass").focus();
          }
        });
      });
    }
    showBanner(`Wi-Fi 扫描完成：发现 ${nets.length} 个 2.4GHz 热点`, "ok");
  } catch (err) {
    showBanner(`Wi-Fi 扫描失败：${err.message}`, "err");
  } finally {
    btn.disabled = false;
    btn.textContent = "扫描周边 Wi-Fi";
  }
});

$("btnWifiConnect").addEventListener("click", async () => {
  const ssid = $("wifiSsid").value.trim();
  const password = $("wifiPass").value;
  if (!ssid) {
    showBanner("请输入或选择要连接的 Wi-Fi 名称", "err");
    return;
  }
  const btn = $("btnWifiConnect");
  btn.disabled = true;
  btn.textContent = "连接中...";
  try {
    const remember = $("wifiRemember").checked;
    const ws = await rpc("wifi.connect", { ssid, password, timeout_s: 14, remember });
    renderWifiStatus(ws);
    showBanner(
      `Wi-Fi 已连接：${ws.sta.ssid} (${ws.sta.ip})${remember ? "，已写入板载 Flash（重启自动回连）" : ""}`,
      "ok"
    );
  } catch (err) {
    showBanner(`Wi-Fi 连接失败：${err.message}`, "err");
  } finally {
    btn.disabled = false;
    btn.textContent = "连接 Wi-Fi";
  }
});

$("btnWifiDisconnect").addEventListener("click", async () => {
  try {
    const ws = await rpc("wifi.disconnect");
    renderWifiStatus(ws);
    showBanner("已断开当前 Wi-Fi", "info");
  } catch (err) {
    showBanner(err.message, "err");
  }
});

$("btnWifiAutoToggle").addEventListener("click", async () => {
  try {
    const cur = !!(state.wifiStatus && state.wifiStatus.saved && state.wifiStatus.saved.auto_connect);
    const ws = await rpc("wifi.autoconnect", { auto_connect: !cur });
    renderWifiStatus(ws);
    showBanner(`开机自动连接 Wi-Fi 已${!cur ? "开启" : "关闭"}`, "ok");
  } catch (err) {
    showBanner(err.message, "err");
  }
});

$("btnWifiForget").addEventListener("click", async () => {
  try {
    const ws = await rpc("wifi.autoconnect", { forget: true });
    renderWifiStatus(ws);
    showBanner("已从板载 Flash 清除保存的 Wi-Fi 凭证", "info");
  } catch (err) {
    showBanner(err.message, "err");
  }
});

$("btnWifiApToggle").addEventListener("click", async () => {
  try {
    const nextEnable = !(state.wifiStatus && state.wifiStatus.ap && state.wifiStatus.ap.active);
    const ws = await rpc("wifi.ap", { enable: nextEnable, ssid: "ESP32-Workbench", password: "" });
    renderWifiStatus(ws);
    showBanner(nextEnable ? `板载 AP 热点已开启：${ws.ap.ssid} (${ws.ap.ip})` : "板载 AP 热点已关闭", "ok");
  } catch (err) {
    showBanner(err.message, "err");
  }
});

/* BLE Events */
$("btnBleToggle").addEventListener("click", async () => {
  const btn = $("btnBleToggle");
  btn.disabled = true;
  try {
    const bs = await rpc("ble.toggle", { active: !state.bleActive });
    renderBleStatus(bs);
    if (bs.wifi_paused) {
      await refreshWifiStatus();
      showBanner(`BLE 射频已开启 (${bs.mac})；已自动暂停 Wi-Fi 释放内存`, "info");
    } else {
      showBanner(bs.active ? `BLE 射频已开启 (${bs.mac})` : "BLE 射频已关闭", "ok");
    }
  } catch (err) {
    showBanner(`BLE 切换失败：${err.message}`, "err");
  } finally {
    btn.disabled = false;
  }
});

$("btnBleScan").addEventListener("click", async () => {
  const btn = $("btnBleScan");
  btn.disabled = true;
  btn.textContent = "扫描 2.2s...";
  try {
    const res = await rpc("ble.scan", { duration_ms: 2200 });
    renderBleStatus({ active: !!res.active, mac: res.mac });
    const devs = res.devices || [];
    const tbody = $("bleListBody");
    if (!devs.length) {
      tbody.innerHTML = `<tr><td colspan="3" class="muted center">附近未发现可广播的 BLE 设备</td></tr>`;
    } else {
      tbody.innerHTML = devs
        .map((d) => {
          const pct = rssiToPercent(d.rssi);
          return `<tr>
            <td>${escapeHtml(d.name || "<未命名广播设备>")}</td>
            <td class="mono">${escapeHtml(d.mac)}</td>
            <td><span class="rssi-bar"><span class="rssi-meter"><span class="rssi-fill" style="width:${pct}%"></span></span>${d.rssi} dBm</span></td>
          </tr>`;
        })
        .join("");
    }
    if (res.wifi_resuming) {
      showBanner(`BLE 扫描完成：发现 ${devs.length} 个设备（正在自动恢复 Wi-Fi）`, "ok");
      setTimeout(() => refreshWifiStatus().catch(() => {}), 2600);
    } else {
      showBanner(`BLE 扫描完成：发现 ${devs.length} 个周边蓝牙设备`, "ok");
    }
  } catch (err) {
    showBanner(`BLE 扫描失败：${err.message}`, "err");
  } finally {
    btn.disabled = false;
    btn.textContent = "扫描周边 BLE";
  }
});

/* Console Events */
$("rawSendForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const input = $("rawCmdInput");
  const text = input.value;
  if (!text) return;
  try {
    await apiPost("/api/serial/raw", { text, newline: true });
    input.value = "";
  } catch (err) {
    showBanner(err.message, "err");
  }
});

$("btnSendPing").addEventListener("click", async () => {
  try {
    const res = await rpc("ping");
    showBanner(`Ping 成功：${JSON.stringify(res)}`, "ok");
  } catch (err) {
    showBanner(err.message, "err");
  }
});

$("btnTermReset").addEventListener("click", async () => {
  try {
    await apiPost("/api/serial/reset");
    showBanner("已发送硬件复位脉冲", "info");
  } catch (err) {
    showBanner(err.message, "err");
  }
});

$("btnClearLogs").addEventListener("click", async () => {
  await apiPost("/api/logs/clear");
  $("terminalOut").innerHTML = "";
});

/* ==================== Bootstrap ==================== */
async function init() {
  initRingPreviewSvg();
  requestAnimationFrame(animateRingPreview);
  renderBoardPins();
  renderInspector();
  await loadPinNotes();
  try {
    const { status, auto_sync } = await apiGet("/api/status");
    applyConnectionStatus(status, auto_sync);
    await scanPorts(true);
    if (status.connected && status.adapter_mode === "espwb") {
      await loadAllBoardData();
    }
  } catch (_) {}
  await pollAiStatus();
  tickClocks();
  setInterval(tickClocks, 1000);
  setInterval(pollAiStatus, 1000);
  setInterval(pollLogs, 900);
}

init();
