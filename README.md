# Stack-chan Bridge

**Conversation-scoped activity → embodied behavior**, starting with a browser-only prototype for the M5Stack Stack-chan K151.

> Status: **v0.1 prototype**, not a finished K151 integration. The server and web dashboard run on a PC. The experimental Chrome extension detects ChatGPT **web** UI activity heuristically. ChatGPT Desktop, Codex Desktop, Claude Desktop, and the physical K151 are **not yet connected**.

## What works today

- Select a ChatGPT Web conversation by its `/c/<conversation_id>` URL or via the Chrome extension popup.
- Accept `THINKING`, `RESPONDING`, `WAITING_USER`, `IDLE`, `ERROR` events **only for the selected conversation**.
- Preview animated robot behavior in a local 2D dashboard. These are **illustrations, not measured motor trajectories**.
- Stream the selected conversation's state over a local WebSocket.
- Manually test every state without an actual chat or robot.
- Avoid sending chat message contents to the bridge. The extension may inspect DOM text length **locally** to infer streaming, but transmits only the conversation ID and state.

## Quick start — Windows PowerShell

Requires Python 3.10+ and Chrome (for the optional browser extension).

```powershell
cd stackchan-bridge
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
python -m stackchan_bridge
```

Visit **http://127.0.0.1:8765**. The dashboard offers manual state selection and an SVG robot preview.

Run tests in a second PowerShell terminal:

```powershell
.\.venv\Scripts\Activate.ps1
pytest -q
```

## ChatGPT **web** experiment

1. Keep the bridge server running on your PC.
2. Open `chrome://extensions`, enable **Developer mode**, choose **Load unpacked**, and select this project's `extension/` folder.
3. Open the desired conversation at `https://chatgpt.com/c/...` in **Chrome**.
4. Click the **Stack-chan Bridge** extension icon, then **이 채팅 연결**.
5. Open `http://127.0.0.1:8765` in another tab and send a new ChatGPT message. The robot preview may change from THINKING to RESPONDING to WAITING_USER.
6. Switch to another conversation; its events should **not** alter the selected target's state.

**Caveat:** this is a best-effort DOM observer, **not** an official ChatGPT event API. UI updates can break selectors or make the first response token difficult to detect. It does **not** attach to the native ChatGPT Desktop app; copying a Desktop conversation's ID does not grant event access.

A pasted URL in the dashboard **selects a target only**; live ChatGPT Web monitoring still requires selecting that same conversation through the extension popup.

## Project shape

```text
stackchan-bridge/
├── .github/workflows/ci.yml
├── docs/
│   ├── architecture.md
│   ├── requirements.md
│   └── roadmap.md
├── extension/          # experimental Chrome content observer
├── src/stackchan_bridge/
│   ├── app.py           # single-target event broker
│   └── __main__.py      # 127.0.0.1:8765 server
├── tests/
└── web/index.html      # 2D face / head motion demo
```

## API

- `GET /api/health` — bridge health and simulation status.
- `POST /api/target` — `{"provider":"chatgpt_web","conversation_id":"..."}` selects one target.
- `DELETE /api/target` — disconnects the target.
- `POST /api/events` — `{"provider":"chatgpt_web","conversation_id":"...","state":"THINKING"}`.
- `GET /api/state` — current selection and state.
- `WS /ws/state` — pushes state updates to simulator clients.

Supported provider identifiers in the schema: `chatgpt_web`, `codex`, `claude_code`, `demo`. **Only `chatgpt_web` and manual `demo` have working event sources in v0.1.** The others are reserved for future adapters.

## Security and privacy

- The server binds to **127.0.0.1** only. It has **no authentication**. Do not port-forward it or expose it to a LAN/the Internet.
- Never paste API keys or authentication cookies into the extension or project files.
- Chat text is neither transmitted nor persisted; events contain a source, conversation ID, and state only.
- Do not commit `.env`, tokens, personal transcripts, or local logs.
- Future networked K151 support requires authenticated pairing and a hardened transport. A conversation ID is a selector, **not a credential**.

## GitHub development workflow

Create a **private**, **empty** repository named `stackchan-bridge` in your own GitHub account. From the project folder:

```powershell
git init -b main
git add .
git commit -m "Initial Stack-chan conversation bridge prototype"
git remote add origin https://github.com/YOUR_GITHUB_USERNAME/stackchan-bridge.git
git push -u origin main
```

For each feature, use a short branch and pull request, e.g. `feat/codex-desktop-adapter`. The CI workflow runs automated tests on commits and pull requests. Create a GitHub issue for each milestone in [`docs/roadmap.md`](docs/roadmap.md).

## Scope of this first step

The goal is **select one conversation + detect its activity + animate a robot preview**. We deliberately have **not** built an Agent scheduler, LLM orchestration, speech output, K151 firmware, or real servo interface. See the docs for the next milestones and the distinction between a conversation ID and a live event stream.
