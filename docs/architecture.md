# Architecture

```mermaid
flowchart LR
    A[Selected ChatGPT Web document] --> B[Chrome adapter]
    C[Future desktop connectors] -.-> D[FastAPI bridge]
    B --> D
    D --> E[Target filter and activity state]
    E --> F[Robot command]
    F --> G[Local WebSocket]
    G --> H[Browser simulator]
    G -.-> I[Future Stack-chan K151 adapter]
```

## Conversation connector

A conversation key is a provider and a conversation ID. The Chrome popup gets explicit access to one tab through Chrome's `activeTab` permission. The adapter binds the selection to the main document of that tab and creates a UUID for that observation. Reloading or navigating away ends the observation. Another tab, including a duplicate of the selected conversation, needs its own explicit selection.

The ChatGPT adapter watches the main composer's submit, voice-start, and Stop controls. It recognizes assistant Markdown wrappers and the signed-in app shell's assistant search units. When the page identifies a transcript's conversation, the adapter checks it against the selected ID. It ignores side transcripts, hidden copies, and progress labels. Rendered text bounds and local element identity distinguish newly visible output from history. The adapter reacts to text-node changes without reading their contents. It sends no page URLs, titles, cookies, or tokens. A copied ID selects a target but does not start an observation.

## Agent Bridge Server

The bridge checks both parts of the conversation key. When a source selects a target with an `observation_id`, matching events must include that ID. Reselecting the same conversation issues a different ID, so late events from the previous selection are ignored. This UUID correlates events and is not an authentication credential. Local API producers that omit it can still publish events to their own unbound selections.

| State | Meaning |
| --- | --- |
| `IDLE` | Selection cleared or source explicitly reports idle |
| `THINKING` | A recognized busy control is visible and new answer markup has not been observed |
| `RESPONDING` | A new assistant reply has rendered visible text while the Stop control is present |
| `WAITING_USER` | A recognized ready control and composer are visible after the busy control disappears, or on initial observation |
| `UNKNOWN` | Awaiting observations, unsupported UI, selected document left, or stale activity |
| `ERROR` | An adapter explicitly reports an error |

Events are normalized by the connector. State labels do not describe internal reasoning. The extension ends `RESPONDING` when the Stop control disappears. It sends changes and a heartbeat every five seconds. When an observation is silent for 25 seconds, the server moves it to `UNKNOWN` on the next watchdog check. A fresh event from the same observation can recover after temporary throttling. WebSockets deliver a snapshot on connect and updated snapshots as state changes. Slow clients receive the latest snapshot.

## Robot controller

The server maps each state to an `expression` and a head gesture. The `motion` object contains `pan_degrees`, `tilt_degrees`, `move_ms`, and `repeat_ms`. The angles are gesture amplitudes. A zero repeat interval plays the gesture once. A zero movement duration holds center. The browser adapter consumes the command through `apply(command)` and interpolates both axes while updating the expression. Reduced-motion preferences suppress the gesture.

The same command can drive a future hardware adapter, which will own angle calibration, motor limits, and stopping. The supplied launcher binds to loopback. The server rejects nonlocal Host headers and WebSockets from unrelated browser origins. Local clients can still control it without authentication.
