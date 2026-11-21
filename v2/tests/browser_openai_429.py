"""Diagnose quota errors without losing a draft, and resume a paused benchmark."""

from playwright.sync_api import expect

from v2.tests.browser_character import open_simulator, page, v2_server
from v2.tests.browser_emotion import open_playground, send_text
from v2.tests.browser_jev import decision
from v2.tests.browser_perception import open_camera_simulator

CONFIG = {"model": "gpt-6-luna", "mode": "openai", "keyLoaded": True, "keySource": ".env", "structuredReplies": True}
QUOTA = {
    "source": "openai", "model": "gpt-6-luna", "mode": "openai", "status": 429, "category": "quota",
    "type": "insufficient_quota", "code": "credit_balance_exhausted", "requestId": "req_123abc",
    "message": "OpenAI API 선불 크레딧이 소진됐어요.", "attempts": 1,
}
GPT = {"emotion": "calm", "intensity": .6, "durationMs": 2800}


def test_quota_preserves_draft_gaze_and_manual_controls_and_probe_is_explicit(page):
    conversations = []
    probe_calls = []

    def reply(route):
        conversations.append(route.request.post_data_json)
        if len(conversations) == 1:
            route.fulfill(status=429, json={"detail": QUOTA["message"], "diagnostic": QUOTA})
        else:
            route.fulfill(json={"text": "이제 대화를 이어가요.", **GPT})

    def probe(route):
        if route.request.method == "GET":
            route.fulfill(json={**CONFIG, "lastResponse": QUOTA})
        else:
            probe_calls.append(route.request)
            route.fulfill(json={"diagnostic": QUOTA, "config": CONFIG})

    page.route("**/api/reply", reply)
    page.route("**/api/openai/diagnose", probe)
    open_camera_simulator(page)
    page.locator("#camera-start").click()
    expect(page.locator("#camera-status")).to_contain_text("얼굴 추적 중")
    page.locator("#tts").uncheck()
    send_text(page, "다시 보내도 남아 있을 문장")
    expect(page.locator("#error")).to_have_text(QUOTA["message"])
    expect(page.locator("#openai-diagnostic-details")).to_contain_text("credit_balance_exhausted")
    expect(page.locator("#openai-diagnostic-status")).to_contain_text("v2/.env")
    expect(page.locator("#input")).to_have_value("다시 보내도 남아 있을 문장")
    assert len(conversations) == 1 and not probe_calls

    page.locator("#openai-probe").click()
    expect(page.locator("#openai-diagnostic-status")).to_contain_text(QUOTA["message"])
    assert len(probe_calls) == 1
    expect(page.locator("#camera-status")).to_contain_text("얼굴 추적 중")
    open_playground(page)
    expect(page.locator("#emotion-trigger")).to_be_enabled()
    page.locator("#send").click()
    expect(page.locator(".message.assistant")).to_contain_text("이제 대화를 이어가요.")
    expect(page.locator("#state")).to_have_text("IDLE")
    expect(page.locator("#error")).to_be_hidden()
    assert len(conversations) == 2


def test_benchmark_stops_on_quota_and_resumes_only_unfinished_results(page):
    requests = []
    scenario_ids = ["positive-01", "positive-02", "positive-02", "positive-03"]

    def benchmark(route):
        item = route.request.post_data_json
        requests.append(item)
        number = len(requests)
        assert item["scenarioId"] == scenario_ids[number - 1]
        if number == 2:
            llm = {"error": "baseline_error", "category": "quota", "diagnostic": QUOTA, "upstreamStatus": 429, "attempts": 1}
        elif number == 4:
            llm = {"error": "baseline_error", "category": "rate_limit", "upstreamStatus": 429, "attempts": 3}
        else:
            llm = GPT
        route.fulfill(json={"scenarioId": item["scenarioId"], "llm": llm,
                            "jev": None if item.get("gptOnly") else decision(), "endToEndMs": 10})

    page.route("**/api/jev/benchmark", benchmark)
    open_simulator(page)
    open_playground(page)
    page.locator("#jev-enable").check()
    page.locator("#jev-benchmark > summary").click()
    expect(page.locator("#jev-scenario option")).to_have_count(56)
    batch = page.locator("#jev-bench-all")
    status = page.locator("#jev-benchmark-status")
    batch.click()
    expect(status).to_contain_text("GPT 비교 중지")
    expect(status).to_contain_text("크레딧")
    expect(batch).to_have_text("미완료 55건 이어서")
    assert len(requests) == 2

    batch.click()
    expect(status).to_contain_text("미완료 54건")
    expect(status).to_contain_text("일시")
    assert len(requests) == 4
    assert requests[2] == {"scenarioId": "positive-02", "gptOnly": True}
