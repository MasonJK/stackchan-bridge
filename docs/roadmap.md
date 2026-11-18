# GitHub development roadmap

Create one GitHub issue per milestone. Use branches and pull requests to keep development history reviewable.

## Milestone 0 — local chat activity prototype ✅

- [x] FastAPI event API + strict single-conversation selection
- [x] WebSocket updates and manual simulator
- [x] Experimental ChatGPT Web Chrome extension
- [x] Initial automated tests and CI workflow
- [ ] Validate browser extension against your own ChatGPT tab on Windows

## Milestone 1 — Desktop source adapters

- [ ] Determine and verify documented Codex Desktop lifecycle hook events supported by installed version
- [ ] Codex event adapter and state transitions; test real Desktop conversation
- [ ] Determine capabilities and limitations of Claude Desktop **Code** versus **Chat**
- [ ] Claude Code hook adapter and state transitions; test real Desktop conversation
- [ ] Graceful `UNKNOWN`/fallback when the source cannot expose response-start events

## Milestone 2 — Robot adapter

- [ ] Verify official M5Stack K151 firmware, compatible MOD Gallery, and supported connection path
- [ ] Implement robot output contract: set_expression, bounded pan/tilt motion, stop
- [ ] Pairing/authentication before any networked control
- [ ] Reproduce simulator states on physical Stack-chan
- [ ] Record hardware safety limits and perform low-speed tests

## Milestone 3 — extensibility

- [ ] Persistent target list and explicit session-to-device mappings
- [ ] Multiple chats with explicit priority/foreground logic
- [ ] Calibrated gesture library and idle behavior variation
- [ ] Reliable message delivery, reconnect behavior, watchdog, telemetry

## Definition of done for v0.1

A single user-selected ChatGPT **web** conversation triggers meaningful, distinct preview states. Other chats do not affect it. No private chat content leaves the browser extension.
