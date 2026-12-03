"""V2.2 camera lifecycle and gaze integration in Chrome."""

import pytest
from playwright.sync_api import expect

from v2.tests.browser_character import SPEECH_FIXTURE, open_simulator, page, v2_server

CAMERA_FIXTURE = """
(() => {
  const fixture = window.cameraFixture = {
    requests: [], streams: [], faces: [{x: .32, y: .41, width: .18, height: .22, confidence: .9}],
    detections: 0, opened: 0, closed: 0,
  };
  fixture.makeStream = () => {
    const canvas = document.createElement('canvas');
    canvas.width = fixture.width ?? 320;
    canvas.height = fixture.height ?? 240;
    const context = canvas.getContext('2d');
    let frame = 0;
    function paint() {
      context.fillStyle = fixture.color ?? (++frame % 2 ? '#25405a' : '#58758a');
      context.fillRect(0, 0, canvas.width, canvas.height);
    }
    paint();
    const stream = canvas.captureStream(15);
    const timer = setInterval(paint, 50);
    const track = stream.getVideoTracks()[0];
    const stop = track.stop.bind(track);
    track.stop = () => { clearInterval(timer); stop(); };
    fixture.streams.push(stream);
    return stream;
  };
  const getUserMedia = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
  navigator.mediaDevices.getUserMedia = async options => {
    if (!options.video) return getUserMedia(options);
    fixture.requests.push(options);
    if (fixture.error) throw new DOMException('synthetic camera failure', fixture.error);
    if (fixture.defer) return new Promise(resolve => { fixture.resolveStream = resolve; });
    return fixture.makeStream();
  };
})();
"""

FACE_FIXTURE = """
export const FilesetResolver = {async forVisionTasks() { return {}; }};
export const FaceDetector = {
  async createFromOptions() {
    const fixture = window.cameraFixture;
    fixture.opened++;
    return {
      detectForVideo(video) {
        if (fixture.inferenceError) throw new Error('synthetic detector failure');
        fixture.detections++;
        return {detections: fixture.faces.map(face => ({
          boundingBox: {
            originX: (face.x - face.width / 2) * video.videoWidth,
            originY: (face.y - face.height / 2) * video.videoHeight,
            width: face.width * video.videoWidth,
            height: face.height * video.videoHeight,
          },
          categories: [{score: face.confidence}],
        }))};
      },
      close() { fixture.closed++; },
    };
  },
};
"""


def open_camera_simulator(page, speech_script=SPEECH_FIXTURE):
    page.route("**/vendor/mediapipe/blaze_face_short_range.tflite", lambda route: route.fulfill(status=200))
    page.route("**/vendor/mediapipe/vision_bundle.mjs", lambda route: route.fulfill(
        content_type="text/javascript", body=FACE_FIXTURE,
    ))
    open_simulator(page, speech_script + CAMERA_FIXTURE)


def test_camera_is_opt_in_preview_is_optional_and_disable_releases_resources(page):
    open_camera_simulator(page)
    camera_status = page.locator("#camera-status")
    preview = page.locator("#camera-preview")
    video = page.locator("#camera-video")
    assert page.evaluate("cameraFixture.requests.length") == 0
    expect(camera_status).to_have_text("카메라 꺼짐")
    expect(preview).to_be_disabled()

    page.locator("#camera-start").click()
    expect(camera_status).to_contain_text("얼굴 추적 중")
    assert page.evaluate("cameraFixture.requests[0].audio") is False
    assert page.evaluate("cameraFixture.requests[0].video.facingMode") == "user"
    expect(video).to_be_hidden()
    preview.check()
    expect(video).to_be_visible()
    assert video.evaluate("element => getComputedStyle(element).transform").startswith("matrix(-1")
    preview.uncheck()
    expect(video).to_be_hidden()

    page.locator("#camera-stop").click()
    expect(camera_status).to_have_text("카메라 꺼짐")
    expect(page.locator("#camera-stop")).to_be_disabled()
    expect(page.locator("#camera-start")).to_be_enabled()
    assert video.evaluate("element => element.srcObject === null")
    assert page.evaluate("cameraFixture.streams[0].getVideoTracks()[0].readyState") == "ended"
    assert page.evaluate("cameraFixture.closed") == 1
    expect(page.locator("#robot")).to_have_attribute("style", "--gaze-yaw: 0.00deg; --gaze-pitch: 0.00deg;")


@pytest.mark.parametrize(("error", "message"), [
    ("NotAllowedError", "카메라 권한을 허용해 주세요"),
    ("NotFoundError", "카메라를 찾을 수 없어요"),
    ("NotReadableError", "다른 앱에서 사용 중인지 확인해 주세요"),
])
def test_camera_start_errors_leave_dialogue_available(page, error, message):
    open_camera_simulator(page)
    page.evaluate("error => { cameraFixture.error = error; }", error)
    page.locator("#camera-start").click()
    expect(page.locator("#camera-status")).to_contain_text(message)
    expect(page.locator("#camera-start")).to_be_enabled()
    assert page.evaluate("cameraFixture.closed") == 1
    page.locator("#tts").uncheck()
    page.locator("#input").fill("Camera error leaves dialogue available.")
    page.locator("#send").click()
    expect(page.locator(".message.assistant")).to_contain_text("Camera error leaves dialogue available.")


