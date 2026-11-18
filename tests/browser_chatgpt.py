"""Exercise the unpacked extension and simulator in Chrome for Testing."""
import json
import socket
import subprocess
import sys
from pathlib import Path
from time import monotonic, sleep
from urllib.request import urlopen

import pytest
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = "http://127.0.0.1:8765"
FIXTURE = """
<!doctype html>
<main>
  <div id="messages">
    <div data-message-author-role="assistant" data-message-id="first">
      <div class="markdown"><p>Earlier synthetic answer</p></div>
    </div>
  </div>
  <form data-chatgpt-composer>
    <textarea id="prompt-textarea"></textarea>
    <button data-testid="send-button">Send</button>
  </form>
  <button id="show-answer">Show fixture answer</button>
  <button id="finish">Finish fixture generation</button>
</main>
<script>
  const form = document.querySelector('form');
  const prompt = document.querySelector('#prompt-textarea');
  const control = form.querySelector('button');
  const messages = document.querySelector('#messages');
  function setBusy(busy) {
    control.type = busy ? 'button' : 'submit';
    control.dataset.testid = busy ? 'stop-button' : 'send-button';
    control.textContent = busy ? 'Stop generating' : 'Send';
  }
  form.addEventListener('submit', event => {
    event.preventDefault();
    if (prompt.value) setBusy(true);
  });
  document.querySelector('#show-answer').onclick = () => {
    messages.insertAdjacentHTML('beforeend', `
      <div data-message-author-role="assistant" data-message-id="second">
        <div class="markdown"><p>Synthetic response, never sent to the bridge</p></div>
      </div>
    `);
  };
  document.querySelector('#finish').onclick = () => setBusy(false);
</script>
"""


@pytest.fixture
def bridge_server():
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", 8765)) == 0:
            pytest.fail("Stop the existing server on port 8765 before running this test")
    with subprocess.Popen([sys.executable, "-m", "stackchan_bridge"], cwd=ROOT) as server:
        try:
            for _ in range(60):
                assert server.poll() is None, "Bridge exited during startup"
                try:
                    with urlopen(f"{BRIDGE}/api/health", timeout=0.25) as response:
                        if response.status == 200:
                            break
                except OSError:
                    sleep(0.1)
            else:
                pytest.fail("Local bridge did not start")
            yield
        finally:
            server.terminate()
            server.wait(timeout=10)


def select_from_toolbar(browser, chat, extension_id):
    chat.bring_to_front()
    tabs = browser.send("Target.getTargets", {
        "filter": [{"type": "tab"}, {"exclude": True}],
    })["targetInfos"]
    target_id = next(
        tab["targetId"] for tab in tabs if tab["url"] == chat.url and tab["embedderData"]["tabActive"]
    )
    browser.send("Extensions.triggerAction", {"id": extension_id, "targetId": target_id})

    popup_url = f"chrome-extension://{extension_id}/popup.html"
    deadline = monotonic() + 5
    while monotonic() < deadline:
        popup = next(
            (target for target in browser.send("Target.getTargets")["targetInfos"]
             if target["url"] == popup_url),
            None,
        )
        if popup:
            break
        sleep(0.05)
    else:
        pytest.fail("Chrome did not open the extension toolbar popup")

    # Chrome toolbar popups are not exposed as normal Playwright pages.
    session = browser.send("Target.attachToTarget", {
        "targetId": popup["targetId"], "flatten": False,
    })["sessionId"]
    browser.send("Target.sendMessageToTarget", {
        "sessionId": session,
        "message": json.dumps({
            "id": 1,
            "method": "Runtime.evaluate",
            "params": {
                "expression": """(async () => {
                  if (document.readyState === 'loading') {
                    await new Promise(resolve => document.addEventListener('DOMContentLoaded', resolve));
                  }
                  const button = document.getElementById('connect');
                  if (button.disabled) {
                    await new Promise(resolve => {
                      const observer = new MutationObserver(() => {
                        if (!button.disabled) {
                          observer.disconnect();
                          resolve();
                        }
                      });
                      observer.observe(button, {attributes: true, attributeFilter: ['disabled']});
                    });
                  }
                  button.click();
                })()""",
                "userGesture": True,
                "awaitPromise": True,
            },
        }),
    })


