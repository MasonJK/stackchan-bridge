"""Uncertainty evaluation uses one prediction and the existing 3D simulator."""

import json

from playwright.sync_api import expect

from v2.tests.browser_character import open_simulator, page, v2_server
from v2.tests.browser_emotion import open_playground, send_text
from v2.tests.browser_perception import open_camera_simulator
from v2.tests.jev_experiment_api import evidence


def load_study(page):
    open_playground(page)
    page.locator("#jev-benchmark > summary").click()
    expect(page.locator("#jev-scenario option")).to_have_count(56)
    sample = evidence().model_dump()
    files = [
        {"scenarioId": "positive-01", "jev": sample, "llm": {"error": "baseline_error"}},
        {"scenarioId": "neutral-01", "jev": {"error": "timeout"}},
    ]
    page.locator("#jev-import").set_input_files({
        "name": "stackchan-jev-comparisons.json",
        "mimeType": "application/json",
        "buffer": json.dumps(files).encode(),
    })
    page.locator("#exp-prepare").click()
    expect(page.locator("#exp-status")).to_have_text("예측 준비 1건 · 고정 평가 표본 1건")


def test_replay_frames_and_counterbalanced_orders(page):
    open_simulator(page)
    result = page.evaluate("""async () => {
      const {replayFrames, motionMetrics} = await import('/assets/experiment-replay.js');
      const {blindTrials} = await import('/assets/experiment-metrics.js');
      const decision = {emotion: 'joy', emotionIntensity: .7, behavior: 'nod', behaviorIntensity: .7, durationMs: 2300};
      const frames = replayFrames(decision);
      const same = JSON.stringify(frames) === JSON.stringify(replayFrames(decision));
      const minimum = Math.min(...frames.map(frame => frame.pose.pitch));
      const maximum = Math.max(...frames.map(frame => Math.abs(frame.pose.yaw)));
      const trials = blindTrials(Array.from({length: 12}, (_, index) => index), () => .31);
      return {
        same, first: frames[0].pose, final: frames.at(-1).pose, minimum, maximum,
        gesture: motionMetrics(decision).gesturePeakDegrees,
        orders: trials.map(trial => trial.order.map(label => trial.mapping[label]).join(',')),
      };
    }""")
    assert result["same"]
    assert result["first"] == {"yaw": 0, "pitch": 0}
    assert abs(result["final"]["pitch"]) < .01
    assert -19 <= result["minimum"] < -1
    assert result["maximum"] <= 30
    assert result["gesture"] > 1
    assert len(set(result["orders"][:6])) == len(set(result["orders"][6:])) == 6


def test_blind_playback_ratings_and_exports_are_local(page):
    open_simulator(page)
    load_study(page)
    requests = []
    page.on("request", lambda request: requests.append(request.url))
    page.locator("#exp-start").click()
    expect(page.locator("#exp-blind")).to_be_visible()
    expect(page.locator("#exp-decisions")).to_be_hidden()
    expect(page.locator(".jev-table")).to_be_hidden()
    expect(page.locator("#emotion-now")).to_be_hidden()
    expect(page.locator("#exp-dialogue")).to_contain_text("논문이 학회에 채택됐어!")

    page.clock.install()
    for count in range(1, 4):
        direction = page.locator("#exp-next").inner_text().split()[-1]
        page.locator(f'[data-condition="{direction}"]').click()
        page.clock.run_for(5750)
        form = page.locator("#exp-rating-form")
        expect(form).to_be_visible()
        for name in ("naturalness", "liveliness", "appropriateness", "distraction"):
            form.locator(f'[data-rating="{name}"]').select_option("4")
        form.get_by_role("button").click()
        expect(page.locator("#exp-ratings")).to_contain_text(f"{count} / 3건")
    page.locator("#exp-preference").select_option("none")
    page.locator("#exp-exit").click()
    expect(page.locator("#exp-developer")).to_be_visible()

    for format in ("json", "csv"):
        with page.expect_download() as downloaded:
            page.locator(f"#exp-{format}").click()
        report = downloaded.value.path().read_text(encoding="utf-8-sig")
        assert "논문이 학회에 채택됐어" not in report
        if format == "json":
            parsed = json.loads(report)
            assert parsed["ratings"]["gesture"]["paired"] == 1
            assert parsed["ratings"]["gesture"]["preferences"]["none"] == 1
            assert parsed["study"]["rows"][0]["evidence"]["confidence"]["emotion"] == .4
            assert parsed["metrics"]["joint"]["overall"]["unavailable"] == 55
        else:
            assert '"scenario_id","category","scope","policy"' in report
            assert '"neutral-01"' in report and '"timeout"' in report
    assert requests == []


def test_replay_resets_gaze_then_yields_to_normal_speech(page):
    open_camera_simulator(page)
    load_study(page)
    calls = []
    page.on("request", lambda request: calls.append(request.url) if request.url.endswith("/api/jev/decision") else None)
    page.locator("#camera-start").click()
    expect(page.locator("#camera-status")).to_contain_text("얼굴 추적 중")
    page.wait_for_function("""() =>
      parseFloat(document.querySelector('.gaze-head').style.getPropertyValue('--pose-yaw')) > 5
    """)
    page.locator("#jev-enable").check()
    page.locator("#jev-events").check()
    page.locator('[data-policy="raw"]').click()
    expect(page.locator("#robot")).to_have_attribute("data-replay", "")
    page.locator("#camera-stop").click()
    expect(page.locator("#camera-status")).to_have_text("카메라 꺼짐")
    assert calls == []
    page.locator("#camera-start").click()
    expect(page.locator("#camera-status")).to_contain_text("얼굴 추적 중")
    assert calls == []
    page.locator("#jev-enable").uncheck()
    send_text(page, "일반 음성 대화를 이어갈게.")
    assert page.locator("#robot").get_attribute("data-replay") is None
    page.wait_for_function("() => voiceFixture.utterances.length === 1")
    page.evaluate("voiceFixture.utterances[0].onstart()")
    expect(page.locator("#state")).to_have_text("SPEAKING")
    page.wait_for_function("""() =>
      parseFloat(document.querySelector('.gaze-head').style.getPropertyValue('--pose-yaw')) > 5
    """)
    page.evaluate("voiceFixture.utterances[0].onend()")
    expect(page.locator("#state")).to_have_text("IDLE")
