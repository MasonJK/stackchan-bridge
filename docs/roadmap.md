# GitHub development roadmap

Track each milestone and reproducible bugs through GitHub Issues. Open feature branches and pull requests for changes.

## Milestone 0 · ChatGPT Web and simulator

- [x] FastAPI broker, single-conversation selection, and local WebSocket
- [x] Chrome extension with a selected-document observer and metadata-only events
- [x] Expressions and animated pan/tilt in the simulator
- [x] Automated API and browser-fixture coverage
- [ ] Run the README scenario in signed-in Chrome on Windows 11, including a second conversation and a duplicate tab

## Milestone 1 · Desktop source adapters

- [x] Review supported Codex and Claude Desktop integration surfaces
- [ ] Validate Codex lifecycle hooks in two local Desktop threads
- [ ] Validate Claude lifecycle hooks in the Desktop Code tab
- [ ] Implement one adapter using lifecycle metadata and explicit fallback for missing phases
- [ ] Confirm any supported activity API for the Claude Desktop Chat tab before adding an adapter

## Milestone 2 · Physical robot adapter

- [ ] Verify K151 firmware and supported control transport
- [ ] Implement the robot command interface with calibrated pan/tilt limits and stop behavior
- [ ] Implement authenticated pairing before exposing networked control
- [ ] Validate expressions and low-speed movements on physical hardware

## Milestone 3 · Extensibility

- [ ] Add explicit session-to-device mappings and a persistent target list
- [ ] Extend gesture variety and evaluate multiple-conversation arbitration

## V2.2 · Webcam perception and gaze

- [x] Opt-in webcam preview and browser-side face detection
- [x] Single-target tracking, temporary loss handling, and smoothed gaze alongside dialogue animations
- [x] Automated camera, gaze, and voice interaction coverage
- [ ] Accept the Windows 11 Chrome scenario with a physical webcam

## V2.3 · Multimodal camera conversation

- [x] Explicit single-frame attachment and opt-in snapshots for each typed or spoken message while the camera is active
- [x] Responses API vision input in the existing text and speech conversation
- [x] Mocked and fixture-based checks for image limits, cancellation, continuity, and concurrent gaze
- [ ] Accept with a real Windows 11 webcam and an OpenAI project that can use the configured vision model

## V2.6 · Spoken turn-taking in the simulator

- [x] Pure turn machine (`idle`, `listening`, `thinking`, `speaking`, `interrupted`, `error`) with barge-in, echo suppression, and a mock voice script
- [x] Offline tests that a barge-in stops playback, drops a stale reply, and does not store audio
- [ ] Accept on Windows 11 Chrome with a real microphone: barge-in, stop versus interrupt, and that speaker audio alone does not start a user turn
- [ ] Read the on-screen stage timings from a real Korean utterance, and confirm a local CUDA device with `nvidia-smi` if GPU recognition is enabled. Accuracy and GPU speed are not measured in this repo.
