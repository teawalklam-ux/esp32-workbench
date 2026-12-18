#!/usr/bin/env python3
"""Ultra-lightweight fail-open lifecycle hook relay for Antigravity, Codex, and Cursor.

Reads JSON event payload from stdin, forwards a compact summary to the local
ESP32 Workbench daemon (127.0.0.1:8765/api/ai/event) with a short timeout,
prints the required neutral JSON response to stdout, and always exits 0.
"""

import argparse
import json
import os
import sys
import urllib.request


ENDPOINT = os.environ.get("ESP32_AI_ENDPOINT", "http://127.0.0.1:8765/api/ai/event")


def read_stdin_json():
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return {}
        raw = sys.stdin.read()
        if not raw or not raw.strip():
            return {}
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def detect_surface(agent: str, payload: dict) -> str:
    if agent == "antigravity":
        return "desktop"
    # Detect whether Codex/Cursor hook fired from an interactive terminal CLI or desktop app/IDE
    if os.environ.get("WT_SESSION") or os.environ.get("TERM_PROGRAM") in ("WindowsTerminal", "mintty", "Alacritty", "WezTerm"):
        return "cli"
    src = str(payload.get("source") or payload.get("originator") or "").lower()
    if "cli" in src:
        return "cli"
    if agent == "cursor" and not os.environ.get("VSCODE_PID") and not os.environ.get("ELECTRON_RUN_AS_NODE"):
        if os.environ.get("PROMPT") or os.environ.get("PSModulePath"):
            # Could still be IDE spawned cmd/pwsh; check CURSOR vars
            if not any(k.startswith("CURSOR_") or k.startswith("VSCODE_") for k in os.environ):
                return "cli"
    return "desktop"


def extract_tool_name(payload: dict) -> str:
    tc = payload.get("toolCall")
    if isinstance(tc, dict) and tc.get("name"):
        return str(tc["name"])
    for key in ("tool_name", "toolName", "tool", "matcher"):
        v = payload.get(key)
        if isinstance(v, str) and v:
            return v
    return ""


def extract_session_id(agent: str, payload: dict) -> str:
    for key in ("conversationId", "conversation_id", "session_id", "sessionId", "thread_id", "generation_id"):
        v = payload.get(key)
        if v:
            return str(v)
    cwd = payload.get("cwd")
    if cwd:
        return f"{agent}:{cwd}"
    return f"{agent}:default"


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--agent", required=True)
    parser.add_argument("--event", required=True)
    parser.add_argument("--allow-decision", action="store_true")
    args, _ = parser.parse_known_args()

    payload = read_stdin_json()
    hook_event = str(payload.get("hookEventName") or payload.get("hook_event_name") or args.event)
    tool_name = extract_tool_name(payload)
    session_id = extract_session_id(args.agent, payload)

    body = {
        "agent": args.agent.lower(),
        "event": hook_event,
        "hook_tag": args.event,
        "session_id": session_id,
        "surface": detect_surface(args.agent.lower(), payload),
        "tool_name": tool_name,
        "termination_reason": str(payload.get("terminationReason") or payload.get("termination_reason") or ""),
        "status": str(payload.get("status") or ""),
        "error": str(payload.get("error") or ""),
        "cwd": str(payload.get("cwd") or ""),
    }

    try:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            ENDPOINT,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=0.35):
            pass
    except Exception:
        # Never block or fail an AI agent if the workbench daemon is offline
        pass

    out_str = '{"decision":"allow"}' if args.allow_decision else "{}"
    sys.stdout.write(out_str + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
