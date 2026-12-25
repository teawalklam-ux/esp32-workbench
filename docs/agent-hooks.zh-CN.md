# 接入 AI Agent Hooks

[English](./agent-hooks.md) | **简体中文**

`hooks/report_event.py` 是 Fail-Open 转发脚本。它从标准输入读取一个 JSON 对象，向本地守护进程提交一段短摘要，向标准输出打印一行中性 JSON，并且始终以退出码 0 结束。守护进程没开时，这个 Hook 不会挡住 Agent。

| 事实 | 出处 |
| --- | --- |
| 默认地址 | `http://127.0.0.1:8765/api/ai/event` |
| 覆盖方式 | 环境变量 `ESP32_AI_ENDPOINT` |
| 脚本内部的 HTTP 超时 | `0.35` 秒 |
| 带 `--allow-decision` 时的标准输出 | `{"decision":"allow"}` |
| 其他情况的标准输出 | `{}` |
| 脚本注释点名的 Agent | `antigravity`、`codex`、`cursor` |

下面 JSON 里的 `"timeout": 5` 是原示例里交给 Hook 运行器的超时，不是脚本自己的 HTTP 超时。

本仓库没有写各个宿主软件的 Hook 配置文件路径。把命令贴进你的 Agent 已经在用的 Hook 配置即可。

## 最小示例

`PreInvocation` 对应 `running`。`Stop` 会按载荷变成 `completed`、`error` 或 `idle`。对照见下方事件表。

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

## Antigravity 完整示例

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

## Codex 与 Cursor

JSON 结构相同。把 `--agent antigravity` 换成 `--agent codex` 或 `--agent cursor`。

`data/ai_config.json` 默认启用 Antigravity、Codex 和 Cursor。Grok Bot（`--agent grok`，颜色 `#ff7300`）写在配置里，默认关闭，需要在网页控制台打开。

在 Windows 上，如果某个工具没有发出 Hook，守护进程还会以只读方式读取 `%LOCALAPPDATA%\Microsoft\Windows\Notifications\wpndatabase.db`（`wpn_enabled` 默认为 true）。

## 守护进程如何使用这些事件

`host/agent_monitor.py` 按下面的规则映射事件名。工具名匹配不区分大小写，按子串判断。

| 事件 | 灯环状态 |
| --- | --- |
| `PermissionRequest` | `needs_action` |
| `PreToolUse`、`BeforeShellExecution`、`BeforeMCPExecution` | 工具名包含 `ask_question`、`request_user_input` 或 `askuserquestion` 时为 `needs_action`，否则为 `running` |
| `PreInvocation`、`PostInvocation`、`PostToolUse`、`UserPromptSubmit`、`PreModelRequest`、`PostModelRequest`、`BeforeSubmitPrompt`、`AfterShellExecution`、`AfterMCPExecution`、`AfterAgentResponse` | `running` |
| `Stop` | 载荷带 error、`status` 为 `error`，或 `termination_reason` 为 `ERROR`、`MAX_INVOCATIONS`、`MAX_FORCED_INVOCATIONS`、`MAX_TOKEN_BUDGET_EXCEEDED` 时为 `error`。`status` 为 `aborted` 或 `termination_reason` 为 `USER_CANCELED` 时为 `idle`。其余为 `completed`。 |
| `Interrupt`、`SessionEnd` | `idle` |
| `PostToolUseFailure` | 错误文本包含 `fatal` 或 `abort` 时为 `error`，否则为 `running` |

其他事件名会被忽略。脚本仍然以退出码 0 结束。
