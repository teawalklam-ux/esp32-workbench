# Agent hooks

**English** | [简体中文](./agent-hooks.zh-CN.md)

`hooks/report_event.py` is the fail-open relay. It reads a JSON object from stdin, POSTs a short summary to the local daemon, prints a neutral JSON line to stdout, and always exits 0. If the daemon is down, the hook does not block the agent.

| Fact | Source |
| --- | --- |
| Default endpoint | `http://127.0.0.1:8765/api/ai/event` |
| Override | environment variable `ESP32_AI_ENDPOINT` |
| HTTP timeout inside the script | `0.35` seconds |
| Stdout when `--allow-decision` is set | `{"decision":"allow"}` |
| Stdout otherwise | `{}` |
| Agents named by the script | `antigravity`, `codex`, `cursor` |

The `"timeout": 5` field in the JSON below is the hook runner's timeout from the existing example. It is not the script's HTTP timeout.

This repository does not include the host application's hook-file path. Paste the command into the hook configuration that your agent already uses.

## Minimal example

`PreInvocation` maps to `running`. `Stop` maps to `completed`, `error`, or `idle`, depending on the payload. See the event table below.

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

## Full Antigravity example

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

## Codex and Cursor

Use the same JSON. Replace `--agent antigravity` with `--agent codex` or `--agent cursor`.

`data/ai_config.json` enables Antigravity, Codex, and Cursor by default. Grok Bot (`--agent grok`, color `#ff7300`) is present and disabled until you turn it on in the web console.

On Windows, the daemon also reads `%LOCALAPPDATA%\Microsoft\Windows\Notifications\wpndatabase.db` in read-only mode (`wpn_enabled` defaults to true) when a tool does not emit a hook.

## Events the daemon applies

`host/agent_monitor.py` maps the hook event name as follows. Tool-name checks are case-insensitive substrings.

| Event | Ring state |
| --- | --- |
| `PermissionRequest` | `needs_action` |
| `PreToolUse`, `BeforeShellExecution`, `BeforeMCPExecution` | `needs_action` when the tool name contains `ask_question`, `request_user_input`, or `askuserquestion`; otherwise `running` |
| `PreInvocation`, `PostInvocation`, `PostToolUse`, `UserPromptSubmit`, `PreModelRequest`, `PostModelRequest`, `BeforeSubmitPrompt`, `AfterShellExecution`, `AfterMCPExecution`, `AfterAgentResponse` | `running` |
| `Stop` | `error` when the payload has an error, `status` is `error`, or `termination_reason` is `ERROR`, `MAX_INVOCATIONS`, `MAX_FORCED_INVOCATIONS`, or `MAX_TOKEN_BUDGET_EXCEEDED`. `idle` when `status` is `aborted` or `termination_reason` is `USER_CANCELED`. Otherwise `completed`. |
| `Interrupt`, `SessionEnd` | `idle` |
| `PostToolUseFailure` | `error` when the error text contains `fatal` or `abort`; otherwise `running` |

Any other event name is ignored. The script still exits 0.