def test_selected_chat_drives_the_simulator(bridge_server, tmp_path):
    extension = ROOT / "extension"
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            tmp_path / "chrome",
            channel="chromium",
            headless=True,
            args=[
                f"--disable-extensions-except={extension}",
                f"--load-extension={extension}",
                "--enable-unsafe-extension-debugging",
            ],
        )
        try:
            worker = next(iter(context.service_workers), None) or context.wait_for_event(
                "serviceworker", timeout=10000,
            )
            extension_id = worker.url.split("/")[2]
            browser = context.browser.new_browser_cdp_session()
            requests = []

            def record_activity(request):
                if request.url == f"{BRIDGE}/api/events" and request.method == "POST":
                    requests.append(request.post_data_json)

            context.on("request", record_activity)
            context.route("https://chatgpt.com/**", lambda route: route.fulfill(
                content_type="text/html", body=FIXTURE,
            ))

            simulator = context.new_page()
            simulator.goto(BRIDGE)
            state = simulator.locator("#state")
            robot = simulator.locator("#robot")
            expect(state).to_have_text("IDLE")
            simulator.locator("#testState").select_option("RESPONDING")
            simulator.locator("#send").click()
            expect(robot).to_have_attribute("data-expression", "speaking")

            selected = context.new_page()
            selected.goto("https://chatgpt.com/c/fixture-selected")
            other = context.new_page()
            other.goto("https://chatgpt.com/c/fixture-other")
            duplicate = context.new_page()
            duplicate.goto(selected.url)
            select_from_toolbar(browser, selected, extension_id)
            expect(state).to_have_text("WAITING_USER")
            expect(simulator.locator("#target")).to_contain_text("fixture-selected")
            expect(simulator.locator("#send")).to_be_disabled()

            selected.get_by_test_id("send-button").click()  # Empty submission leaves the composer ready.
            for chat in (other, duplicate):
                chat.locator("#prompt-textarea").fill("Synthetic prompt in an unselected tab")
                chat.get_by_test_id("send-button").click()
                chat.locator("#show-answer").click()
            expect(state).to_have_text("WAITING_USER")

            selected.locator("#prompt-textarea").fill("Synthetic prompt in the selected tab")
            selected.get_by_test_id("send-button").click()
            expect(state).to_have_text("THINKING")
            expect(robot).to_have_attribute("data-expression", "thoughtful")
            simulator.wait_for_function(r"""() => {
              const angles = document.querySelector('.head').style.transform.matchAll(/rotate[XY]\(([-.\d]+)deg\)/g);
              return Array.from(angles).filter(([, angle]) => Math.abs(Number(angle)) > 0.5).length === 2;
            }""")

            selected.locator("#show-answer").click()
            expect(state).to_have_text("RESPONDING")
            expect(robot).to_have_attribute("data-expression", "speaking")
            selected.locator("#finish").click()
            expect(state).to_have_text("WAITING_USER")
            expect(robot).to_have_attribute("data-expression", "attentive")

            selected.locator("form").evaluate("form => { form.hidden = true; }")
            expect(state).to_have_text("UNKNOWN")
            selected.locator("form").evaluate("form => { form.hidden = false; }")
            expect(state).to_have_text("WAITING_USER")
            selected.evaluate("history.pushState({}, '', '/c/fixture-moved')")
            selected.get_by_test_id("send-button").click()
            expect(state).to_have_text("UNKNOWN")
            expect(simulator.locator("#target")).to_contain_text("fixture-selected")

            assert {"WAITING_USER", "THINKING", "RESPONDING", "UNKNOWN"} <= {
                event["state"] for event in requests
            }
            assert all(event["conversation_id"] == "fixture-selected" for event in requests)
            assert all(set(event) == {
                "provider", "conversation_id", "state", "observation_id",
            } for event in requests)
            simulator.locator("#disconnect").click()
            expect(state).to_have_text("IDLE")
        finally:
            context.close()
