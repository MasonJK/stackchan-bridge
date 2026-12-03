# Requirements — Stack-chan Bridge v0.1

## Product concept

A user explicitly connects one supported AI conversation to a robot. The robot expresses the **interaction state** of that conversation without needing to read private message content.

## Primary user story

> I select a ChatGPT/Codex/Claude conversation and observe a Stack-chan-like avatar reflect generation, readiness for my input, and idle activity for that *specific* conversation.

## v0.1 acceptance criteria

1. One active target is identified by `(provider, conversation_id)`. A new observation starts at `IDLE` until its first event.
2. Events for other target IDs or providers are ignored.
3. The preview has distinct expressions and gestures for `IDLE`, `THINKING`, and `WAITING_USER`.
4. The API and WebSocket work without an external account, LLM key, or K151 hardware.
5. A Chrome extension may send **heuristic** ChatGPT Web activity labels; detection uses browser UI structure without reading message text, cookies, or authentication tokens.
6. Tests verify target and browser-document isolation, the idle fallback, and event validation.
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