def test_missing_model_does_not_request_camera(page):
    page.add_init_script(CAMERA_FIXTURE)
    page.route("**/vendor/mediapipe/blaze_face_short_range.tflite", lambda route: route.fulfill(status=404))
    open_simulator(page)
    page.locator("#camera-start").click()
    expect(page.locator("#camera-status")).to_contain_text("python -m v2.gaze_assets")
    assert page.evaluate("cameraFixture.requests.length") == 0


def test_cancel_pending_permission_releases_late_stream_and_pagehide_stops_camera(page):
    open_camera_simulator(page)
    page.evaluate("cameraFixture.defer = true")
    page.locator("#camera-start").click()
    page.wait_for_function("() => Boolean(cameraFixture.resolveStream)")
    page.locator("#camera-stop").click()
    expect(page.locator("#camera-status")).to_have_text("카메라 꺼짐")
    page.evaluate("cameraFixture.resolveStream(cameraFixture.makeStream())")
    page.wait_for_function("() => cameraFixture.streams[0].getVideoTracks()[0].readyState === 'ended'")
    assert page.evaluate("cameraFixture.closed") == 1

    page.evaluate("cameraFixture.defer = false")
    page.locator("#camera-start").click()
    expect(page.locator("#camera-status")).to_contain_text("얼굴 추적 중")
    page.evaluate("window.dispatchEvent(new PageTransitionEvent('pagehide'))")
    expect(page.locator("#camera-status")).to_have_text("카메라 꺼짐")
    assert page.evaluate("cameraFixture.streams[1].getVideoTracks()[0].readyState") == "ended"
    assert page.evaluate("cameraFixture.closed") == 2


def test_lost_camera_track_closes_detector(page):
    open_camera_simulator(page)
    page.locator("#camera-start").click()
    expect(page.locator("#camera-status")).to_contain_text("얼굴 추적 중")
    page.evaluate("cameraFixture.streams[0].getVideoTracks()[0].dispatchEvent(new Event('ended'))")
    expect(page.locator("#camera-status")).to_contain_text("카메라 연결이 끊겼어요")
    assert page.evaluate("cameraFixture.streams[0].getVideoTracks()[0].readyState") == "ended"
    assert page.evaluate("cameraFixture.closed") == 1


def test_gaze_separates_primary_target_hold_and_smoothing(page):
    open_simulator(page)
    result = page.evaluate("""async () => {
      const {FaceTracker, normalizeFace} = await import('/assets/perception.js');
      const {Gaze, gazeFor} = await import('/assets/gaze.js');
      const face = normalizeFace({
        boundingBox: {originX: -10, originY: 10, width: 40, height: 20},
        categories: [{score: .82}],
      }, 100, 100);
      const other = {...face, x: .8, y: .65, bounds: {...face.bounds, width: .5}};
      const tracker = new FaceTracker();
      const first = tracker.update([face], 0).visible;
      const acquired = tracker.update([face], 125).face.x;
      const locked = tracker.update([other, face], 250).face.x;
      const held = tracker.update([other], 600).face.x;
      const recovered = tracker.update([face], 850).face.x;
      const lost = tracker.update([other], 1600).visible;
      const switched = tracker.update([other], 1725).face.x;

      const aim = {x: .2, y: .25};
      const smooth = new Gaze();
      const initial = smooth.update(aim, 0);
      for (let time = 125; time <= 2000; time += 125) smooth.update(aim, time);
      const jitter = smooth.update({x: .21, y: .26}, 2125);
      const returning = smooth.update(null, 2250);
      let centered;
      for (let time = 2375; time <= 4250; time += 125) centered = smooth.update(null, time);
      return {
        face, acquired, first, locked, held, recovered, lost, switched, initial, jitter, returning, centered,
        max: gazeFor({x: -1, y: -1}), min: gazeFor({x: 2, y: 2}),
        mirrored: gazeFor(aim), direct: gazeFor(aim, false), neutral: gazeFor({x: .53, y: .47}),
      };
    }""")
    assert result["face"]["x"] == .15
    assert result["face"]["confidence"] == .82
    assert result["face"]["bounds"]["left"] == 0
    assert result["first"] is False and result["lost"] is False
    assert result["acquired"] == result["locked"] == result["held"] == result["recovered"] == .15
    assert result["switched"] == .8
    assert result["max"] == {"yaw": 24, "pitch": 13}
    assert result["min"] == {"yaw": -24, "pitch": -13}
    assert result["mirrored"]["yaw"] == pytest.approx(-result["direct"]["yaw"])
    assert result["mirrored"]["pitch"] == result["direct"]["pitch"] > 0
    assert result["neutral"] == {"yaw": 0, "pitch": 0}
    assert 0 < result["initial"]["yaw"] < result["returning"]["yaw"] < result["jitter"]["yaw"]
    assert result["jitter"]["yaw"] == pytest.approx(result["mirrored"]["yaw"], abs=.01)
    assert result["centered"] == {"yaw": 0, "pitch": 0}


