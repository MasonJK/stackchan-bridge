"""Single-frame visual questions, using webcam and speech fixtures."""

from base64 import b64decode

from playwright.sync_api import expect

from v2.tests.browser_character import page, v2_server
from v2.tests.browser_perception import open_camera_simulator


def turn(page, text):
    page.locator("#input").fill(text)
    with page.expect_request("**/api/reply") as request:
        page.locator("#send").click()
    return request.value.post_data_json


def start_camera(page):
    page.locator("#camera-start").click()
    expect(page.locator("#camera-status")).to_contain_text("얼굴 추적 중")
    expect(page.locator("#vision-ask")).to_be_enabled()


def test_explicit_question_sends_a_current_resized_jpeg_and_preserves_text_history(page):
    open_camera_simulator(page)
    page.locator("#tts").uncheck()
    expect(page.locator("#vision-auto")).not_to_be_checked()
    page.evaluate("Object.assign(cameraFixture, {width: 1280, height: 720, color: '#c71923'})")
    start_camera(page)
    expect(page.locator("#camera-video")).to_be_hidden()

    question = "지금 뭐가 보여?"
    assert "image" not in turn(page, question)
    expect(page.locator("#state")).to_have_text("IDLE")

    ask = page.locator("#vision-ask")
    ask.click()
    expect(ask).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#vision-status")).to_contain_text("다음 질문에 카메라 사진 한 장")
    video_time = page.locator("#camera-video").evaluate("video => video.currentTime")
    page.evaluate("cameraFixture.color = '#15c927'")
    page.wait_for_function("time => document.querySelector('#camera-video').currentTime > time + .15", arg=video_time)
    visual = turn(page, "내가 지금 들고 있는 게 뭐야?")
    jpeg = visual["image"]
    assert jpeg.startswith("data:image/jpeg;base64,")
    pixels = b64decode(jpeg.split(",", 1)[1])
    assert pixels.startswith(b"\xff\xd8\xff")
    assert len(pixels) < 384 * 1024
    width, height, red, green = page.evaluate("""async data => {
      const photo = new Image();
      photo.src = data;
      await photo.decode();
      const canvas = document.createElement('canvas');
      canvas.width = canvas.height = 1;
      const context = canvas.getContext('2d');
      context.drawImage(photo, 0, 0, 1, 1);
      const [red, green] = context.getImageData(0, 0, 1, 1).data;
      return [photo.naturalWidth, photo.naturalHeight, red, green];
    }""", jpeg)
    assert (width, height) == (768, 432)
    assert green > red + 100  # The frame changed after arming and before the question was sent.
    expect(page.locator(".message.assistant").last).to_contain_text("카메라 이미지 한 장")
    expect(page.locator("#state")).to_have_text("IDLE")
    expect(ask).to_have_attribute("aria-pressed", "false")

    followup = turn(page, "아까 답변을 다시 설명해줘.")
    assert "image" not in followup
    assert all(set(entry) == {"role", "content"} for entry in followup["messages"])
    assert followup["messages"][-3:] == [
        {"role": "user", "content": "내가 지금 들고 있는 게 뭐야?"},
        {"role": "assistant", "content": "카메라 이미지 한 장이 도착했어요. 지금은 이미지 연결을 확인하는 모의 모드예요."},
        {"role": "user", "content": "아까 답변을 다시 설명해줘."},
    ]


def test_opt_in_matches_only_clear_visual_questions_and_voice_keeps_gaze_and_tts(page):
    open_camera_simulator(page)
    start_camera(page)
    page.locator("#vision-auto").check()
    expect(page.locator("#vision-status")).to_contain_text("시각 질문을 보내면 카메라 사진 한 장")
    page.locator("#tts").uncheck()
    assert "image" not in turn(page, "Can you see this log?")
    expect(page.locator("#state")).to_have_text("IDLE")

    page.locator("#tts").check()
    page.locator("#auto-send").check()
    page.locator("#mic").focus()
    page.keyboard.down("Space")
    expect(page.locator("#state")).to_have_text("LISTENING")
    page.keyboard.up("Space")
    with page.expect_request("**/api/reply") as request:
        page.evaluate("voiceFixture.transcript('스택찬, 내가 지금 뭘 들고 있어?', true)")
    assert request.value.post_data_json["image"].startswith("data:image/jpeg;base64,")
    assert request.value.post_data_json["messages"][-1]["content"] == "스택찬, 내가 지금 뭘 들고 있어?"
    expect(page.locator("#state")).to_have_text("GENERATING")
    assert page.locator(".head").evaluate("node => getComputedStyle(node).animationName") == "ponder"
    page.wait_for_function("() => voiceFixture.utterances.length === 1")
    page.evaluate("voiceFixture.utterances[0].onstart()")
    expect(page.locator("#state")).to_have_text("SPEAKING")
    assert page.locator(".talk").evaluate("node => getComputedStyle(node).animationName") == "talk-mouth"
    page.evaluate("cameraFixture.faces[0].x = .51")
    page.wait_for_function("""() => {
      return Math.abs(parseFloat(document.querySelector('#robot').style.getPropertyValue('--gaze-yaw'))) < 2;
    }""")
    expect(page.locator("#camera-status")).to_contain_text("얼굴 추적 중")
    page.evaluate("voiceFixture.utterances[0].onend()")
    expect(page.locator("#state")).to_have_text("IDLE")

    page.locator("#tts").uncheck()
    assert "image" in turn(page, "What am I holding?")
    expect(page.locator("#state")).to_have_text("IDLE")
    page.locator("#vision-auto").uncheck()
    assert "image" not in turn(page, "Can you see this?")


