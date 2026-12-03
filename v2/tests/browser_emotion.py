"""V2.4-A animation timelines and the manual playground in Chrome."""

import re

import pytest
from playwright.sync_api import expect

from v2.tests.browser_character import open_simulator, page, v2_server
from v2.tests.browser_perception import open_camera_simulator


def open_playground(page):
    page.locator("#emotion-playground > summary").click()


def apply_emotion(page, name, intensity, duration="hold"):
    page.locator("#emotion-choice").select_option(name)
    page.locator("#emotion-intensity").fill(str(intensity))
    page.locator("#emotion-duration").select_option(duration)
    page.locator("#emotion-trigger").click()


def test_timeline_blends_sustains_expires_and_can_be_interrupted(page):
    open_simulator(page)
    result = page.evaluate("""async () => {
      const {EmotionController, EMOTIONS} = await import('/assets/emotion.js');
      const mood = new EmotionController({transitionMs: 400, releaseMs: 600});
      const initial = mood.read(0);
      mood.set({emotion: 'joy', intensity: .8, durationMs: 1000}, 0);
      const rising = [0, 100, 200, 400].map(time => mood.read(time).intensity);
      const hold = mood.read(1400);
      const decay = mood.read(1700);
      const expired = mood.read(2000);
      mood.set({emotion: 'curiosity', intensity: .6, durationMs: null}, 2100);
      const before = mood.read(2270);
      mood.set({emotion: 'concern', intensity: .75, durationMs: null}, 2270);
      const after = mood.read(2270);
      const mixed = mood.read(2470);
      const kept = mood.read(12000);
      mood.set({emotion: 'neutral'}, 12000);
      const cancelStart = mood.read(12000);
      const cancelling = mood.read(12300);
      const neutral = mood.read(12600);
      const supported = EMOTIONS.map(emotion => {
        mood.set({emotion, intensity: 2, durationMs: null}, 13000);
        return mood.read(13800);
      });
      mood.set({emotion: 'joy', intensity: 0}, 14000);
      return {initial, rising, hold, decay, expired, before, after, mixed,
        kept, cancelStart, cancelling, neutral, supported, zero: mood.read(14700)};
    }""")
    assert result["initial"]["emotion"] == "neutral"
    assert result["rising"] == pytest.approx([0, 0.0828125, 0.4, 0.8])
    assert result["hold"]["intensity"] == .8
    assert result["decay"]["intensity"] == pytest.approx(.4)
    assert result["expired"]["emotion"] == "neutral"
    assert result["before"] == result["after"]
    assert result["mixed"]["weights"]["curiosity"] > 0
    assert result["mixed"]["weights"]["concern"] > 0
    assert result["kept"]["emotion"] == "concern"
    assert result["kept"] == result["cancelStart"]
    assert result["cancelling"]["intensity"] == pytest.approx(.375)
    assert result["neutral"] == result["zero"] == result["initial"]
    assert [entry["emotion"] for entry in result["supported"]] == [
        "neutral", "joy", "curiosity", "surprise", "concern", "calm",
    ]
    assert [entry["intensity"] for entry in result["supported"]] == [1] * 6


def test_motion_is_relative_to_gaze_continuous_and_limited(page):
    open_simulator(page)
    result = page.evaluate("""async () => {
      const {EmotionController} = await import('/assets/emotion.js');
      const {HEAD_LIMITS, MotionController} = await import('/assets/motion.js');
      const emotion = new EmotionController();
      const motion = new MotionController();
      const gaze = {yaw: 15, pitch: 8};
      const update = (time, target = gaze, speaking = false) =>
        motion.update(target, emotion.read(time), speaking, time);
      const set = (request, time) => {
        const {sustain} = emotion.read(time);
        motion.trigger(emotion.set(request, time), time, sustain);
      };
      update(0);
      const tracked = update(1000);
      set({emotion: 'surprise', intensity: 1, durationMs: null}, 1500);
      const startled = update(1710);
      set({emotion: 'joy', intensity: .8, durationMs: null}, 1710);
      const switched = update(1710);
      const held = update(4200);
      const settled = update(5200);
      set({emotion: 'neutral'}, 5200);
      const restarted = update(5200);
      const returned = update(6300);
      const max = update(8000, {yaw: 100, pitch: 100}, true);
      const min = update(9600, {yaw: -100, pitch: -100}, true);
      return {limits: HEAD_LIMITS, tracked, startled, switched, held, settled, restarted, returned, max, min};
    }""")
    assert result["tracked"] == pytest.approx({"yaw": 15, "pitch": 8}, abs=.01)
    assert result["startled"]["pitch"] > result["tracked"]["pitch"] + 6
    assert result["switched"] == pytest.approx(result["startled"])
    assert result["settled"] == pytest.approx(result["held"])
    assert result["restarted"] == pytest.approx(result["settled"])
    assert result["returned"] == pytest.approx(result["tracked"], abs=.01)
    assert result["max"] == result["limits"]
    assert result["min"] == {axis: -value for axis, value in result["limits"].items()}


