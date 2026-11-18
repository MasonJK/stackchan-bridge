# Architecture

```mermaid
flowchart TD
    A[ChatGPT Web browser tab] --> B[Chrome extension UI state observer]
    C[Codex desktop events - future] --> D[Codex adapter - future]
    E[Claude Code hooks - future] --> F[Claude adapter - future]
    B --> G[FastAPI local event broker]
    D --> G
    F --> G
    H[Explicit target selector] --> G
    G --> I[Conversation filter + state manager]
    I --> J[WebSocket fanout]
    J --> K[2D robot simulator]
    J -. Future .-> L[K151 robot adapter via authenticated connection]
```

## Why not connect by ChatGPT ID alone?

The public URL identifies a conversation, but does not grant access to its live typing/reasoning/rendering events. Therefore **identification** and **event observation** are separate: a selected target must have a working event-producing adapter.

## State semantics

- `IDLE`: default/disconnected posture; not a claim about model activity.
- `THINKING`: a prompt was submitted or the assistant is busy, but streaming output has not yet been observed.
- `RESPONDING`: visible answer output or a compatible source event suggests a response is being emitted.
- `WAITING_USER`: the last observed activity ended, and the user can respond.
- `ERROR`: an adapter detected an error.

The prototype does **not** read internal model reasoning. Chrome UI signal timing is approximate. For example, a visible Stop button is an indicator of generation, not proof of a particular inference stage.

## State machine and arbitration

Exactly one `(provider, conversation_id)` is selected. Events for any other pair are rejected. Sources may implement their own event-to-state mapping and confidence levels in later versions. A watchdog for stale sessions, active-tab priority, and adapter timestamps should be added before production deployment.

## Output abstraction

A simulator receives WebSocket snapshots. Future physical adapter maps states to deterministic, bounded K151 expressions and 2-DOF pan/tilt gestures. High-level states should not contain servo angles; the hardware adapter owns movement limits and safety.

## Security boundary

The current API is **loopback-only, unauthenticated**. It must never be exposed directly on a public network. Authenticated Wi-Fi connectivity, per-device pairing, request signing/rate limits, and deliberate permissions are future work. Identifiers are *not* bearer tokens.
