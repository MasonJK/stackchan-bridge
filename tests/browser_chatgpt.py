"""Exercise the unpacked extension and simulator in Chrome for Testing."""
import json
import socket
import subprocess
import sys
from pathlib import Path
from shutil import copytree
from time import monotonic, sleep
from urllib.request import urlopen

import pytest
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = "http://127.0.0.1:8765"
LEGACY_FIXTURE = """
<!doctype html>
<main>
  <div id="messages">
    <div data-message-author-role="assistant" data-message-id="first">
      <div class="markdown"><p>Earlier synthetic answer</p></div>
    </div>
  </div>
  <form data-chatgpt-composer>
    <textarea id="prompt-textarea"></textarea>
    <button id="fixture-action" data-testid="send-button">Send</button>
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
      <div data-message-author-role="assistant" data-message-id="answer-${messages.childElementCount}">
        <div class="markdown"><p>Synthetic response, never sent to the bridge</p></div>
      </div>
    `);
  };
  document.querySelector('#finish').onclick = () => setBusy(false);
</script>
"""

CURRENT_FIXTURE = """
<!doctype html>
<main>
  <div id="messages">
    <div data-turn-key="first">
      <div data-markdown-text-style="assistant-message"><p>Earlier synthetic answer</p></div>
    </div>
  </div>
  <form data-chatgpt-composer>
    <div data-composer-markdown contenteditable="true" role="textbox"></div>
    <button id="fixture-action" type="button" class="size-token-button-composer"
            data-composer-voice-start="true" aria-label="음성 대화 시작">Voice</button>
  </form>
  <button id="show-answer">Show fixture answer</button>
  <button id="finish">Finish fixture generation</button>
</main>
<aside data-app-shell-focus-area="right-panel">
  <form data-chatgpt-composer><button aria-label="Stop">Stop side chat</button></form>
  <div data-markdown-text-style="assistant-message"><p>Synthetic side chat</p></div>
</aside>
<script>
  const form = document.querySelector('form');
  const prompt = form.querySelector('[data-composer-markdown]');
  const control = form.querySelector('button');
  const messages = document.querySelector('#messages');
  let busy = false;

  function updateControl() {
    if (busy) {
      control.type = 'button';
      control.removeAttribute('data-composer-voice-start');
      control.setAttribute('aria-label', '멈추기');
      control.innerHTML = '<svg class="icon-primary-action" viewBox="0 0 20 20" width="18"><path d="M4.5 5.75C4.5 5.05964 5.05964 4.5 5.75 4.5H14.25V15.5H4.5Z"/></svg>';
    } else {
      const draft = Boolean(prompt.textContent);
      control.type = draft ? 'submit' : 'button';
      control.toggleAttribute('data-composer-voice-start', !draft);
      control.setAttribute('aria-label', draft ? '전송' : '음성 대화 시작');
      control.textContent = draft ? 'Send' : 'Voice';
    }
  }

  prompt.addEventListener('input', updateControl);
  form.addEventListener('submit', event => {
    event.preventDefault();
    busy = true;
    updateControl();
  });
  document.querySelector('#show-answer').onclick = () => {
    messages.insertAdjacentHTML('beforeend', `
      <div data-turn-key="answer-${messages.childElementCount}">
        <div data-markdown-text-style="assistant-message"><p>Synthetic response</p></div>
      </div>
    `);
  };
  document.querySelector('#finish').onclick = () => {
    busy = false;
    updateControl();
  };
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


def test_popup_recovers_from_an_older_extension_worker(bridge_server, tmp_path):
    extension = tmp_path / "extension"
    copytree(ROOT / "extension", extension)
    worker_path = extension / "worker.js"
    new_worker = worker_path.read_bytes()
    worker_path.write_text("""
      chrome.runtime.onMessage.addListener((message, sender, respond) => {
        respond(message.type === 'status'
          ? {target: null, state: 'IDLE'}
          : {error: 'Unknown message'});
      });
    """, encoding="utf-8")

    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            tmp_path / "chrome", channel="chromium", headless=True, args=[
                f"--disable-extensions-except={extension}", f"--load-extension={extension}",
            ],
        )
        try:
            worker = next(iter(context.service_workers), None) or context.wait_for_event(
                "serviceworker", timeout=10000,
            )
            extension_id = worker.url.split("/")[2]
            popup_url = f"chrome-extension://{extension_id}/popup.html"
            popup = context.new_page()
            popup.goto(popup_url)
            expect(popup.locator("#worker-update")).to_be_visible()
            popup.locator("#diagnosis-start").click()
            expect(popup.locator("#diagnosis-status")).to_contain_text("확장 새로고침 후")

            worker_path.write_bytes(new_worker)
            with context.expect_page() as opened:
                popup.locator("#manage-extensions").click()
            manager = opened.value
            manager.wait_for_url("chrome://extensions/")
            developer_mode = manager.locator("#devMode")
            expect(developer_mode).to_be_visible()
            if developer_mode.get_attribute("aria-pressed") != "true":
                developer_mode.click()
            card = manager.locator(f'extensions-item[id="{extension_id}"]')
            with context.expect_event("serviceworker", timeout=12000):
                card.locator("#dev-reload-button").click()

            reopened = context.new_page()
            reopened.goto(popup_url)
            assert reopened.evaluate(
                "() => chrome.runtime.sendMessage({type:'diagnostics-capability'})"
            ) == {"ok": True}
            expect(reopened.locator("#status")).to_contain_text("선택된 채팅 없음")
            expect(reopened.locator("#worker-update")).to_be_hidden()
        finally:
            context.close()


@pytest.mark.parametrize("chat_page", [
    pytest.param(LEGACY_FIXTURE, id="legacy"),
    pytest.param(CURRENT_FIXTURE, id="current"),
])
def test_selected_chat_drives_the_simulator(bridge_server, tmp_path, chat_page):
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
                content_type="text/html", body=chat_page,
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

            simulator.locator("#url").fill(selected.url)
            simulator.locator("#select").click()
            expect(simulator.locator("#notice")).to_contain_text("채팅을 선택했어")
            expect(state).to_have_text("WAITING_USER")

            selected.locator("#fixture-action").click()
            for chat in (other, duplicate):
                chat.locator("textarea, [data-composer-markdown]").fill("Synthetic prompt in an unselected tab")
                chat.locator("#fixture-action").click()
                chat.locator("#show-answer").click()
            expect(state).to_have_text("WAITING_USER")

            selected.locator("textarea, [data-composer-markdown]").fill("Synthetic prompt in the selected tab")
            selected.locator("#fixture-action").click()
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

            if chat_page == CURRENT_FIXTURE:
                tab_id = worker.evaluate("async () => (await chrome.storage.session.get('binding')).binding.tabId")
                popup = context.new_page()
                popup.goto(f"chrome-extension://{extension_id}/popup.html")
                refused = popup.evaluate("""async () => {
                  const tab = await chrome.tabs.getCurrent();
                  return chrome.runtime.sendMessage({type: 'diagnosis-start', tabId: tab.id});
                }""")
                assert "error" in refused
                popup.evaluate("""tabId => {
                  chrome.tabs.query = async () => [{id: tabId}];
                  navigator.clipboard.writeText = () => new Promise(() => {});
                }""", tab_id)
                popup.locator("#diagnosis-report").click()
                expect(popup.locator("#diagnosis-status")).to_contain_text("먼저 진단 시작")
                popup.locator("#diagnosis-start").click()
                expect(popup.locator("#diagnosis-status")).to_contain_text("2분 동안 기록")

                # The live ChatGPT renderer mounts its answer root before it has text.
                selected.locator("#messages").evaluate("""messages => {
                  messages.insertAdjacentHTML('beforeend',
                    '<div data-assistant-markdown-root="private-fixture-value"><p id="streaming-fixture"> </p></div>');
                }""")
                selected.locator("#fixture-action").click()
                expect(state).to_have_text("THINKING")
                selected.locator("#messages").evaluate("""messages => {
                  messages.insertAdjacentHTML('beforeend',
                    '<section data-conversation-role="assistant"><p id="unrecognized-fixture"> </p></section>');
                  messages.querySelector('#unrecognized-fixture').firstChild.appendData('Unrecognized synthetic answer');
                }""")
                expect(state).to_have_text("THINKING")
                selected.locator("#streaming-fixture").evaluate(
                    "node => node.firstChild.appendData('Synthetic streamed text')"
                )
                expect(state).to_have_text("RESPONDING", timeout=2000)
                expect(robot).to_have_attribute("data-expression", "speaking")
                selected.locator("#finish").click()
                expect(state).to_have_text("WAITING_USER")

                popup.locator("#diagnosis-report").click()
                report_field = popup.locator("#diagnosis-result")
                expect(report_field).to_be_visible()
                report_text = report_field.input_value()
                report = json.loads(report_text)
                assert report_field.evaluate("field => field.selectionEnd - field.selectionStart") == len(report_text)
                with popup.expect_download() as saved:
                    popup.locator("#diagnosis-download").click()
                assert saved.value.suggested_filename == "stackchan-diagnostics.json"
                assert saved.value.path().read_text(encoding="utf-8") == report_text
                assert report["bridge_state"] == "WAITING_USER"
                assert report["deliveries"]["RESPONDING"]["accepted"] >= 1
                assert [phase["state"] for phase in report["phases"] if phase["busy"]][-1] == "RESPONDING"
                assert any("data-assistant-markdown-root" in path
                           for path, _ in report["mutations"]["characterData"])
                assert any("data-conversation-role=assistant" in path
                           for path, _ in report["mutations"]["characterData"])
                for private in (selected.url, "fixture-selected", "private-fixture-value",
                                "Synthetic streamed text", "Unrecognized synthetic answer"):
                    assert private not in report_text

                # The signed-in app shell can use a scoped search unit with no Markdown marker.
                popup.locator("#diagnosis-start").click()
                expect(popup.locator("#diagnosis-status")).to_contain_text("2분 동안 기록")
                selected.locator("#fixture-action").click()
                expect(state).to_have_text("THINKING")
                selected.evaluate("""async () => {
                  document.body.insertAdjacentHTML('beforeend', `
                    <div data-app-shell-focus-area="right-panel">
                      <div data-app-action-timeline-scroll role="region">
                        <div data-chatgpt-conversation-selection-target="fixture-selected">
                          <div data-turn-key="active-user-turn">
                            <div data-content-search-unit-key="fallback-turn-eight:user">Synthetic prompt</div>
                            <div data-content-search-unit-key="fallback-turn-eight:assistant">
                              <h4 data-conversation-role="assistant">ChatGPT said</h4>
                              <div role="status">Synthetic progress indicator</div>
                              <div><p id="app-shell-reply"> </p></div>
                            </div>
                          </div>
                        </div>
                        <div data-chatgpt-conversation-selection-target="fictional-unselected">
                          <div data-chatgpt-search-unit-key="different:assistant"><p>Other conversation</p></div>
                        </div>
                        <div data-chatgpt-conversation-selection-target="fixture-selected" data-rail-chat-transcript>
                          <div data-content-search-unit-key="side:assistant"><p>Side conversation</p></div>
                        </div>
                      </div>
                      <div data-app-action-timeline-scroll role="presentation">
                        <div data-chatgpt-conversation-selection-target="fixture-selected">
                          <div data-content-search-unit-key="duplicate:assistant"><p>Duplicate transcript</p></div>
                        </div>
                      </div>
                    </div>
                  `);
                  // Give the extension's mutation debounce time to classify the blank reply.
                  await new Promise(resolve => setTimeout(resolve, 250));
                }""")
                expect(state).to_have_text("THINKING")
                selected.locator("#app-shell-reply").evaluate(
                    "node => node.firstChild.appendData('Synthetic app-shell reply')"
                )
                expect(state).to_have_text("RESPONDING", timeout=2000)
                selected.locator("#finish").click()
                expect(state).to_have_text("WAITING_USER")
                popup.locator("#diagnosis-report").click()
                expect(report_field).to_be_visible()
                report_text = report_field.input_value()
                report = json.loads(report_text)
                assert any("data-content-search-unit-key" in path
                           for path, _ in report["mutations"]["characterData"])
                assert "fictional-unselected" not in report_text

                selected.evaluate("""() => {
                  const other = document.createElement('p');
                  other.id = 'other-diagnosis-target';
                  other.setAttribute('data-chatgpt-conversation-selection-target', 'fixture-other-id');
                  other.textContent = 'Other conversation test text';
                  document.body.append(other);

                  const host = document.createElement('section');
                  host.setAttribute('data-app-shell-focus-area', 'right-panel');
                  host.setAttribute('data-reply-surface', 'private-fixture-attribute-value');
                  document.body.append(host);
                  const reply = host.attachShadow({mode: 'open'});
                  reply.innerHTML = '<p id="fixture-picked-answer">Private fixture reply text</p>';
                }""")
                popup.evaluate("""() => {
                  window.close = () => { document.body.dataset.pickerClosed = 'true'; };
                }""")
                popup.locator("#diagnosis-pick-answer").click()
                expect(popup.locator("body")).to_have_attribute("data-picker-closed", "true")
                selected.locator("#other-diagnosis-target").click()
                selected.locator("#fixture-picked-answer").click()
                popup.locator("#diagnosis-report").click()
                expect(report_field).to_be_visible()
                picked_text = report_field.input_value()
                picked = json.loads(picked_text)["picked_answer"]
                assert picked["status"] == "captured"
                assert picked["kind"] == "element"
                assert not picked["in_observed_scope"]
                assert not picked["known_answer_marker"]
                assert any(node["tag"] == "shadow-root" for node in picked["hierarchy"])
                assert any("data-reply-surface" in node.get("attributes", []) for node in picked["hierarchy"])
                for private in ("fixture-other-id", "fixture-picked-answer",
                                "private-fixture-attribute-value", "Private fixture reply text"):
                    assert private not in picked_text
                expect(state).to_have_text("WAITING_USER")

                selected.evaluate("""() => {
                  const frame = document.createElement('iframe');
                  frame.id = 'fixture-reply-frame';
                  frame.srcdoc = '<p>Synthetic embedded reply</p>';
                  document.body.append(frame);
                }""")
                popup.locator("#diagnosis-pick-answer").click()
                selected.bring_to_front()
                selected.frame_locator("#fixture-reply-frame").locator("p").click()
                popup.locator("#diagnosis-report").click()
                expect(report_field).to_be_visible()
                frame_report = json.loads(report_field.input_value())["picked_answer"]
                assert frame_report["kind"] == "iframe"
                assert frame_report["hierarchy"][0]["tag"] == "iframe"

            # A reply first observed after Stop is gone provides no live output signal.
            selected.locator("#fixture-action").click()
            expect(state).to_have_text("THINKING")
            start = len(requests)
            selected.evaluate("""() => {
              document.querySelector('#finish').click();
              document.querySelector('#show-answer').click();
            }""")
            expect(state).to_have_text("WAITING_USER")
            assert "RESPONDING" not in [event["state"] for event in requests[start:]]

            # A rendering attribute on existing history is insufficient to start a reply.
            selected.locator("#fixture-action").click()
            expect(state).to_have_text("THINKING")
            start = len(requests)
            selected.locator("#messages > div").last.locator(".markdown, [data-markdown-text-style]").evaluate(
                "node => node.setAttribute('data-markdown-animated', '')"
            )
            selected.locator("#finish").click()
            expect(state).to_have_text("WAITING_USER")
            assert "RESPONDING" not in [event["state"] for event in requests[start:]]

            selected.locator("main form").evaluate("form => { form.hidden = true; }")
            expect(state).to_have_text("UNKNOWN")
            selected.locator("main form").evaluate("form => { form.hidden = false; }")
            expect(state).to_have_text("WAITING_USER")
            selected.evaluate("history.pushState({}, '', '/c/fixture-moved')")
            selected.locator("#fixture-action").click()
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
