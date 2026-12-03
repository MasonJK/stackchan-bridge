"""Jev comparisons, selected motion, and local experiments in Chrome."""

import json

from playwright.sync_api import expect

from v2.tests.browser_character import open_simulator, page, v2_server
from v2.tests.browser_emotion import open_playground, send_text
from v2.tests.browser_perception import open_camera_simulator


def decision(behavior="nod"):
    cue = {"emotion": "joy", "emotionIntensity": .8, "behavior": behavior, "behaviorIntensity": .6, "durationMs": 3500}
    return {"prediction": cue, "decision": cue, "latencyMs": 83, "confidence": {"emotion": .9, "behavior": .8},
            "probabilities": {"emotion": {"joy": .82}, "behavior": {behavior: .76}},
            "usage": {"input_tokens": 52, "output_tokens": 14}}


def enable_jev(page):
    open_playground(page)
    expect(page.locator("#jev-availability")).to_have_text("모의 JEV")
    page.locator("#jev-enable").check()
    expect(page.locator("#jev-mode")).to_have_value("shadow")


def test_baseline_isolation_shadow_comparison_and_active_speech_gaze(page):
    decisions = []
    behavior = iter(["head_tilt", "nod"])

    def decide(route):
        decisions.append(route.request.post_data_json)
        route.fulfill(json=decision(next(behavior)))

    page.route("**/api/jev/decision", decide)
    open_camera_simulator(page)
    camera = page.locator("#camera-status")
    page.locator("#camera-start").click()
    expect(camera).to_contain_text("얼굴 추적 중")
    page.locator("#tts").uncheck()
    send_text(page, "기본 대화")
    expect(page.locator("#state")).to_have_text("IDLE")
    assert decisions == []

    enable_jev(page)
    page.locator("#vision-auto").check()
    send_text(page, "어떤 물건이 보여?")
    expect(page.locator('[data-jev-field="jev-emotion"]')).to_have_text("기쁨")
    expect(page.locator("#emotion-now")).to_have_text("차분함")
    expect(page.locator("#jev-controller")).to_have_text("GPT")
    assert decisions[0]["mode"] == "shadow"
    assert decisions[0]["faceDetected"] is True
    assert decisions[0]["history"][0] == {"role": "user", "content": "기본 대화"}
    assert decisions[0]["userMessage"] == "어떤 물건이 보여?"
    assert "카메라 이미지" in decisions[0]["assistantReply"]
    assert not {"image", "emotion", "intensity"} & decisions[0].keys()
    expect(page.locator("#jev-result")).to_contain_text("JEV 83ms")

    page.locator("#jev-mode").select_option("active")
    page.locator("#tts").check()
    send_text(page, "논문이 합격했어!")
    expect(page.locator("#jev-controller")).to_have_text("JEV Active · 끄덕이기")
    expect(page.locator("#emotion-now")).to_have_text("기쁨")
    page.wait_for_function("() => voiceFixture.utterances.length === 1")
    expect(page.locator("#state")).to_have_text("GENERATING")
    assert "카메라 이미지" in page.evaluate("voiceFixture.utterances[0].text")
    page.evaluate("voiceFixture.utterances[0].onstart()")
    expect(page.locator("#state")).to_have_text("SPEAKING")
    page.evaluate("cameraFixture.faces[0].x = .92")
    page.wait_for_function("""() =>
      parseFloat(document.querySelector('.gaze-head').style.getPropertyValue('--pose-yaw')) < -12
    """)
    page.evaluate("voiceFixture.utterances[0].onend()")
    expect(page.locator("#state")).to_have_text("IDLE")
    assert len(decisions) == 2
    assert decisions[1]["mode"] == "active"


def test_active_failure_falls_back_and_stale_decision_cannot_execute(page):
    page.route("**/api/jev/decision", lambda route: route.fulfill(status=502, json={
        "error": "authentication", "latencyMs": 40,
    }))
    open_simulator(page)
    enable_jev(page)
    page.locator("#jev-mode").select_option("active")
    page.locator("#tts").uncheck()
    send_text(page, "첫 번째 대화")
    expect(page.locator("#jev-controller")).to_have_text("GPT 대체")
    expect(page.locator("#jev-result")).to_contain_text("OpenRouter API 키")
    expect(page.locator("#emotion-now")).to_have_text("차분함")
    expect(page.locator("#error")).to_be_hidden()

    page.evaluate("""() => {
      const fetchOriginal = window.fetch;
      window.fetch = (path, ...args) => path === '/api/jev/decision'
        ? new Promise(resolve => { window.finishDecision = data => resolve(Response.json(data)); })
        : fetchOriginal(path, ...args);
    }""")
    send_text(page, "결정을 기다리는 대화")
    page.wait_for_function("() => Boolean(window.finishDecision)")
    page.locator("#clear").click()
    page.evaluate("(data) => finishDecision(data)", decision("small_reaction"))
    expect(page.locator("#emotion-now")).to_have_text("중립")
    expect(page.locator(".message")).to_have_count(0)
    assert "짧은 반응" not in page.locator("#jev-controller").inner_text()


