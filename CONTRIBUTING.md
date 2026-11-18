# Development conventions

This project is managed in GitHub, even though the server runs locally on a PC.

1. Create a GitHub issue per feature or bug. Include expected behavior and a reproducible test.
2. Create a dedicated branch, for example `feat/chatgpt-web-adapter` or `fix/state-transition`.
3. Keep changes small; include tests and update relevant docs.
4. Open a pull request against `main`; wait for CI to pass before merging.
5. Never commit private chat messages, cookies, auth tokens, `.env` files, or local logs.
6. Changes to external app adapters must document which official interfaces or UI heuristics they rely on; do not describe unsupported desktop behavior as tested.
7. Changes to physical robot behavior must document K151 safety limits and offer an immediate stop/idle behavior.

Suggested first issues are listed in [`docs/roadmap.md`](docs/roadmap.md).
