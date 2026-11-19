# Stack-chan Bridge

Stack-chan Bridge turns activity from one selected ChatGPT Web conversation into robot expressions and head motion in a local browser simulator. The prototype runs on Windows 11 with Python and Chrome. It needs no LLM API key or physical robot.

## Run on Windows 11

Requires Python 3.10+ and a current version of Chrome. From the project directory in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m stackchan_bridge
```

Open [the simulator](http://127.0.0.1:8765). Use the manual state controls to preview behavior without a conversation.

## Connect a ChatGPT Web conversation

1. With the server running, open `chrome://extensions`, enable **Developer mode**, and use **Load unpacked** to load this project's `extension/` directory.
2. Open or create a regular ChatGPT Web conversation at `https://chatgpt.com/c/...`. The conversation must already have this URL when you connect it.
3. In that tab, open the **Stack-chan Bridge** extension and click **이 채팅 연결**. Keep the conversation tab open and the simulator visible in another window.
4. Send a benign test message. The simulator shows `THINKING` as long as the main composer has a recognized Stop control, including while text appears. It shows `WAITING_USER` when the composer is ready for the next message.
5. Send a message in a second conversation without connecting it. The simulator should keep showing activity for the first conversation. Switch the target by connecting from the second tab, or use **연결 해제** to return to `IDLE`.

Pasting a URL into the simulator selects the identifier. The simulator shows `IDLE` until an event source sends an update. To start the Chrome detector, use the extension popup in that conversation's tab. Pasting the same URL again preserves an active observation.

After updating the project, restart the bridge and reload the Stack-chan extension on `chrome://extensions`. Refresh the simulator and ChatGPT tabs, then connect the conversation again. When the popup detects an older background worker, it shows a button to open the extension list. The server terminal shows `POST /api/events` when the extension is sending activity updates.

### Current limitations

- Activity is inferred from the visible composer controls in regular `/c/...` text chats. The simulator shows `IDLE` when the relevant controls are unavailable. Very fast turns may finish between checks.
- Reloading the selected tab, leaving its conversation, or restarting the bridge requires reconnecting through the popup. Closing, suspending, or heavily throttling the tab can leave the last state visible until the heartbeat times out, normally within 26 seconds.
- The simulator visualizes pan and tilt. Physical K151 control, Codex Desktop, Claude Desktop, and ChatGPT Desktop have no active adapters in this milestone. See [desktop integration research](docs/desktop-integrations.md).

## Run the tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

The optional browser test uses Chrome for Testing and a synthetic page with ChatGPT-like controls. Stop any running bridge first so the test can start its own server on port 8765.

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev,browser]"
.\.venv\Scripts\python.exe -m playwright install --no-shell chromium
.\.venv\Scripts\python.exe -m pytest -q tests/browser_chatgpt.py
```

## Local API

| Endpoint | Purpose |
| --- | --- |
| `GET /api/health` | Process health and hardware connection status |
| `GET /api/state` | Current target, state, update time, and robot command |
| `POST /api/target` | Select a `provider` and `conversation_id`, with an optional `observation_id` |
| `DELETE /api/target` | Clear the selection and return to `IDLE` |
| `POST /api/events` | Submit a target and `state`, with its `observation_id` when bound |
| `POST /api/demo` | Preview a `state` in demo mode |
| `WS /ws/state` | Latest state and robot command, streamed to clients |

The API recognizes `chatgpt_web`, `codex`, `claude_code`, and `demo`. Only ChatGPT Web and manual demo mode have event sources today. See the [architecture](docs/architecture.md) and [requirements](docs/requirements.md) for the event contract.

The bridge publishes `IDLE`, `THINKING`, and `WAITING_USER`. For older clients, incoming `RESPONDING` maps to `THINKING`, and incoming `UNKNOWN` or `ERROR` maps to `IDLE`.

The extension sends the provider, conversation ID, observation ID, and state to the loopback bridge. It inspects structural browser UI signals without reading message text, cookies, or authentication tokens. The API is unauthenticated and binds to `127.0.0.1`. Keep it on loopback and avoid port forwarding or a public proxy.

For development, use a GitHub issue, a feature branch, and a pull request. See the [contribution guide](CONTRIBUTING.md) and [roadmap](docs/roadmap.md).
