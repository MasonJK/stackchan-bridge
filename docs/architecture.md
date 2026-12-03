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

The standalone V2 character runs on port 8766. The manual playground calls `BehaviorRenderer.setEmotion({emotion: 'joy', intensity: 0.8, durationMs: 3000})`. The names are `neutral`, `joy`, `curiosity`, `surprise`, `concern`, and `calm`. A finite intensity is clamped to 0–1. The duration holds the reached expression for that many milliseconds after the transition. Omit it for the emotion's default hold, or pass `null` to keep the emotion until the next update. Call `setEmotion({emotion: 'neutral'})` or pass intensity 0 to ease back to the default pose. Interaction state transitions and camera activity leave the emotion timeline running.

- `EmotionController` interpolates the current mix of emotions with configurable transition and release times. A new update starts from the visible mix, including during decay.
- `ExpressionRenderer` morphs the existing SVG eyes, brows, and mouth and schedules brief blinks. The CSS speaking animation uses a mouth shape sized by the current emotion. The listening and thinking eye poses still apply. Head angles for those states come from the shared motion command.
- `MotionController` asks `frameCommand` for one pose per frame. Gaze, emotion posture, a one-shot gesture, the listening, thinking, and speaking loops, the speaking nod, and idle drift are added in visual degrees and then pass through `clampMotion` once. The simulator profile remains ±30° yaw and ±19° pitch. A second profile, `hardware`, keeps pitch inside the stated 5–85° servo guidance (45° is the midpoint of that window) and keeps yaw inside a conservative ±20° software cap. Both profiles also rate-limit the command. These hardware numbers are software guidance, not measured travel or speed of a physical robot. The 3D head always uses the simulator profile. See [expression and gesture motion](#v2-expression-and-gesture-motion).

The simulator angle limits describe its visual pose. A physical adapter will need its own calibration and motor limits.

## V2.4-B1 reply-driven emotion

OpenAI receives the existing text history and optional per-turn JPEG, with a strict `text.format.json_schema` in the same Responses API request. The schema requires `text`, `emotion`, `intensity`, and `durationMs`. The provider validates the emotional fields independently of the dialogue and limits all automatic holds to 6500 ms, with a 1400 ms limit for surprise. Readable text from a reply with invalid metadata, an incomplete envelope, or a refusal remains usable with a neutral cue. GPT-6 Luna documents support for Structured Outputs on Responses and accepts image inputs. [Model capabilities](https://developers.openai.com/api/docs/models/gpt-6-luna) · [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)

`/api/reply` returns the four fields. The browser stores and sends only the dialogue text in history. The view applies a cue after the current-operation check and before the speech request, and the same path runs with speech disabled. A manual cue can replace the current expression until the next reply updates it. Disabling automatic mode skips future reply cues, and clearing the conversation cancels the active operation and releases the emotion to neutral.

`STACKCHAN_STRUCTURED_REPLIES=0` selects plain OpenAI replies with neutral cues. If the API explicitly rejects the structured format, the provider switches later requests in the same server session to plain replies. The rejected turn leaves its draft available for manual resubmission. This preserves one upstream request per submission and avoids replaying a camera frame in the background.

## V2.4-B2 JEV decisions

GPT-6 Luna still generates the reply and its own emotion cue. With JEV enabled in the browser, a separate loopback endpoint sends one OpenRouter Decisions request to `typesafe/jev-1.14` after the reply arrives. Two Choice questions select emotion and gesture, and two Score questions rate strength on 0–4 rubrics. Server validation converts scores to 0–1. The response keeps raw model predictions, choice confidence and probabilities, and controller-adjusted commands in distinct fields. [OpenRouter Decisions reference](https://openrouter.ai/docs/api/api-reference/alphadecisions/submit-a-decisions-request) · [TypeSafe primitives](https://docs.typesafe.ai/primitives)

- Shadow runs the comparison in the background and leaves the GPT cue in control. Active waits for the decision within a bounded deadline and uses the GPT cue on failure. Changing modes, canceling a turn, or manually applying an emotion cancels pending decisions. The existing renderer blends a single selected gesture with the emotional posture, webcam gaze, and speaking pose before applying its angle limits.
- The bounded decision context carries recent text, the current user and assistant messages, state, previous emotion and behavior, and a face-present boolean. Neither the current GPT cue nor camera images or audio enter the request.
- Optional Shadow events use the same endpoint without dialogue and add a Noul reaction question. The browser gates them on idle state and a cooldown, and the server also enforces an event cooldown. Events produce comparison results only.
- The benchmark supplies the same fixed user and assistant text and history to both models. Its GPT schema constrains the response text to the fixed reply. The UI can replay either cue and compare server-reported model latency with total elapsed time. Its opt-in export stores prediction and execution metadata in the tab and can load fixed-example results for later replay.

## V2.4-C uncertainty suppression

`jev_policy.py` computes Strict for live execution and shares the same functions with the loopback experiment endpoint. That endpoint accepts saved normalized evidence, applies three policies over three scopes, and emits an explicit row for each candidate. The experiment holds the hard-constrained Raw emotion fixed for the gesture ablation and the hard-constrained Raw gesture fixed for the emotion ablation. Live interaction uses Strict. Soft interpolates from zero at its configured low bound to full strength at the high bound before applying common execution constraints.

The replay sampler creates fresh emotion and motion controllers for every clip, centers gaze, and drives the existing renderer from a fixed 20 ms timeline. The same frame clock drives simulated speech movement. Live gaze and synthesized speech resume with normal interaction. Kinematic analysis uses the same sampler without the fixed speech component and measures gestures separately from emotional posture.

Pilot selection takes up to four rows per category by confidence and prior suppression. Reuse the exported evidence and threshold settings for each evaluator. Blind assignments balance the six policy orders in blocks and preserve the realized sequence in each anonymous session. Paired score differences apply only to fully rated trials. The approximate 95% descriptive interval uses the standard error of paired differences for ten or more trials. Repeated scenarios and evaluators may be correlated, so these intervals do not provide significance tests.

The JEV-only benchmark bypasses GPT. Optional fixed-reply GPT comparison records sanitized failure categories and upstream status, with up to three bounded attempts for recoverable failures. Historical `baseline_error` entries without diagnostics remain unclassified. Imported B2 entries may lack score confidence. Explicit historical caps are recoverable where recorded, and the export flags these legacy rows.

## V2 expression and gesture motion

`frameCommand(state, time, cue)` in `v2/web/motion-frame.js` is the per-frame head command. `v2/motion_frame.py` is the same function for offline tests. The cue carries gaze, the current emotion mix, `speaking`, and an activity of `idle`, `listening`, `thinking`, or `speaking`. Emotion cues keep `intensity` and `durationMs`. A finite hold is capped at 6500 ms. `null` remains the manual hold. The same seed produces the same idle and state-loop phase.

Idle drift is a slow breath and a small gaze wander. It is reduced while a one-shot gesture is moving and while the activity is listening or thinking, and it drops further while speaking. Reduced-motion preference removes idle, state loops, one-shot gestures, and the speaking nod. Gaze and the held emotion posture remain. Dialogue-state head motion comes from this command. The CSS `ponder` and `talk-head` animation names still mark generating and speaking for the existing checks, without adding a second unclamped rotation.

`clampMotion` is the only limit. It maps the visual pose into a profile and then rate-limits it against the previous command, which starts at that profile's rest pose.

| Profile | Yaw | Pitch | Software rate cap |
| --- | --- | --- | --- |
| `simulator` | ±30° visual | ±19° visual | 120°/s |
| `hardware` | ±20° visual | 5–85° servo guidance, center 45° | 50°/s |

The hardware window is the stated servo guidance with a software margin. It is not a measured range or speed from a physical Stack-chan. No robot adapter consumes the command yet. The simulator view and the motion-trace preview call this function. The trace is an 8 s timeline from rest, and the on-screen robot keeps using simulator degrees even when the trace shows the hardware profile.

## V2 spoken turn-taking

`v2/turn.py` and `v2/web/turn.js` are the same pure step: `(state, event, time) → (state, effects)`. Phases are `idle`, `listening`, `thinking`, `speaking`, `interrupted`, and `error`. The session in `turn-session.js` applies effects to the existing interaction, conversation, `/api/reply`, and browser speech objects. DOM and audio stay outside the step function.

`INTERRUPTED` uses the listening pose, so a barge-in cuts `speechSynthesis` and the head motion returns through the listening `frameCommand` activity. One reply may be queued or speaking. A second reply for another turn is discarded, and the in-flight request is aborted with the previous operation.

History policy:

- Stop leaves the on-screen assistant text unchanged.
- A barge-in before playback starts, or with no heard boundary, replaces that assistant turn with `(끊김)`.
- A boundary short of the plan keeps the prefix plus `…(끊김)`. The index is the SpeechSynthesis UTF-16 boundary, not a measured audio duration.
- A boundary at the end of the plan keeps the full line unmarked.

The `interrupted` flag never leaves the tab. `Conversation.send` posts only `role` and `content`. `summarize_older` labels an interrupted assistant line `스택찬(끊김)` and leaves other lines unchanged, so the 16-turn window still applies.

Echo handling is not acoustic echo cancellation. While `speaking`, and for 400 ms after a barge-in, recognition is ignored unless the event is an explicit user turn (the mic button or the mock barge control) or its level is at least 0.72. Chrome Web Speech does not report a microphone level, so a live barge-in is push-to-talk. Results after the button is held are tagged as a user turn, and speaker bleed can still be recognized. `no-speech` and `network` retry once. Permission failures and the 45 s listen / 8 s transcribe deadlines do not.

`voice-mock.js` is mounted only when `/api/config` reports `mock`. Its scenario advances on timers. It does not call `getUserMedia`, `MediaRecorder`, or `/api/speech/transcribe`, and it does not write audio to storage. Typed replies still use `speechSynthesis`. Deadline timers inside the session are armed only for mock events, so the existing speech-fixture timeouts stay on the speech module's own clocks.

## OpenAI request limits and diagnostics

The OpenAI provider classifies a 429 using the documented error body. Quota errors and unknown 429s stop immediately. A confirmed rate limit uses a shared request gate, honors a valid Retry-After value and exhausted-dimension reset hints, and otherwise uses bounded exponential backoff with jitter. The gate serializes OpenAI chat and benchmark requests through the cooldown. Disconnects cancel the request task and its sleep. A delay beyond the request budget returns the original diagnostic and retains the cooldown for later calls.

The loopback diagnostic endpoint exposes the active mode, model, key source and whether the key is loaded. Its explicit probe makes at most one short text-only request. Response diagnostics contain validated identifiers, rate-limit fields, and a sanitized summary. The benchmark owns pacing and stops on unresolved OpenAI 429s. Resuming uses the remaining work in the current tab and can request one missing model result without rerunning its counterpart. [OpenAI API errors](https://developers.openai.com/api/docs/guides/error-codes) · [Rate-limit guidance](https://developers.openai.com/api/docs/guides/rate-limits)
