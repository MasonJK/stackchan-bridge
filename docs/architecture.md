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

The ChatGPT adapter watches the main composer's submit, voice-start, and Stop controls. It ignores side panels and hidden controls. Its activity payload contains the provider, conversation ID, observation ID, and state. To start observing a selected conversation, connect it from its Chrome tab.

## Agent Bridge Server

The bridge checks both parts of the conversation key. When a source selects a target with an `observation_id`, matching events must include that ID. Reselecting the same conversation issues a different ID, so late events from the previous selection are ignored. This UUID correlates events and is not an authentication credential. Local API producers that omit it can still publish events to their own unbound selections.

| State | Meaning |
| --- | --- |
| `IDLE` | Selection cleared, awaiting observation, controls unavailable, document left, or observation stale |
| `THINKING` | A recognized Stop control is visible, including while a reply appears |
| `WAITING_USER` | A recognized ready control and composer are visible after the busy control disappears, or on initial observation |

`THINKING` reflects the visible generation control. The extension sends changes and a heartbeat every five seconds. When an observation is silent for 25 seconds, the server moves it to `IDLE` on the next watchdog check. A fresh event from the same observation can recover after temporary throttling. WebSockets deliver a snapshot on connect and updated snapshots as state changes. Slow clients receive the latest snapshot.

## Robot controller

The server maps each state to an `expression` and a head gesture. The `motion` object contains `pan_degrees`, `tilt_degrees`, `move_ms`, and `repeat_ms`. The angles are gesture amplitudes. A zero repeat interval plays the gesture once. A zero movement duration holds center. The browser adapter consumes the command through `apply(command)` and interpolates both axes while updating the expression. Reduced-motion preferences suppress the gesture.

The same command can drive a future hardware adapter, which will own angle calibration, motor limits, and stopping. The supplied launcher binds to loopback. The server rejects nonlocal Host headers and WebSockets from unrelated browser origins. Local clients can still control it without authentication.

## V2.4-A emotion and head motion

The standalone V2 character runs on port 8766. The manual playground calls `BehaviorRenderer.setEmotion({emotion: 'joy', intensity: 0.8, durationMs: 3000})`. The names are `neutral`, `joy`, `curiosity`, `surprise`, `concern`, and `calm`. A finite intensity is clamped to 0–1. The duration holds the reached expression for that many milliseconds after the transition. Omit it for the emotion's default hold, or pass `null` to keep the emotion until the next update. Call `setEmotion({emotion: 'neutral'})` or pass intensity 0 to ease back to the default pose. Conversation and camera activity leave the emotion timeline running.

- `EmotionController` interpolates the current mix of emotions with configurable transition and release times. A new update starts from the visible mix, including during decay.
- `ExpressionRenderer` morphs the existing SVG eyes, brows, and mouth and schedules brief blinks. The CSS speaking animation uses a mouth shape sized by the current emotion. The listening and thinking poses still apply.
- `MotionController` interpolates gaze between camera samples, adds a weighted posture and one-shot gesture, and blends in speaking nods. It clamps the resulting simulator pose to ±30° yaw and ±19° pitch before writing to the 3D head joint. New gestures decay the preceding gesture's offset from its current pose. The base stays fixed.

A future emotion producer can call the same renderer method. The simulator angle limits describe its visual pose. A physical adapter will need its own calibration and motor limits.
