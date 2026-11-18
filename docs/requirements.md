# Requirements — Stack-chan Bridge v0.1

## Product concept

A user explicitly connects one supported AI conversation to a robot. The robot expresses the **interaction state** of that conversation without needing to read private message content.

## Primary user story

> I select a ChatGPT/Codex/Claude conversation and observe a Stack-chan-like avatar thinking, responding, and waiting whenever that *specific* conversation changes activity.

## v0.1 acceptance criteria

1. One active target identified by `(provider, conversation_id)`; selecting or changing a target shows UNKNOWN until the first event.
2. Events for other target IDs or providers are ignored.
3. The preview responds to IDLE / THINKING / RESPONDING / WAITING_USER / UNKNOWN / ERROR with visibly distinct behaviors.
4. The API and WebSocket work without an external account, LLM key, or K151 hardware.
5. A Chrome extension may send **heuristic** ChatGPT Web activity labels; detection uses browser UI structure without reading message text, cookies, or authentication tokens.
6. Tests verify target and browser-document isolation, fallback states, and event validation.
7. Code is version controlled with GitHub CI and reviewable changes.

## Non-goals

- Reading ChatGPT Desktop conversations through IDs alone.
- Official real-time event subscription for consumer ChatGPT chats.
- Tracking Claude Desktop native Chat UI or Codex Desktop natively in v0.1.
- Remote/public hosting of the unauthenticated local bridge.
- Real robot motor control in v0.1.
- User memory, scheduling, tool calling, or autonomous role assignment.

## Future expectations

Codex and Claude Code hooks (where supported) will become separate **source adapters**. A physical K151 will become an **output adapter**. The event broker must stay independent of both.