def test_visual_detector_uses_a_narrow_bilingual_match(page):
    open_camera_simulator(page)
    yes, no = page.evaluate("""async () => {
      const {isVisualQuestion} = await import('/assets/vision.js');
      return [
        ['이거 뭐야?', '내가 뭘 들고 있어?', '지금 뭐가 보여?', 'What am I holding?', 'Can you see this?'],
        ['이거 오류 뭐야?', '“이거 뭐야?”를 번역해 줘', 'Please explain: what am I holding?', '오늘 저녁 뭐 먹을까?'],
      ].map(questions => questions.map(isVisualQuestion));
    }""")
    assert all(yes)
    assert not any(no)


def test_camera_unavailable_returns_without_sending_and_keeps_draft(page):
    open_camera_simulator(page)
    requests = []
    page.on("request", lambda req: requests.append(req) if req.url.endswith("/api/reply") else None)
    expect(page.locator("#vision-ask")).to_be_disabled()
    page.locator("#vision-auto").check()
    page.evaluate("cameraFixture.error = 'NotFoundError'")
    page.locator("#camera-start").click()
    expect(page.locator("#camera-status")).to_contain_text("카메라를 찾을 수 없어요")
    page.locator("#input").fill("이거 뭐야?")
    expect(page.locator("#send")).to_have_text("사진과 보내기")
    page.locator("#send").click()
    expect(page.locator("#error")).to_contain_text("카메라를 먼저 켜 주세요")
    expect(page.locator("#input")).to_have_value("이거 뭐야?")
    assert requests == []


def test_camera_stop_during_capture_prevents_image_transmission(page):
    open_camera_simulator(page)
    start_camera(page)
    requests = []
    page.on("request", lambda req: requests.append(req) if req.url.endswith("/api/reply") else None)
    page.evaluate("""() => {
      const original = HTMLCanvasElement.prototype.toBlob;
      HTMLCanvasElement.prototype.toBlob = function(callback, type, quality) {
        original.call(this, jpeg => { window.finishPhoto = () => callback(jpeg); }, type, quality);
      };
    }""")
    page.locator("#vision-ask").click()
    page.locator("#input").fill("지금 뭐가 보여?")
    page.locator("#send").click()
    page.wait_for_function("() => typeof window.finishPhoto === 'function'")
    page.locator("#camera-stop").click()
    page.evaluate("finishPhoto()")
    expect(page.locator("#error")).to_contain_text("카메라 연결이 끊겼어요")
    expect(page.locator("#input")).to_have_value("지금 뭐가 보여?")
    assert requests == []


def test_cancelled_visual_request_does_not_attach_image_to_retry(page):
    open_camera_simulator(page)
    page.locator("#tts").uncheck()
    start_camera(page)
    held = []

    def wait_for_cancel(route):
        held.append(route)

    page.route("**/api/reply", wait_for_cancel)
    page.locator("#vision-ask").click()
    assert "image" in turn(page, "지금 뭐가 보여?")
    with page.expect_event("requestfailed", predicate=lambda req: req.url.endswith("/api/reply")):
        page.locator("#stop").click()
    assert len(held) == 1
    expect(page.locator("#input")).to_have_value("지금 뭐가 보여?")
    expect(page.locator("#vision-ask")).to_have_attribute("aria-pressed", "false")
    page.unroute("**/api/reply", wait_for_cancel)
    assert "image" not in turn(page, "다른 얘기를 해볼까?")
    expect(page.locator("#state")).to_have_text("IDLE")