def test_playground_renders_six_expressions_and_continuous_intensity(page):
    open_simulator(page)
    expect(page.locator("#emotion-choice")).to_be_hidden()
    open_playground(page)
    emotion_label = page.locator("#emotion-now")
    active = page.locator("#emotion-current-intensity")
    mouth = page.locator(".mouth")
    expect(mouth).to_have_attribute("d", re.compile("^M"))
    neutral_path = mouth.get_attribute("d")
    paths = {neutral_path}
    for emotion, label in [
        ("joy", "기쁨"), ("curiosity", "호기심"), ("surprise", "놀람"),
        ("concern", "걱정"), ("calm", "차분함"),
    ]:
        apply_emotion(page, emotion, .18)
        expect(emotion_label).to_have_text(label)
        expect(active).to_have_text("0.18")
        paths.add(mouth.get_attribute("d"))
    assert len(paths) == 6
    apply_emotion(page, "neutral", .6)
    expect(emotion_label).to_have_text("중립")
    expect(active).to_have_text("0.60")
    assert mouth.get_attribute("d") != neutral_path

    apply_emotion(page, "joy", .18)
    expect(emotion_label).to_have_text("기쁨")
    expect(active).to_have_text("0.18")
    mild_width = mouth.evaluate("mouth => mouth.getBBox().width")
    apply_emotion(page, "joy", .86, "1000")
    expect(active).to_have_text("0.86")
    assert mouth.evaluate("mouth => mouth.getBBox().width") > mild_width + 2
    expect(emotion_label).to_have_text("중립")
    expect(active).to_have_text("0.00")
    expect(mouth).to_have_attribute("d", neutral_path)


def test_eyes_blink_with_emotion_and_respect_reduced_motion(page):
    open_simulator(page)
    result = page.evaluate("""async () => {
      const {EmotionController} = await import('/assets/emotion.js');
      const {ExpressionRenderer} = await import('/assets/expression.js');
      const robot = document.querySelector('#robot');
      const eye = robot.querySelector('.eye');
      const height = (renderer, weights, time, reducedMotion = false) => {
        renderer.show(weights, 'idle', time, reducedMotion);
        return eye.getBBox().height;
      };
      const emotion = new EmotionController();
      const neutral = emotion.read(0).weights;
      emotion.set({emotion: 'joy', durationMs: null}, 0);
      const joy = emotion.read(1000).weights;
      const idle = new ExpressionRenderer(robot);
      const joyful = new ExpressionRenderer(robot);
      const idleOpen = height(idle, neutral, 0);
      const idleAtJoyBlink = height(idle, neutral, 2590);
      const idleBlink = height(idle, neutral, 3742);
      const joyOpen = height(joyful, joy, 0);
      const joyBlink = height(joyful, joy, 2590);
      const joyReduced = height(joyful, joy, 2590, true);
      return {idleOpen, idleAtJoyBlink, idleBlink, joyOpen, joyBlink, joyReduced};
    }""")
    assert result["idleAtJoyBlink"] == result["idleOpen"]
    assert result["idleBlink"] < result["idleOpen"] / 3
    assert result["joyBlink"] < result["joyOpen"] / 3
    assert result["joyReduced"] == result["joyOpen"]


