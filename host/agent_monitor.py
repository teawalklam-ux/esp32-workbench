import ctypes
import json
import os
import re
import sqlite3
import threading
import time
from ctypes import wintypes
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


PRIORITY = {
    "idle": 0,
    "running": 1,
    "completed": 2,
    "needs_action": 3,
    "error": 4,
}

STATE_LABELS = {
    "idle": "空闲待机",
    "running": "正在进行任务",
    "completed": "任务已完成待查看",
    "needs_action": "待授权 / 待回答问题",
    "error": "报错 / 异常中断",
}

DEFAULT_AI_CONFIG: Dict[str, Any] = {
    "enabled": True,
    "rotate_ms": 3500,
    "double_blink_interval_ms": 3600,
    "heartbeat_timeout_ms": 12000,
    "running_stale_sec": 1200,
    "focus_dwell_sec": 0.9,
    "wpn_enabled": True,
    "agents": {
        "antigravity": {
            "label": "Antigravity",
            "enabled": True,
            "color": [20, 125, 255],
            "hex": "#147dff",
            "processes": ["antigravity.exe"],
        },
        "codex": {
            "label": "Codex",
            "enabled": True,
            "color": [168, 42, 255],
            "hex": "#a82aff",
            "processes": ["codex.exe"],
        },
        "cursor": {
            "label": "Cursor",
            "enabled": True,
            "color": [255, 195, 0],
            "hex": "#ffc300",
            "processes": ["cursor.exe"],
        },
        "grok": {
            "label": "Grok Bot",
            "enabled": False,
            "color": [255, 115, 0],
            "hex": "#ff7300",
            "processes": ["grok bot.exe"],
        },
    },
}

TERMINAL_PROCESSES = {
    "windowsterminal.exe",
    "pwsh.exe",
    "powershell.exe",
    "cmd.exe",
    "conhost.exe",
    "wezterm-gui.exe",
    "alacritty.exe",
}

# Win32 lightweight ctypes bindings (64-bit safe signatures)
_IS_WIN = os.name == "nt"
if _IS_WIN:
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

    class _LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetForegroundWindow.argtypes = []
    _user32.GetWindowTextLengthW.restype = ctypes.c_int
    _user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _user32.GetWindowTextW.restype = ctypes.c_int
    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetLastInputInfo.restype = wintypes.BOOL
    _user32.GetLastInputInfo.argtypes = [ctypes.POINTER(_LASTINPUTINFO)]

    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    _kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    _kernel32.CloseHandle.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]


def get_foreground_window_info() -> Tuple[str, str]:
    """Return (process_basename_lower, window_title) of the active foreground window."""
    if not _IS_WIN:
        return ("", "")
    try:
        hwnd = _user32.GetForegroundWindow()
        if not hwnd:
            return ("", "")

        # Window title
        length = _user32.GetWindowTextLengthW(hwnd)
        title = ""
        if length > 0:
            buf = ctypes.create_unicode_buffer(length + 1)
            _user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value

        # Process image basename
        pid = wintypes.DWORD(0)
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        proc_name = ""
        if pid.value:
            handle = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
            if handle:
                try:
                    size = wintypes.DWORD(520)
                    path_buf = ctypes.create_unicode_buffer(520)
                    if _kernel32.QueryFullProcessImageNameW(handle, 0, path_buf, ctypes.byref(size)):
                        proc_name = os.path.basename(path_buf.value).lower()
                finally:
                    _kernel32.CloseHandle(handle)
        return (proc_name, title)
    except Exception:
        return ("", "")


def get_last_input_tick() -> int:
    """Return Win32 tick count of last mouse/keyboard input (ms)."""
    if not _IS_WIN:
        return 0
    try:
        lii = _LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(_LASTINPUTINFO)
        if _user32.GetLastInputInfo(ctypes.byref(lii)):
            return int(lii.dwTime)
    except Exception:
        pass
    return 0