def test_shadow_events_are_opt_in_and_cooldown_blocks_a_second_event(page):
    requests = []

    def decide(route):
        requests.append(route.request.post_data_json)
        route.fulfill(json={**decision(), "reactionProbability": .8})

    page.route("**/api/jev/decision", decide)
    open_camera_simulator(page)
    enable_jev(page)
    page.locator("#camera-start").click()
    expect(page.locator("#camera-status")).to_contain_text("얼굴 추적 중")
    assert requests == []
    page.locator("#jev-events").check()
    page.locator("#camera-stop").click()
    expect(page.locator("#jev-result")).to_contain_text("person_left")
    assert requests == [{"faceDetected": False, "previousEmotion": "neutral", "previousBehavior": "none",
                         "mode": "shadow", "interaction": "IDLE", "event": "person_left"}]
    page.locator("#camera-start").click()
    expect(page.locator("#camera-status")).to_contain_text("얼굴 추적 중")
    assert len(requests) == 1
    expect(page.locator("#emotion-now")).to_have_text("중립")
    page.locator("#jev-mode").select_option("active")
    expect(page.locator("#jev-events")).to_be_disabled()


def test_benchmark_replay_and_opt_in_export_contain_no_dialogue(page):
    open_simulator(page)
    enable_jev(page)
    page.locator("#jev-benchmark > summary").click()
    expect(page.locator("#jev-scenario option")).to_have_count(56)
    page.locator("#jev-scenario").select_option("multi-01")
    expect(page.locator("#jev-scenario-preview")).to_contain_text("오늘은 처음부터 끝까지 해냈어.")
    page.locator("#jev-bench-one").click()
    expect(page.locator("#jev-benchmark-status")).to_contain_text("1건 비교 완료")
    expect(page.locator("#jev-export")).to_be_disabled()
    page.locator("#jev-record").check()
    page.locator("#jev-bench-one").click()
    expect(page.locator("#jev-log-status")).to_have_text("1건")
    page.locator("#jev-replay-jev").click()
    expect(page.locator("#emotion-now")).to_have_text("호기심")
    page.locator("#jev-replay-llm").click()
    expect(page.locator("#emotion-now")).to_have_text("차분함")
    with page.expect_download() as result:
        page.locator("#jev-export").click()
    exported = result.value.path().read_text(encoding="utf-8")
    assert "오늘은 처음부터" not in exported
    records = json.loads(exported)
    assert len(records) == 1
    assert records[0]["scenarioId"] == "multi-01"
    assert records[0]["jev"]["decision"]["behavior"] == "head_tilt"
    assert "endToEndMs" in records[0]
    page.reload()
    open_playground(page)
    page.locator("#jev-benchmark > summary").click()
    expect(page.locator("#jev-scenario option")).to_have_count(56)
    page.locator("#jev-scenario").select_option("multi-01")
    page.locator("#jev-import").set_input_files({
        "name": "comparison.json", "mimeType": "application/json", "buffer": exported.encode("utf-8"),
    })
    expect(page.locator("#jev-benchmark-status")).to_contain_text("재생할 비교 결과 1건")
    page.locator("#jev-replay-jev").click()
    expect(page.locator("#jev-controller")).to_have_text("평가 재생 · JEV")


def test_selected_motion_replaces_default_gesture_but_preserves_emotion_and_limits(page):
    open_simulator(page)
    outcome = page.evaluate("""async () => {
      const {MotionController} = await import('/assets/motion.js');
      const {EmotionController} = await import('/assets/emotion.js');
      const mood = new EmotionController();
      const command = mood.set({emotion: 'joy', intensity: .8, durationMs: 2500}, 0);
      const moodAt = mood.read(430);
      const gaze = {yaw: 12, pitch: 6};
      const render = behavior => {
        const motion = new MotionController();
        motion.update(gaze, mood.read(0), false, 0);
        motion.trigger(command, 0, 1, {behavior, behaviorIntensity: .8});
        return motion.update(gaze, moodAt, false, 430);
      };
      const nod = render('nod'), tilt = render('head_tilt'), none = render('none');
      const motion = new MotionController();
      motion.trigger(command, 0, 1, {behavior: 'head_tilt', behaviorIntensity: .8});
      motion.update(gaze, mood.read(0), true, 0);
      const before = motion.update(gaze, moodAt, true, 430);
      motion.trigger({emotion: 'neutral', intensity: 0}, 430, 1);
      const after = motion.update(gaze, moodAt, true, 430);
      const capped = motion.update({yaw: 100, pitch: 100}, moodAt, true, 1200);
      return {nod, tilt, none, before, after, capped};
    }""")
    assert outcome["tilt"]["yaw"] > outcome["nod"]["yaw"] + 6
    assert outcome["nod"]["yaw"] == outcome["none"]["yaw"]
    assert outcome["nod"]["pitch"] < outcome["none"]["pitch"]
    assert outcome["before"] == outcome["after"]
    assert outcome["capped"] == {"yaw": 30, "pitch": 19}