def test_manual_mood_persists_with_gaze_listening_and_speaking(page):
    open_camera_simulator(page)
    open_playground(page)
    page.locator("#emotion-auto").uncheck()
    apply_emotion(page, "joy", .8)
    active = page.locator("#emotion-current-intensity")
    expect(active).to_have_text("0.80")
    page.locator("#camera-start").click()
    expect(page.locator("#camera-status")).to_contain_text("얼굴 추적 중")
    page.wait_for_function("() => parseFloat(document.querySelector('.gaze-head').style.getPropertyValue('--pose-yaw')) > 6")

    page.locator("#auto-send").check()
    page.locator("#mic").focus()
    page.keyboard.down("Space")
    expect(page.locator("#state")).to_have_text("LISTENING")
    expect(page.locator("#emotion-now")).to_have_text("기쁨")
    page.keyboard.up("Space")
    page.evaluate("voiceFixture.transcript('This is an expressive conversation.', true)")
    page.wait_for_function("() => voiceFixture.utterances.length === 1")
    page.evaluate("voiceFixture.utterances[0].onstart()")
    expect(page.locator("#state")).to_have_text("SPEAKING")
    expect(active).to_have_text("0.80")
    assert page.locator(".talk").evaluate("mouth => getComputedStyle(mouth).animationName") == "talk-mouth"

    page.evaluate("Object.assign(cameraFixture.faces[0], {x: .9, y: .16})")
    page.wait_for_function("""() => {
      const head = document.querySelector('.gaze-head');
      return parseFloat(head.style.getPropertyValue('--pose-yaw')) < -12
        && parseFloat(head.style.getPropertyValue('--pose-pitch')) > 5;
    }""")
    page.locator("#emotion-neutral").click()
    expect(page.locator("#emotion-now")).to_have_text("중립")
    expect(page.locator("#state")).to_have_text("SPEAKING")
    assert page.locator(".gaze-head").evaluate(
        "head => parseFloat(head.style.getPropertyValue('--pose-yaw'))"
    ) < -12
    page.evaluate("voiceFixture.utterances[0].onend()")
    expect(page.locator("#state")).to_have_text("IDLE")


def send_text(page, text):
    page.locator("#input").fill(text)
    page.locator("#send").click()


def observe_cues(page):
    page.evaluate("""async () => {
      const {BehaviorRenderer} = await import('/assets/behavior.js?v=2.5-motion');
      const setEmotion = BehaviorRenderer.prototype.setEmotion;
      window.observedCues = [];
      BehaviorRenderer.prototype.setEmotion = function(cue) {
        observedCues.push(cue);
        setEmotion.call(this, cue);
      };
    }""")


def test_automatic_emotion_precedes_speech_and_manual_controls_remain_available(page):
    replies = iter([
        {"text": "논문 합격이라니, 축하해!", "emotion": "joy", "intensity": .84, "durationMs": 6000},
        {"text": "같이 한 번 정리해 보자.", "emotion": "concern", "intensity": .44, "durationMs": 2500},
        {"text": "천천히 시작해 볼게.", "emotion": "calm", "intensity": .34, "durationMs": 6000},
        {"text": "그대로 이어서 말해 줘.", "emotion": "other", "intensity": 2, "durationMs": None},
    ])
    requests = []

    def answer(route):
        requests.append(route.request.post_data_json)
        route.fulfill(json=next(replies))

    page.route("**/api/reply", answer)
    open_simulator(page)
    observe_cues(page)
    open_playground(page)
    mood = page.locator("#emotion-now")
    intensity = page.locator("#emotion-current-intensity")
    automatic = page.locator("#emotion-auto")
    mode = page.locator("#emotion-mode")
    state = page.locator("#state")
    expect(mode).to_have_text("자동 켜짐")

    send_text(page, "오늘 논문이 합격했어!")
    expect(page.locator(".message.assistant .bubble").last).to_have_text("논문 합격이라니, 축하해!")
    page.wait_for_function("() => voiceFixture.utterances.length === 1")
    expect(state).to_have_text("GENERATING")
    expect(mood).to_have_text("기쁨")
    expect(intensity).to_have_text("0.84")
    assert page.evaluate("voiceFixture.utterances[0].text") == "논문 합격이라니, 축하해!"
    assert page.evaluate("observedCues") == [{"emotion": "joy", "intensity": .84, "durationMs": 6000}]
    page.evaluate("voiceFixture.utterances[0].onstart()")
    expect(state).to_have_text("SPEAKING")
    page.evaluate("voiceFixture.utterances[0].onend()")
    expect(state).to_have_text("IDLE")
    expect(mood).to_have_text("기쁨")
    assert page.evaluate("observedCues.length") == 1

    apply_emotion(page, "surprise", .6)
    expect(mood).to_have_text("놀람")
    automatic.uncheck()
    page.locator("#tts").uncheck()
    expect(mode).to_have_text("수동 모드")
    send_text(page, "방금 실수했어.")
    expect(page.locator(".message.assistant").last).to_contain_text("같이 한 번 정리해 보자.")
    expect(state).to_have_text("IDLE")
    expect(mood).to_have_text("놀람")
    assert page.evaluate("observedCues.length") == 2

    automatic.check()
    send_text(page, "천천히 설명해줘.")
    expect(mood).to_have_text("차분함")
    expect(intensity).to_have_text("0.34")
    assert page.evaluate("voiceFixture.utterances.length") == 1
    send_text(page, "계속 이야기할게.")
    expect(page.locator(".message.assistant").last).to_contain_text("그대로 이어서 말해 줘.")
    expect(mood).to_have_text("중립")
    assert len(requests) == 4
    assert requests[1]["messages"][1] == {"role": "assistant", "content": "논문 합격이라니, 축하해!"}
    assert all(set(message) == {"role", "content"} for request in requests for message in request["messages"])


