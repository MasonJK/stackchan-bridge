"""Single-frame camera attachments, using webcam and speech fixtures."""

from base64 import b64decode

from playwright.sync_api import expect

from v2.tests.browser_character import LOCAL_RECORDING, page, v2_server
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


def speak(page, text):
    page.locator("#mic").focus()
    page.keyboard.down("Space")
    expect(page.locator("#state")).to_have_text("LISTENING")
    page.keyboard.up("Space")
    page.evaluate("text => voiceFixture.transcript(text, true)", text)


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
    expect(page.locator("#vision-status")).to_contain_text("다음 메시지에 카메라 사진 한 장")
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


def test_opted_in_voice_statements_send_fresh_images_while_gaze_and_tts_continue(page):
    open_camera_simulator(page)
    page.evaluate("cameraFixture.color = '#c71923'")
    start_camera(page)
    page.locator("#tts").uncheck()
    page.locator("#auto-send").check()
    with page.expect_request("**/api/reply") as request:
        speak(page, "오늘 새 컵을 샀어.")
    assert "image" not in request.value.post_data_json
    expect(page.locator("#state")).to_have_text("IDLE")

    page.locator("#vision-auto").check()
    expect(page.locator("#vision-status")).to_contain_text("메시지를 보낼 때마다 새 사진 한 장")
    page.locator("#tts").check()
    with page.expect_request("**/api/reply") as request:
        speak(page, "빨간 컵을 보여줄게.")
    first_image = request.value.post_data_json["image"]
    assert first_image.startswith("data:image/jpeg;base64,")
    assert request.value.post_data_json["messages"][-1]["content"] == "빨간 컵을 보여줄게."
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
    video_time = page.locator("#camera-video").evaluate("video => video.currentTime")
    page.evaluate("cameraFixture.color = '#15c927'")
    page.wait_for_function("time => document.querySelector('#camera-video').currentTime > time + .15", arg=video_time)
    with page.expect_request("**/api/reply") as request:
        speak(page, "이번에는 녹색 컵을 들고 있어.")
    assert request.value.post_data_json["image"] != first_image
    assert all(set(entry) == {"role", "content"} for entry in request.value.post_data_json["messages"])
    expect(page.locator("#state")).to_have_text("IDLE")


def test_opted_in_typed_statements_take_fresh_images_at_send(page):
    open_camera_simulator(page)
    page.evaluate("cameraFixture.color = '#c71923'")
    start_camera(page)
    page.locator("#vision-auto").check()
    page.locator("#tts").uncheck()
    draft = page.locator("#input")
    send = page.locator("#send")
    submitted = []
    page.on("request", lambda request: submitted.append(request) if request.url.endswith("/api/reply") else None)
    draft.fill("빨간 컵을 가져왔어.")
    expect(send).to_have_text("사진과 보내기")
    video_time = page.locator("#camera-video").evaluate("video => video.currentTime")
    page.wait_for_function("time => document.querySelector('#camera-video').currentTime > time + .15", arg=video_time)
    assert submitted == []
    with page.expect_request("**/api/reply") as request:
        draft.press("Enter")
    first = request.value.post_data_json
    assert first["image"].startswith("data:image/jpeg;base64,")
    assert first["messages"][-1]["content"] == "빨간 컵을 가져왔어."
    expect(page.locator("#state")).to_have_text("IDLE")

    video_time = page.locator("#camera-video").evaluate("video => video.currentTime")
    page.evaluate("cameraFixture.color = '#15c927'")
    page.wait_for_function("time => document.querySelector('#camera-video').currentTime > time + .15", arg=video_time)
    second = turn(page, "지금은 녹색 컵이야.")
    assert second["image"] != first["image"]
    assert all(set(entry) == {"role", "content"} for entry in second["messages"])
    expect(page.locator("#state")).to_have_text("IDLE")

    page.locator("#vision-auto").uncheck()
    expect(send).to_have_text("보내기")
    assert "image" not in turn(page, "그다음에는 사진 첨부를 껐어.")


def test_both_input_methods_use_text_when_camera_is_unavailable(page):
    open_camera_simulator(page)
    expect(page.locator("#vision-ask")).to_be_disabled()
    page.locator("#vision-auto").check()
    page.locator("#tts").uncheck()
    page.locator("#auto-send").check()
    page.evaluate("cameraFixture.error = 'NotFoundError'")
    page.locator("#camera-start").click()
    expect(page.locator("#camera-status")).to_contain_text("카메라를 찾을 수 없어요")
    with page.expect_request("**/api/reply") as request:
        speak(page, "오늘은 책상을 정리했어.")
    assert "image" not in request.value.post_data_json
    expect(page.locator("#state")).to_have_text("IDLE")
    expect(page.locator("#send")).to_have_text("보내기")
    assert "image" not in turn(page, "계속 입력할 수 있어.")


def test_local_korean_voice_turn_also_includes_a_snapshot(page):
    page.route("**/api/speech/status", lambda route: route.fulfill(json={"korean_ready": True}))
    page.route("**/api/speech/transcribe", lambda route: route.fulfill(json={"text": "지금 의자에 앉았어."}))
    open_camera_simulator(page, LOCAL_RECORDING)
    start_camera(page)
    expect(page.locator("#local-korean-status")).to_be_visible()
    page.locator("#tts").uncheck()
    page.locator("#vision-auto").check()
    page.locator("#auto-send").check()
    page.locator("#mic").focus()
    page.keyboard.down("Space")
    expect(page.locator("#activity")).to_have_text("마이크 입력을 듣는 중")
    with page.expect_request("**/api/reply") as request:
        page.keyboard.up("Space")
    assert request.value.post_data_json["messages"][-1]["content"] == "지금 의자에 앉았어."
    assert request.value.post_data_json["image"].startswith("data:image/jpeg;base64,")
    expect(page.locator("#state")).to_have_text("IDLE")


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