def test_gaze_continues_through_voice_interaction_and_returns_to_neutral(page):
    open_camera_simulator(page)
    state = page.locator("#state")
    camera_status = page.locator("#camera-status")
    robot = page.locator("#robot")
    page.locator("#camera-start").click()
    expect(camera_status).to_contain_text("얼굴 추적 중")
    page.wait_for_function("() => parseFloat(document.querySelector('#robot').style.getPropertyValue('--gaze-yaw')) > 4")

    page.locator("#auto-send").check()
    page.locator("#mic").focus()
    page.keyboard.down("Space")
    expect(state).to_have_text("LISTENING")
    expect(robot).to_have_attribute("data-behavior", "listen")
    page.evaluate("cameraFixture.faces[0].x = .43")
    page.wait_for_function("""() => {
      const yaw = parseFloat(document.querySelector('#robot').style.getPropertyValue('--gaze-yaw'));
      return yaw > .5 && yaw < 2;
    }""")
    page.keyboard.up("Space")
    page.evaluate("voiceFixture.transcript('Camera and dialogue can run together.', true)")
    expect(state).to_have_text("GENERATING")
    assert page.locator(".head").evaluate("head => getComputedStyle(head).animationName") == "ponder"
    page.wait_for_function("() => voiceFixture.utterances.length === 1")
    page.evaluate("voiceFixture.utterances[0].onstart()")
    expect(state).to_have_text("SPEAKING")
    assert page.locator(".talk").evaluate("mouth => getComputedStyle(mouth).animationName") == "talk-mouth"
    assert page.locator(".head").evaluate("head => getComputedStyle(head).animationName") == "talk-head"
    page.evaluate("cameraFixture.faces[0].x = .62")
    page.wait_for_function("() => parseFloat(document.querySelector('#robot').style.getPropertyValue('--gaze-yaw')) < -2")
    assert page.locator(".gaze-head").evaluate("head => getComputedStyle(head).transform") != "none"
    expect(camera_status).to_contain_text("얼굴 추적 중")

    page.evaluate("voiceFixture.utterances[0].onend()")
    expect(state).to_have_text("IDLE")
    page.evaluate("cameraFixture.faces = []")
    expect(camera_status).to_contain_text("얼굴을 찾는 중")
    page.wait_for_function("() => parseFloat(document.querySelector('#robot').style.getPropertyValue('--gaze-yaw')) === 0")


def test_gaze_turns_the_3d_head_while_the_base_stays_fixed(page):
    page.set_viewport_size({"width": 1200, "height": 900})
    open_camera_simulator(page)
    page.locator(".head").evaluate("head => { head.style.animation = 'none'; }")
    pose = """() => {
      const center = element => {
        const bounds = element.getBoundingClientRect();
        return {x: bounds.x + bounds.width / 2, y: bounds.y + bounds.height / 2};
      };
      const screen = center(document.querySelector('.robot-screen'));
      const base = center(document.querySelector('.base-light'));
      const visibleVents = Array.from(document.querySelectorAll('.head-shell .shell-vents'))
        .map(vent => {
          const {x, y} = center(vent);
          return document.elementFromPoint(x, y) === vent ? x : null;
        })
        .filter(x => x !== null);
      return {screen, base, visibleVents};
    }"""

    def move_face(x, y, condition):
        page.evaluate("([x, y]) => Object.assign(cameraFixture.faces[0], {x, y})", [x, y])
        page.wait_for_function(f"neutral => {{ const view = ({pose})(); return {condition}; }}", arg=neutral)
        result = page.evaluate(pose)
        assert result["base"] == pytest.approx(neutral["base"], abs=0.5)
        return result

    page.evaluate("Object.assign(cameraFixture.faces[0], {x: .5, y: .5})")
    page.locator("#camera-start").click()
    expect(page.locator("#camera-status")).to_contain_text("얼굴 추적 중")
    neutral = page.evaluate(pose)
    assert not neutral["visibleVents"]

    right = move_face(.08, .5, "view.screen.x > neutral.screen.x + 6 && view.visibleVents.length === 1")
    assert right["visibleVents"][0] < right["screen"]["x"]
    left = move_face(.92, .5, "view.screen.x < neutral.screen.x - 6 && view.visibleVents.length === 1")
    assert left["visibleVents"][0] > left["screen"]["x"]
    move_face(.5, .08, "view.screen.y < neutral.screen.y - 5")
    move_face(.5, .92, "view.screen.y > neutral.screen.y + 5")

    page.locator("#camera-stop").click()
    # Idle micro-motion keeps a small band around center. The looked-away pose is
    # asserted above at more than 6px, so this still requires the head to return.
    page.wait_for_function(f"""neutral => {{
      const view = ({pose})();
      return ['x', 'y'].every(axis => Math.abs(
        (view.screen[axis] - view.base[axis]) - (neutral.screen[axis] - neutral.base[axis])
      ) < 4);
    }}""", arg=neutral)