def test_automatic_emotion_from_spoken_camera_turn_composes_with_gaze(page):
    page.route("**/api/reply", lambda route: route.fulfill(json={
        "text": "재미있는 물건이네. 어떤 부분이 궁금해?", "emotion": "curiosity",
        "intensity": .8, "durationMs": 6000,
    }))
    open_camera_simulator(page)
    open_playground(page)
    page.locator("#camera-start").click()
    expect(page.locator("#camera-status")).to_contain_text("얼굴 추적 중")
    page.locator("#vision-auto").check()
    page.locator("#auto-send").check()
    page.locator("#mic").focus()
    page.keyboard.down("Space")
    expect(page.locator("#state")).to_have_text("LISTENING")
    page.keyboard.up("Space")
    with page.expect_request("**/api/reply") as turn:
        page.evaluate("voiceFixture.transcript('이 물건은 어떻게 작동할까?', true)")
    payload = turn.value.post_data_json
    assert payload["image"].startswith("data:image/jpeg;base64,")
    assert payload["messages"] == [{"role": "user", "content": "이 물건은 어떻게 작동할까?"}]
    expect(page.locator("#emotion-now")).to_have_text("호기심")
    page.wait_for_function("() => voiceFixture.utterances.length === 1")
    page.evaluate("voiceFixture.utterances[0].onstart()")
    expect(page.locator("#state")).to_have_text("SPEAKING")
    page.evaluate("cameraFixture.faces[0].x = .92")
    page.wait_for_function("""() =>
      parseFloat(document.querySelector('.gaze-head').style.getPropertyValue('--pose-yaw')) < -12
    """)
    expect(page.locator("#emotion-now")).to_have_text("호기심")

    page.evaluate("voiceFixture.utterances[0].onerror({error: 'synthesis-failed'})")
    expect(page.locator("#state")).to_have_text("ERROR")
    expect(page.locator(".message.assistant")).to_contain_text("재미있는 물건이네.")
    expect(page.locator("#emotion-now")).to_have_text("호기심")


def test_cancel_and_clear_ignore_replies_that_arrive_late(page):
    open_simulator(page)
    observe_cues(page)
    open_playground(page)
    page.locator("#tts").uncheck()
    page.evaluate("""() => {
      window.pendingReplies = [];
      const fetchOriginal = window.fetch;
      window.fetch = (path, ...args) => path === '/api/reply'
        ? new Promise(resolve => pendingReplies.push(body => resolve(Response.json(body))))
        : fetchOriginal(path, ...args);
    }""")

    send_text(page, "취소할 메시지")
    page.wait_for_function("() => pendingReplies.length === 1")
    page.locator("#stop").click()
    send_text(page, "표시할 메시지")
    page.wait_for_function("() => pendingReplies.length === 2")
    page.evaluate("pendingReplies[1]({text: '표시할 답변', emotion: 'calm', intensity: .55, durationMs: 6000})")
    expect(page.locator("#emotion-now")).to_have_text("차분함")
    page.evaluate("pendingReplies[0]({text: '취소된 답변', emotion: 'joy', intensity: 1, durationMs: 6000})")
    expect(page.locator(".message.assistant")).to_have_count(1)
    expect(page.locator(".message.assistant")).to_contain_text("표시할 답변")
    assert page.evaluate("observedCues.length") == 1

    send_text(page, "지워질 메시지")
    page.wait_for_function("() => pendingReplies.length === 3")
    page.locator("#clear").click()
    page.evaluate("pendingReplies[2]({text: '늦게 온 답변', emotion: 'surprise', intensity: 1, durationMs: 1000})")
    expect(page.locator("#emotion-now")).to_have_text("중립")
    expect(page.locator(".message")).to_have_count(0)
    assert page.evaluate("observedCues.map(cue => cue.emotion)") == ["calm", "neutral"]
