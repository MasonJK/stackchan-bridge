"""Persona check panel and the in-tab summary for turns outside the 16-turn window."""

from playwright.sync_api import expect

from v2.memory import summarize_older, windowed_turn
from v2.tests.browser_character import open_simulator, page, v2_server


def test_browser_summary_matches_the_server_reducer(page):
    open_simulator(page)
    history = []
    for number in range(1, 21):
        history.append({"role": "user", "content": f"긴 문장 {number} " + ("가" * 90)})
        history.append({"role": "assistant", "content": f"들음 {number}"})
    actual = page.evaluate("""async ({history}) => {
      const mod = await import('/assets/conversation.js?v=2.4-c.1');
      return {
        tight: mod.summarizeOlder(history, 80),
        turn: mod.windowedTurn(history, '지금 질문'),
      };
    }""", {"history": history})
    assert actual["tight"] == summarize_older(history, 80)
    messages, summary = windowed_turn(history, "지금 질문")
    assert actual["turn"]["messages"] == messages
    assert actual["turn"]["summary"] == summary


def test_long_conversation_sends_a_summary_and_keeps_it_out_of_storage(page):
    open_simulator(page)
    page.locator("#tts").uncheck()
    seen = []

    def capture(route):
        seen.append(route.request.post_data_json)
        route.continue_()

    page.route("**/api/reply", capture)
    for number in range(1, 19):
        page.locator("#input").fill(f"오늘 책상 이야기 {number}")
        page.locator("#send").click()
        expect(page.locator(".message.assistant")).to_have_count(number, timeout=10000)
    assert "summary" not in seen[16]
    body = seen[17]
    assert body["messages"][-1]["content"] == "오늘 책상 이야기 18"
    assert len(body["messages"]) == 33
    assert "오늘 책상 이야기 1" in body["summary"]
    assert all(message["content"] != "오늘 책상 이야기 1" for message in body["messages"])
    stored = page.evaluate("""() => JSON.stringify(localStorage) + JSON.stringify(sessionStorage)""")
    assert "책상 이야기" not in stored
    page.locator("#clear").click()
    expect(page.locator(".message")).to_have_count(0)
    page.locator("#input").fill("지금 기억나?")
    page.locator("#send").click()
    expect(page.locator(".message.assistant")).to_have_count(1, timeout=10000)
    assert "summary" not in seen[-1]
    assert "책상 이야기" not in seen[-1]["messages"][-1]["content"]


def test_persona_panel_shows_the_mock_report_without_storing_it(page):
    open_simulator(page)
    page.locator("#persona-check > summary").click()
    page.locator("#persona-run").click()
    status = page.locator("#persona-status")
    expect(status).to_contain_text("통과 9 / 9", timeout=20000)
    expect(page.locator(".persona-result li")).to_have_count(9)
    expect(page.locator(".persona-result li.fail")).to_have_count(0)
    expect(page.locator(".persona-reply").first).not_to_be_empty()
    stored = page.evaluate("""() => JSON.stringify(localStorage) + JSON.stringify(sessionStorage)""")
    assert "페르소나" not in stored
    assert "너는 누구야" not in stored
