# Desktop connector research

## Codex Desktop

Codex documents local lifecycle hooks with a `session_id`, including `UserPromptSubmit`, `Stop`, and `Interrupt`. Verify which events fire for two simultaneous local threads in the installed Windows app before building a connector. A first proof of concept could map prompt submission to `THINKING`, turn completion to `WAITING_USER`, and ambiguous cases to `UNKNOWN`. Hook inputs can include the prompt and last assistant message. Evaluate whether an adapter can discard those fields at the local boundary and avoid opening transcript files. [Codex hooks](https://learn.chatgpt.com/docs/hooks)

Codex App Server exposes streaming turn and item notifications for a client connected to its instance. For a future client that owns the connection, an assistant item notification could supply a response-start signal. The documented ability to resume a stored thread does not establish that a separate instance can passively observe an already-open Desktop thread by ID. [Codex App Server](https://learn.chatgpt.com/docs/app-server)

## Claude Desktop

The **Code** tab runs Claude Code sessions. Claude documents local lifecycle hooks such as `UserPromptSubmit`, `Stop`, and `StopFailure`, with a `session_id` in common input. Verify event behavior in the installed Windows version with two local Code sessions. Hook input can include prompt or assistant text, so evaluate the same metadata-only boundary before implementation. An available completion hook alone leaves response-start timing unknown. [Claude Code on Desktop](https://code.claude.com/docs/en/desktop) · [Claude Code hooks](https://code.claude.com/docs/en/hooks)

The **Chat** tab is a different integration surface. Anthropic documents MCP tool and resource access through Desktop extensions. The reviewed documentation does not establish a passive per-chat activity subscription for that tab. Keep Claude Desktop Chat unsupported until a documented source can provide the required signals. [Claude Desktop MCP documentation](https://support.anthropic.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop)