def _strip_xml_tags(xml_text: str) -> str:
    txt = re.sub(r"<[^>]+>", " ", xml_text or "")
    return re.sub(r"\s+", " ", txt).strip()


def _rgb_to_hex(rgb: List[int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(
        max(0, min(255, int(rgb[0]))),
        max(0, min(255, int(rgb[1]))),
        max(0, min(255, int(rgb[2]))),
    )


class AgentMonitor:
    """Aggregates real-time states across Antigravity, Codex, Cursor (and optional Grok Bot)."""

    def __init__(self, config_path: Path) -> None:
        self._config_path = config_path
        self._lock = threading.RLock()
        self._stop_evt = threading.Event()
        self._version = 1
        self._config = self._load_config()

        # sessions[agent][session_id] = {state, updated_at, input_tick, reason, source, surface}
        self._sessions: Dict[str, Dict[str, Dict[str, Any]]] = {
            k: {} for k in self._config["agents"]
        }
        self._recent_events: List[Dict[str, Any]] = []

        # Foreground tracking
        self._fg_proc = ""
        self._fg_title = ""
        self._fg_matched_agent: Optional[str] = None
        self._fg_since = time.time()

        # Windows Toast DB watermark
        self._wpn_path = Path(
            os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Windows\Notifications\wpndatabase.db")
        )
        self._wpn_last_id = self._init_wpn_watermark()
        self._wpn_status = "ready" if self._wpn_last_id >= 0 else "unavailable"

        # Background monitor thread
        self._thread = threading.Thread(target=self._watch_loop, name="AgentMonitor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_evt.set()
        if self._thread.is_alive():
            self._thread.join(timeout=1.5)

    def _load_config(self) -> Dict[str, Any]:
        cfg = json.loads(json.dumps(DEFAULT_AI_CONFIG))
        if self._config_path.exists():
            try:
                saved = json.loads(self._config_path.read_text(encoding="utf-8"))
                if isinstance(saved, dict):
                    for k in ("enabled", "rotate_ms", "double_blink_interval_ms", "heartbeat_timeout_ms", "running_stale_sec", "focus_dwell_sec", "wpn_enabled"):
                        if k in saved:
                            cfg[k] = saved[k]
                    if isinstance(saved.get("agents"), dict):
                        for ak, av in saved["agents"].items():
                            if ak in cfg["agents"] and isinstance(av, dict):
                                if "enabled" in av:
                                    cfg["agents"][ak]["enabled"] = bool(av["enabled"])
                                if isinstance(av.get("color"), list) and len(av["color"]) == 3:
                                    rgb = [max(0, min(255, int(c))) for c in av["color"]]
                                    cfg["agents"][ak]["color"] = rgb
                                    cfg["agents"][ak]["hex"] = _rgb_to_hex(rgb)
            except Exception:
                pass
        self._save_config(cfg)
        return cfg

    def _save_config(self, cfg: Optional[Dict[str, Any]] = None) -> None:
        target = cfg if cfg is not None else self._config
        self._config_path.parent.mkdir(parents=True, exist_ok=True)
        self._config_path.write_text(json.dumps(target, ensure_ascii=False, indent=2), encoding="utf-8")

    def update_config(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            if "enabled" in patch:
                self._config["enabled"] = bool(patch["enabled"])
            if "rotate_ms" in patch:
                self._config["rotate_ms"] = max(1200, min(15000, int(patch["rotate_ms"])))
            if "double_blink_interval_ms" in patch:
                self._config["double_blink_interval_ms"] = max(1200, min(10000, int(patch["double_blink_interval_ms"])))
            if "heartbeat_timeout_ms" in patch:
                self._config["heartbeat_timeout_ms"] = max(3000, min(60000, int(patch["heartbeat_timeout_ms"])))
            if "wpn_enabled" in patch:
                self._config["wpn_enabled"] = bool(patch["wpn_enabled"])
            if isinstance(patch.get("agents"), dict):
                for ak, av in patch["agents"].items():
                    if ak in self._config["agents"] and isinstance(av, dict):
                        if "enabled" in av:
                            self._config["agents"][ak]["enabled"] = bool(av["enabled"])
                            if not self._config["agents"][ak]["enabled"]:
                                self._sessions[ak].clear()
                        if isinstance(av.get("color"), list) and len(av["color"]) == 3:
                            rgb = [max(0, min(255, int(c))) for c in av["color"]]
                            self._config["agents"][ak]["color"] = rgb
                            self._config["agents"][ak]["hex"] = _rgb_to_hex(rgb)
            self._save_config()
            self._version += 1
            return self.get_snapshot()

    def get_version(self) -> int:
        with self._lock:
            return self._version

    def _record_event(self, agent: str, state: str, source: str, reason: str, session_id: str) -> None:
        self._recent_events.append({
            "ts": datetime.now().strftime("%H:%M:%S"),
            "agent": agent,
            "state": state,
            "source": source,
            "reason": reason,
            "session_id": session_id[:36],
        })
        if len(self._recent_events) > 40:
            self._recent_events = self._recent_events[-40:]

    def _set_session_state(
        self,
        agent: str,
        session_id: str,
        new_state: str,
        source: str,
        reason: str = "",
        surface: str = "desktop",
        only_if_lower: bool = False,
    ) -> None:
        with self._lock:
            if agent not in self._config["agents"]:
                return
            if not self._config["agents"][agent]["enabled"]:
                return
            if new_state not in PRIORITY:
                return

            sess_map = self._sessions.setdefault(agent, {})
            now = time.time()
            cur = sess_map.get(session_id)

            if only_if_lower and cur is not None:
                if PRIORITY.get(cur["state"], 0) >= PRIORITY[new_state]:
                    return

            if new_state == "idle":
                if session_id in sess_map:
                    sess_map.pop(session_id, None)
                    self._record_event(agent, "idle", source, reason or "恢复空闲", session_id)
                    self._version += 1
                return

            # When a real hook resumes running or stops normally, also clear any temporary WPN fallback alerts for this agent
            if source == "hook" and new_state in ("running", "completed", "error"):
                for k in list(sess_map.keys()):
                    if k.startswith("wpn:"):
                        if new_state == "running" or sess_map[k]["state"] in ("needs_action", "completed"):
                            sess_map.pop(k, None)

            sess_map[session_id] = {
                "state": new_state,
                "updated_at": now,
                "input_tick": get_last_input_tick(),
                "reason": reason or STATE_LABELS.get(new_state, new_state),
                "source": source,
                "surface": surface,
            }
            self._record_event(agent, new_state, source, reason or STATE_LABELS[new_state], session_id)
            self._version += 1

    def ingest_hook_event(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        agent = str(payload.get("agent", "")).lower().strip()
        event = str(payload.get("event") or payload.get("hook_tag") or "").strip()
        session_id = str(payload.get("session_id") or f"{agent}:default")
        tool_name = str(payload.get("tool_name") or "").lower()
        term = str(payload.get("termination_reason") or "").upper()
        status = str(payload.get("status") or "").lower()
        err = str(payload.get("error") or "").strip()
        surface = str(payload.get("surface") or "desktop")

        if agent not in self._config["agents"]:
            return self.get_snapshot()

        ev_low = event.lower()

        # 1. Explicit needs_action triggers (permissions / questions)
        if ev_low == "permissionrequest":
            self._set_session_state(
                agent, session_id, "needs_action", "hook",
                reason=f"请求授权{(': ' + tool_name) if tool_name else ''}",
                surface=surface,
            )
            return self.get_snapshot()

        if ev_low in ("pretooluse", "beforeshellexecution", "beforemcpexecution"):
            if any(k in tool_name for k in ("ask_question", "request_user_input", "askuserquestion")):
                self._set_session_state(
                    agent, session_id, "needs_action", "hook",
                    reason="等待回答 AI 提出的问题",
                    surface=surface,
                )
            else:
                self._set_session_state(
                    agent, session_id, "running", "hook",
                    reason=f"执行工具{(': ' + tool_name) if tool_name else ''}",
                    surface=surface,
                )
            return self.get_snapshot()

        # 2. Running triggers (also automatically clears previous needs_action/error once user responds/approves)
        if ev_low in (
            "preinvocation",
            "postinvocation",
            "posttooluse",
            "userpromptsubmit",
            "premodelrequest",
            "postmodelrequest",
            "beforesubmitprompt",
            "aftershellexecution",
            "aftermcpexecution",
            "afteragentresponse",
        ):
            self._set_session_state(
                agent, session_id, "running", "hook",
                reason=f"进行中 ({event})",
                surface=surface,
            )
            return self.get_snapshot()

        # 3. Stop / Completion / Error triggers
        if ev_low == "stop":
            is_error = (
                bool(err)
                or status == "error"
                or term in ("ERROR", "MAX_INVOCATIONS", "MAX_FORCED_INVOCATIONS", "MAX_TOKEN_BUDGET_EXCEEDED")
            )
            is_canceled = (status == "aborted") or (term == "USER_CANCELED")
            if is_error:
                self._set_session_state(
                    agent, session_id, "error", "hook",
                    reason=f"任务异常中断{(': ' + (err or term or status)) if (err or term or status) else ''}",
                    surface=surface,
                )
            elif is_canceled:
                self._set_session_state(
                    agent, session_id, "idle", "hook",
                    reason="用户已取消任务",
                    surface=surface,
                )
            else:
                self._set_session_state(
                    agent, session_id, "completed", "hook",
                    reason="任务已完成，待查看",
                    surface=surface,
                )
            return self.get_snapshot()

        if ev_low in ("interrupt", "sessionend"):
            self._set_session_state(agent, session_id, "idle", "hook", reason=f"会话结束 ({event})", surface=surface)
            return self.get_snapshot()

        if ev_low == "posttoolusefailure":
            # Only escalate to error if fatal; otherwise keep running so agent can self-recover
            if "fatal" in err.lower() or "abort" in err.lower():
                self._set_session_state(agent, session_id, "error", "hook", reason=f"工具失败: {err[:60]}", surface=surface)
            else:
                self._set_session_state(agent, session_id, "running", "hook", reason="工具报错重试中", surface=surface)
            return self.get_snapshot()

        return self.get_snapshot()

    def set_manual_state(self, agent: str, state: str, reason: str = "手动模拟测试") -> Dict[str, Any]:
        if agent == "all" and state == "idle":
            return self.clear_agent("all")
        self._set_session_state(agent, f"manual:{agent}", state, "manual", reason=reason, surface="manual")
        return self.get_snapshot()

    def clear_agent(self, agent: str = "all") -> Dict[str, Any]:
        with self._lock:
            targets = list(self._config["agents"].keys()) if agent == "all" else [agent]
            changed = False
            for ak in targets:
                if ak in self._sessions and self._sessions[ak]:
                    self._sessions[ak].clear()
                    self._record_event(ak, "idle", "manual", "手动清除状态", "all")
                    changed = True
            if changed:
                self._version += 1
            return self.get_snapshot()

    # ---------- Windows Notification DB Watcher (Read-Only) ----------
    def _init_wpn_watermark(self) -> int:
        if not _IS_WIN or not self._wpn_path.exists():
            return -1
        try:
            con = sqlite3.connect(f"file:{self._wpn_path}?mode=ro", uri=True, timeout=0.5)
            try:
                row = con.execute("SELECT COALESCE(MAX(Id), 0) FROM Notification").fetchone()
                return int(row[0]) if row else 0
            finally:
                con.close()
        except Exception:
            return -1

    def _poll_wpn_notifications(self) -> None:
        if not _IS_WIN or not self._config.get("wpn_enabled", True):
            return
        if self._wpn_last_id < 0 or not self._wpn_path.exists():
            return
        try:
            con = sqlite3.connect(f"file:{self._wpn_path}?mode=ro", uri=True, timeout=0.4)
            try:
                rows = con.execute(
                    """
                    SELECT n.Id, h.PrimaryId, CAST(n.Payload AS TEXT)
                    FROM Notification n
                    JOIN NotificationHandler h ON n.HandlerId = h.RecordId
                    WHERE n.Id > ?
                    ORDER BY n.Id ASC
                    LIMIT 30
                    """,
                    (self._wpn_last_id,),
                ).fetchall()
            finally:
                con.close()
        except Exception:
            return

        for nid, primary_id, payload_xml in rows:
            self._wpn_last_id = max(self._wpn_last_id, int(nid))
            pid_low = (primary_id or "").lower()
            text = _strip_xml_tags(payload_xml or "")
            text_low = text.lower()

            agent = None
            if "antigravity" in pid_low or "com.google.gemini" in pid_low:
                agent = "antigravity"
            elif "openai.codex" in pid_low:
                agent = "codex"
            elif "anysphere.cursor" in pid_low or pid_low.endswith(".cursor"):
                agent = "cursor"
            elif "grok bot" in pid_low:
                agent = "grok"

            if not agent:
                continue
            with self._lock:
                if not self._config["agents"].get(agent, {}).get("enabled", False):
                    continue

            # Classify Toast intent
            is_perm = any(
                k in text_low
                for k in (
                    "requesting your permission",
                    "permission",
                    "approval",
                    "approve",
                    "confirm",
                    "question",
                    "请求权限",
                    "等待授权",
                    "需要确认",
                    "待确认",
                )
            )
            is_err = any(k in text_low for k in ("error", "failed", "exception", "报错", "失败", "异常"))

            # Prefer attaching WPN needs_action onto an existing running hook session if one exists
            target_sid = f"wpn:{agent}"
            with self._lock:
                for sid, info in self._sessions.get(agent, {}).items():
                    if not sid.startswith("wpn:") and info.get("state") == "running":
                        target_sid = sid
                        break

            if is_perm:
                self._set_session_state(
                    agent, target_sid, "needs_action", "toast",
                    reason=f"系统通知: {text[:70]}",
                    surface="desktop",
                )
            elif is_err:
                self._set_session_state(
                    agent, target_sid, "error", "toast",
                    reason=f"系统通知错误: {text[:70]}",
                    surface="desktop",
                )
            else:
                # Normal completion toast — never downgrade an active error or needs_action
                self._set_session_state(
                    agent, target_sid, "completed", "toast",
                    reason=f"系统通知完成: {text[:70]}",
                    surface="desktop",
                    only_if_lower=True,
                )

    # ---------- Foreground Window Auto-Clear (Completed ONLY) ----------
    def _match_foreground_agent(self, proc: str, title: str) -> Tuple[Optional[str], bool]:
        """Return (agent_key, is_terminal_window)."""
        if not proc:
            return (None, False)
        for ak, acfg in self._config["agents"].items():
            if not acfg.get("enabled"):
                continue
            if proc in acfg.get("processes", []):
                return (ak, False)
        if proc in TERMINAL_PROCESSES:
            t_low = (title or "").lower()
            if "codex" in t_low:
                return ("codex", True)
            if "cursor" in t_low or "cursor-agent" in t_low:
                return ("cursor", True)
            return ("__terminal__", True)
        return (None, False)

    def _poll_foreground_clear(self) -> None:
        proc, title = get_foreground_window_info()
        now = time.time()
        dwell = float(self._config.get("focus_dwell_sec", 0.9))

        with self._lock:
            matched, is_term = self._match_foreground_agent(proc, title)
            if matched != self._fg_matched_agent:
                self._fg_matched_agent = matched
                self._fg_since = now
            self._fg_proc = proc
            self._fg_title = title

            if not matched:
                return

            cur_input_tick = get_last_input_tick()
            stayed_long_enough = (now - self._fg_since) >= dwell

            # Determine which agents' completed sessions can be cleared
            candidates: List[Tuple[str, bool]] = []  # (agent_key, cli_only)
            if matched == "__terminal__":
                # Generic terminal window focused: only clear CLI-originated completed sessions
                candidates = [("codex", True), ("cursor", True)]
            else:
                candidates = [(matched, is_term)]

            cleared_any = False
            for ak, cli_only in candidates:
                sess_map = self._sessions.get(ak)
                if not sess_map:
                    continue
                for sid in list(sess_map.keys()):
                    info = sess_map[sid]
                    # STRICT RULE: Only auto-clear `completed`. NEVER clear `needs_action` or `error` on window focus!
                    if info.get("state") != "completed":
                        continue
                    if info.get("source") == "manual":
                        # Don't accidentally auto-clear a manual workbench test while user is clicking in browser
                        continue
                    if cli_only and info.get("surface") != "cli":
                        continue

                    completed_at = float(info.get("updated_at", 0))
                    # Case 1: User switched INTO this window AFTER task completed (and dwelled >= 0.9s)
                    switched_after = (self._fg_since >= completed_at - 0.2) and stayed_long_enough
                    # Case 2: Window was ALREADY focused when task completed -> clear only once user moves mouse/types
                    already_focused_active = (
                        (self._fg_since < completed_at)
                        and (now - completed_at >= 1.2)
                        and (cur_input_tick != info.get("input_tick", 0))
                    )
                    if switched_after or already_focused_active:
                        sess_map.pop(sid, None)
                        self._record_event(ak, "idle", "window_focus", f"已切回 {self._config['agents'][ak]['label']} 查看，自动清除", sid)
                        cleared_any = True

            if cleared_any:
                self._version += 1

    def _expire_stale_running(self) -> None:
        stale_sec = float(self._config.get("running_stale_sec", 1200))
        if stale_sec <= 0:
            return
        now = time.time()
        with self._lock:
            changed = False
            for ak, sess_map in self._sessions.items():
                for sid in list(sess_map.keys()):
                    info = sess_map[sid]
                    # Safety net ONLY for orphaned `running` (e.g. terminal force-closed); never expire needs_action/error/completed
                    if info.get("state") == "running" and info.get("source") != "manual":
                        if now - float(info.get("updated_at", now)) > stale_sec:
                            sess_map.pop(sid, None)
                            self._record_event(ak, "idle", "stale_guard", "运行超时自动归位空闲", sid)
                            changed = True
            if changed:
                self._version += 1

    def _watch_loop(self) -> None:
        wpn_counter = 0
        stale_counter = 0
        while not self._stop_evt.is_set():
            try:
                self._poll_foreground_clear()
                wpn_counter += 1
                if wpn_counter >= 2:  # ~0.8s
                    wpn_counter = 0
                    self._poll_wpn_notifications()
                stale_counter += 1
                if stale_counter >= 25:  # ~10s
                    stale_counter = 0
                    self._expire_stale_running()
            except Exception:
                pass
            self._stop_evt.wait(0.4)

    # ---------- Aggregation & ESP32 Sync Payload ----------
    def build_esp_sync_payload(self) -> Dict[str, Any]:
        with self._lock:
            if not self._config.get("enabled", True):
                return {
                    "state": "idle",
                    "items": [],
                    "rotate_ms": self._config["rotate_ms"],
                    "double_blink_interval_ms": self._config["double_blink_interval_ms"],
                    "heartbeat_timeout_ms": self._config["heartbeat_timeout_ms"],
                }

            per_agent_top: List[Tuple[int, float, str, str, List[int]]] = []
            for ak, acfg in self._config["agents"].items():
                if not acfg.get("enabled"):
                    continue
                sess_map = self._sessions.get(ak) or {}
                best_prio = 0
                best_state = "idle"
                best_ts = 0.0
                for info in sess_map.values():
                    st = info.get("state", "idle")
                    pr = PRIORITY.get(st, 0)
                    ts = float(info.get("updated_at", 0.0))
                    if pr > best_prio or (pr == best_prio and ts > best_ts):
                        best_prio = pr
                        best_state = st
                        best_ts = ts
                if best_prio > 0:
                    per_agent_top.append((best_prio, best_ts, ak, best_state, list(acfg["color"])))

            if not per_agent_top:
                return {
                    "state": "idle",
                    "items": [],
                    "rotate_ms": self._config["rotate_ms"],
                    "double_blink_interval_ms": self._config["double_blink_interval_ms"],
                    "heartbeat_timeout_ms": self._config["heartbeat_timeout_ms"],
                }

            max_prio = max(x[0] for x in per_agent_top)
            winners = [x for x in per_agent_top if x[0] == max_prio]
            # Sort winners deterministically by agent order so rotation doesn't jump
            order = {"antigravity": 0, "codex": 1, "cursor": 2, "grok": 3}
            winners.sort(key=lambda x: order.get(x[2], 99))

            items = [
                {"agent": ak, "state": st, "color": col}
                for (_, _, ak, st, col) in winners
            ]
            return {
                "state": winners[0][3],
                "items": items,
                "rotate_ms": self._config["rotate_ms"],
                "double_blink_interval_ms": self._config["double_blink_interval_ms"],
            }

    def get_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            sync_payload = self.build_esp_sync_payload()
            agents_out = {}
            for ak, acfg in self._config["agents"].items():
                sess_map = self._sessions.get(ak) or {}
                best_prio = 0
                best_state = "idle"
                best_reason = "空闲"
                best_source = ""
                best_ts = 0.0
                sessions_list = []
                for sid, info in sess_map.items():
                    st = info.get("state", "idle")
                    pr = PRIORITY.get(st, 0)
                    ts = float(info.get("updated_at", 0.0))
                    if pr > best_prio or (pr == best_prio and ts > best_ts):
                        best_prio = pr
                        best_state = st
                        best_reason = info.get("reason", "")
                        best_source = info.get("source", "")
                        best_ts = ts
                    sessions_list.append({
                        "id": sid,
                        "state": st,
                        "state_label": STATE_LABELS.get(st, st),
                        "reason": info.get("reason", ""),
                        "source": info.get("source", ""),
                        "surface": info.get("surface", ""),
                        "updated_at": datetime.fromtimestamp(ts).strftime("%H:%M:%S") if ts else "",
                    })
                agents_out[ak] = {
                    "key": ak,
                    "label": acfg["label"],
                    "enabled": acfg["enabled"],
                    "color": list(acfg["color"]),
                    "hex": acfg["hex"],
                    "state": best_state,
                    "state_label": STATE_LABELS.get(best_state, best_state),
                    "priority": best_prio,
                    "reason": best_reason,
                    "source": best_source,
                    "session_count": len(sessions_list),
                    "sessions": sessions_list,
                }

            return {
                "version": self._version,
                "enabled": self._config["enabled"],
                "wpn_enabled": self._config["wpn_enabled"],
                "wpn_status": self._wpn_status,
                "rotate_ms": self._config["rotate_ms"],
                "double_blink_interval_ms": self._config["double_blink_interval_ms"],
                "heartbeat_timeout_ms": self._config["heartbeat_timeout_ms"],
                "foreground": {
                    "process": self._fg_proc,
                    "matched_agent": self._fg_matched_agent or "",
                },
                "active_sync": sync_payload,
                "agents": agents_out,
                "recent_events": list(reversed(self._recent_events[-20:])),
                "hooks_installed": {
                    "antigravity": Path(os.path.expanduser("~/.gemini/config/hooks.json")).exists(),
                    "codex": Path(os.path.expanduser("~/.codex/hooks.json")).exists(),
                    "cursor": Path(os.path.expanduser("~/.cursor/hooks.json")).exists(),
                },
            }
