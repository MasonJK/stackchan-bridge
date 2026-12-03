"""Run the standalone app in Chrome for Testing with controllable speech events."""

import os
from pathlib import Path
import re
import subprocess
import sys
from time import monotonic, sleep
from urllib.request import urlopen

import pytest
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
BASE = "http://127.0.0.1:8766"
SPEECH_FIXTURE = """
(() => {
  const koreanVoice = {voiceURI: 'ko-default', lang: 'ko-KR', name: 'Korean'};
  const englishVoice = {voiceURI: 'en-default', lang: 'en-US', name: 'English'};
  const alternateEnglish = {voiceURI: 'en-alternate', lang: 'en-GB', name: 'Alternate English'};
  const alternateVoice = {voiceURI: 'ko-alternate', lang: 'ko-KR', name: 'Alternate Korean'};
  const fixture = window.voiceFixture = {
    utterances: [], synthCancelled: 0, voices: [englishVoice, koreanVoice, alternateVoice, alternateEnglish],
  };
  window.SpeechRecognition = class {
    start() { fixture.recognition = this; this.onstart(); }
    stop() { fixture.released = true; }
    abort() { fixture.micAborted = true; }
  };
  fixture.transcript = (text, final) => {
    const segment = [{transcript: text}];
    segment.isFinal = final;
    fixture.recognition.onresult?.({results: [segment]});
  };
  window.SpeechSynthesisUtterance = class {
    constructor(text) { this.text = text; }
  };
  const synthesis = Object.assign(new EventTarget(), {
    getVoices: () => fixture.voices,
    speak: utterance => fixture.utterances.push(utterance),
    cancel: () => { fixture.synthCancelled++; },
  });
  fixture.updateVoices = () => synthesis.dispatchEvent(new Event('voiceschanged'));
  Object.defineProperty(window, 'speechSynthesis', {value: synthesis});
})();
"""
NO_SPEECH = """
  window.SpeechRecognition = undefined;
  window.webkitSpeechRecognition = undefined;
  window.SpeechSynthesisUtterance = undefined;
"""
DEVICE_SPEECH = SPEECH_FIXTURE + """
(() => {
  const fixture = window.voiceFixture;
  fixture.packs = {'ko-KR': 'downloadable'};
  window.SpeechRecognition = class extends window.SpeechRecognition {
    get processLocally() { return this.local ?? false; }
    set processLocally(value) { this.local = value; }

    static async available({langs, processLocally}) {
      if (!processLocally) return 'unavailable';
      return fixture.packs[langs[0]] ?? 'unavailable';
    }

    static install(options) {
      fixture.installedOptions = options;
      return new Promise(resolve => {
        fixture.finishInstall = installed => {
          if (installed) fixture.packs[options.langs[0]] = 'available';
          resolve(installed);
        };
      });
    }
  };
})();
"""
LOCAL_RECORDING = SPEECH_FIXTURE + """
(() => {
  const fixture = window.voiceFixture;
  fixture.releasedTracks = 0;
  navigator.mediaDevices.getUserMedia = async () => ({
    getTracks: () => [{stop() { fixture.releasedTracks += 1; }}],
  });
  window.MediaRecorder = class {
    static isTypeSupported(format) { return format === 'audio/webm;codecs=opus'; }
    state = 'inactive';
    start() { this.state = 'recording'; }
    stop() {
      this.state = 'inactive';
      queueMicrotask(() => {
        this.ondataavailable?.({data: new Blob(['sample'], {type: 'audio/webm'})});
        this.onstop?.();
      });
    }
  };
})();
"""


@pytest.fixture(scope="module", autouse=True)
def v2_server(tmp_path_factory):
    with subprocess.Popen(
        [sys.executable, "-m", "v2"], cwd=ROOT,
        env={
            **os.environ, "STACKCHAN_MOCK": "1",
            "HF_HUB_CACHE": str(tmp_path_factory.mktemp("empty-model-cache")),
        },
    ) as process:
        try:
            deadline = monotonic() + 10
            while monotonic() < deadline:
                if process.poll() is not None:
                    pytest.fail("V2 exited before startup")
                try:
                    with urlopen(BASE + "/api/config", timeout=0.25):
                        break
                except OSError:
                    sleep(0.05)
            else:
                pytest.fail("V2 did not start")
            yield
        finally:
            process.terminate()
            process.wait(timeout=10)


@pytest.fixture
def page():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chromium")
        yield browser.new_page()
        browser.close()


def open_simulator(page, script=SPEECH_FIXTURE):
    page.add_init_script(script)
    page.goto(BASE)
    expect(page.locator("#model")).to_have_text("모의 모델")
    expect(page.locator("#state")).to_have_text("IDLE")


def test_spoken_reply_plays_with_cached_text_only_conversation_module(page):
    def legacy_module(route):
        current = route.fetch()
        source = current.text()
        assert "return data;" in source
        route.fulfill(response=current, body=source.replace("return data;", "return assistant.content;"))

    page.route(re.compile(r"/assets/conversation\.js(?:\?|$)"), legacy_module)
    open_simulator(page)
    page.locator("#auto-send").check()
    page.locator("#mic").focus()
    page.keyboard.down("Space")
    state = page.locator("#state")
    expect(state).to_have_text("LISTENING")
    page.keyboard.up("Space")
    page.evaluate("voiceFixture.transcript('스택찬, 만나서 반가워!', true)")

    reply = page.locator(".message.assistant .bubble")
    expect(reply).to_contain_text("만나서 반가워")
    page.wait_for_function("() => voiceFixture.utterances.length === 1")
    assert page.evaluate("voiceFixture.utterances[0].text") == reply.inner_text()
    assert page.evaluate("voiceFixture.utterances[0].lang") == "ko-KR"
    page.evaluate("voiceFixture.utterances[0].onstart()")
    expect(state).to_have_text("SPEAKING")
    page.evaluate("voiceFixture.utterances[0].onend()")
    expect(state).to_have_text("IDLE")
    expect(page.locator("#error")).to_be_hidden()


def test_text_conversation_speaks_only_after_playback_starts(page):
    open_simulator(page)
    state = page.locator("#state")
    draft = page.locator("#input")
    robot = page.locator("#robot")
    draft.fill("내 이름은 하나야")
    draft.press("Shift+Enter")
    expect(draft).to_have_value("내 이름은 하나야\n")
    draft.press("Enter")
    expect(state).to_have_text("GENERATING")
    expect(robot).to_have_attribute("data-behavior", "generate")
    expect(page.locator(".message.assistant")).to_contain_text("하나")
    page.wait_for_function("() => voiceFixture.utterances.length === 1")
    expect(state).to_have_text("GENERATING")
    assert page.evaluate("voiceFixture.utterances[0].voice.lang") == "ko-KR"
    page.evaluate("voiceFixture.utterances[0].onstart()")
    expect(state).to_have_text("SPEAKING")
    expect(robot).to_have_attribute("data-behavior", "speak")
    page.evaluate("voiceFixture.utterances[0].onend()")
    expect(state).to_have_text("IDLE")

    page.locator("#tts").uncheck()
    draft.fill("내 이름 기억해?")
    page.locator("#send").click()
    expect(page.locator(".message.assistant").last).to_contain_text("아까는 ‘내 이름은 하나야’")
    expect(state).to_have_text("IDLE")
    assert page.evaluate("voiceFixture.utterances.length") == 1

    page.locator("#clear").click()
    expect(page.locator(".message")).to_have_count(0)
    draft.fill("내 이름 기억해?")
    draft.press("Enter")
    expect(page.locator(".message.assistant")).to_have_count(1)
    assert "하나" not in page.locator(".message.assistant").inner_text()
    page.reload()
    expect(page.locator(".message")).to_have_count(0)


def test_voice_transcript_can_be_edited_and_uses_text_context(page):
    open_simulator(page)
    state = page.locator("#state")
    draft = page.locator("#input")
    mic = page.locator("#mic")
    page.locator("#tts").uncheck()
    draft.fill("내가 좋아하는 과일은 배야")
    draft.press("Enter")
    expect(state).to_have_text("IDLE")
    expect(page.locator(".message.assistant")).to_have_count(1)

    button = mic.bounding_box()
    page.mouse.move(button["x"] + 8, button["y"] + 10)
    page.mouse.down()
    expect(state).to_have_text("LISTENING")
    page.evaluate("voiceFixture.transcript('내가 좋아', false)")
    expect(draft).to_have_value("내가 좋아")
    page.mouse.up()
    expect(state).to_have_text("TRANSCRIBING")
    assert page.evaluate("voiceFixture.released")
    # A final result can arrive without a subsequent end event.
    page.evaluate("voiceFixture.transcript('내가 좋아하는 과일', true)")
    expect(state).to_have_text("IDLE")
    expect(draft).to_have_value("내가 좋아하는 과일")
    assert page.locator(".message.user").count() == 1
    draft.fill("내가 좋아하는 과일을 기억해?")
    draft.press("Enter")
    expect(page.locator(".message.assistant")).to_have_count(2)
    expect(page.locator(".message.assistant").last).to_contain_text("좋아하는 과일은 배야")
    expect(state).to_have_text("IDLE")

    page.locator("#auto-send").check()
    page.locator("#language").select_option("en-US")
    mic.focus()
    page.keyboard.down("Space")
    expect(state).to_have_text("LISTENING")
    assert page.evaluate("voiceFixture.recognition.lang") == "en-US"
    page.keyboard.up("Space")
    expect(state).to_have_text("TRANSCRIBING")
    page.evaluate("voiceFixture.transcript('What did I ask?', true)")
    expect(state).to_have_text("GENERATING")
    expect(page.locator(".message.user").last).to_contain_text("What did I ask?")
    expect(page.locator(".message.assistant")).to_have_count(3)
    expect(state).to_have_text("IDLE")


def test_transcription_timeout_leaves_interim_text_editable_without_sending(page):
    page.clock.install()
    open_simulator(page)
    state = page.locator("#state")
    draft = page.locator("#input")
    page.locator("#tts").uncheck()
    page.locator("#auto-send").check()
    page.locator("#mic").focus()
    page.keyboard.down("Space")
    expect(state).to_have_text("LISTENING")
    page.evaluate("voiceFixture.transcript('인식 중인 문장', false)")
    # Chromium can signal speech/audio end without supplying final text or onend.
    page.evaluate("voiceFixture.recognition.onspeechend()")
    expect(state).to_have_text("TRANSCRIBING")
    page.keyboard.up("Space")
    page.clock.fast_forward(8100)
    expect(state).to_have_text("ERROR")
    expect(page.locator("#error")).to_contain_text("음성 인식 결과가 도착하지 않았어요")
    assert page.evaluate("voiceFixture.micAborted")
    expect(draft).to_have_value("인식 중인 문장")
    expect(draft).to_be_editable()
    expect(page.locator(".message")).to_have_count(0)

    draft.fill("고쳐서 보낸 문장")
    draft.press("Enter")
    expect(page.locator(".message.assistant")).to_contain_text("고쳐서 보낸 문장")
    expect(state).to_have_text("IDLE")


def test_install_and_use_on_device_recognition_after_browser_timeout(page):
    page.clock.install()
    open_simulator(page, DEVICE_SPEECH)
    status = page.locator("#recognition-status")
    mode = page.locator("#recognition-mode")
    state = page.locator("#state")
    mic = page.locator("#mic")
    expect(mode).to_have_text("인식 팩 설치")
    assert not page.evaluate("Boolean(voiceFixture.installedOptions)")

    mic.focus()
    page.keyboard.down("Space")
    expect(state).to_have_text("LISTENING")
    assert not page.evaluate("voiceFixture.recognition.processLocally")
    page.keyboard.up("Space")
    expect(state).to_have_text("TRANSCRIBING")
    page.clock.fast_forward(8100)
    expect(page.locator("#error")).to_contain_text("음성 인식 결과가 도착하지 않았어요")

    mode.click()
    expect(status).to_contain_text("설치하는 중")
    assert page.evaluate("voiceFixture.installedOptions") == {"langs": ["ko-KR"], "processLocally": True}
    page.evaluate("voiceFixture.finishInstall(false)")
    expect(mode).to_have_text("설치 다시 시도")
    mode.click()
    page.evaluate("voiceFixture.finishInstall(true)")
    expect(status).to_have_text("기기 내 음성 인식 사용 중")

    mic.focus()
    page.keyboard.down("Space")
    expect(state).to_have_text("LISTENING")
    assert page.evaluate("voiceFixture.recognition.processLocally")
    assert page.evaluate("voiceFixture.recognition.lang") == "ko-KR"
    page.keyboard.up("Space")
    page.evaluate("voiceFixture.transcript('기기에서 인식한 문장', true)")
    expect(page.locator("#input")).to_have_value("기기에서 인식한 문장")
    expect(state).to_have_text("IDLE")

    page.locator("#language").select_option("en-US")
    expect(status).to_contain_text("사용할 수 없어요")
    expect(mode).to_be_hidden()
    page.locator("#language").select_option("ko-KR")
    expect(status).to_have_text("기기 내 음성 인식 사용 중")
    mode.click()
    expect(status).to_have_text("Chrome 기본 음성 인식 사용 중")


def test_local_recording_is_used_only_for_korean(page):
    page.route("**/api/speech/status", lambda route: route.fulfill(json={"korean_ready": True}))
    page.route("**/api/speech/transcribe", lambda route: route.fulfill(json={"text": "한국어 받아쓰기"}))
    open_simulator(page, LOCAL_RECORDING)
    state = page.locator("#state")
    mic = page.locator("#mic")
    expect(page.locator("#local-korean-status")).to_be_visible()
    expect(page.locator("#recognition-options")).to_be_hidden()

    mic.focus()
    page.keyboard.down("Space")
    expect(page.locator("#activity")).to_have_text("마이크 입력을 듣는 중")
    with page.expect_request("**/api/speech/transcribe") as audio:
        page.keyboard.up("Space")
    assert audio.value.post_data_buffer == b"sample"
    assert audio.value.headers["content-type"].startswith("audio/webm")
    expect(page.locator("#input")).to_have_value("한국어 받아쓰기")
    expect(state).to_have_text("IDLE")
    assert page.evaluate("voiceFixture.releasedTracks") > 0

    page.locator("#language").select_option("en-US")
    expect(page.locator("#local-korean-status")).to_be_hidden()
    mic.focus()
    page.keyboard.down("Space")
    expect(state).to_have_text("LISTENING")
    assert page.evaluate("voiceFixture.recognition.lang") == "en-US"
    page.keyboard.up("Space")
    page.evaluate("voiceFixture.transcript('English stays in Chrome', true)")
    expect(page.locator("#input")).to_have_value("한국어 받아쓰기 English stays in Chrome")


def test_cancel_and_recover_from_request_and_microphone_errors(page):
    open_simulator(page)
    state = page.locator("#state")
    draft = page.locator("#input")
    page.locator("#tts").uncheck()

    held = []

    def hold(route):
        held.append(route)

    page.route("**/api/reply", hold)
    draft.fill("중지할 요청")
    draft.press("Enter")
    expect(state).to_have_text("GENERATING")
    with page.expect_event("requestfailed", predicate=lambda request: request.url.endswith("/api/reply")):
        page.locator("#stop").click()
    expect(draft).to_have_value("중지할 요청")
    expect(state).to_have_text("IDLE")
    expect(page.locator(".message")).to_have_count(0)
    assert len(held) == 1
    page.unroute("**/api/reply", hold)

    def fail(route):
        route.fulfill(status=504, json={"detail": "응답 시간이 초과됐어요."})

    page.route("**/api/reply", fail)
    draft.press("Enter")
    expect(state).to_have_text("ERROR")
    expect(page.locator("#error")).to_contain_text("시간이 초과")
    expect(draft).to_have_value("중지할 요청")
    page.unroute("**/api/reply", fail)

    page.locator("#mic").focus()
    page.keyboard.down("Space")
    expect(state).to_have_text("LISTENING")
    page.evaluate("voiceFixture.recognition.onerror({error:'not-allowed'})")
    page.keyboard.up("Space")
    expect(page.locator("#error")).to_contain_text("마이크 권한")
    expect(state).to_have_text("ERROR")
    draft.press("Enter")
    expect(page.locator(".message.assistant")).to_have_count(1)
    expect(state).to_have_text("IDLE")


def test_interrupt_playback_and_ignore_a_stale_audio_callback(page):
    open_simulator(page)
    state = page.locator("#state")
    draft = page.locator("#input")
    draft.fill("준비된 음성")
    draft.press("Enter")
    page.wait_for_function("() => voiceFixture.utterances.length === 1")
    page.evaluate("""() => {
      voiceFixture.oldStart = voiceFixture.utterances[0].onstart;
      voiceFixture.oldEnd = voiceFixture.utterances[0].onend;
      voiceFixture.oldStart();
    }""")
    expect(state).to_have_text("SPEAKING")
    page.locator("#stop").click()
    expect(state).to_have_text("IDLE")
    assert page.evaluate("voiceFixture.synthCancelled") == 1
    expect(page.locator(".message.assistant")).to_have_count(1)
    draft.fill("새 답변")
    draft.press("Enter")
    page.wait_for_function("() => voiceFixture.utterances.length === 2")
    page.evaluate("() => { voiceFixture.oldStart(); voiceFixture.oldEnd(); }")
    expect(state).to_have_text("GENERATING")
    page.evaluate("voiceFixture.utterances[1].onstart()")
    expect(state).to_have_text("SPEAKING")
    page.locator("#tts").uncheck()
    expect(state).to_have_text("IDLE")
    assert page.evaluate("voiceFixture.synthCancelled") == 2

    page.locator("#tts").check()
    draft.fill("음성 장치 오류")
    draft.press("Enter")
    page.wait_for_function("() => voiceFixture.utterances.length === 3")
    page.evaluate("voiceFixture.utterances[2].onerror()")
    expect(state).to_have_text("ERROR")
    expect(page.locator("#error")).to_contain_text("음성 재생에 실패")
    expect(page.locator(".message.assistant")).to_have_count(3)


def test_text_works_without_browser_voice(page):
    open_simulator(page, NO_SPEECH)
    expect(page.locator("#mic")).to_be_disabled()
    expect(page.locator("#tts")).to_be_disabled()
    expect(page.locator("#voice-picker")).to_be_hidden()
    expect(page.locator("#voice-notice")).to_contain_text("메시지를 입력")
    page.locator("#input").fill("텍스트로만 대화")
    page.locator("#send").click()
    expect(page.locator(".message.assistant")).to_contain_text("텍스트")
    expect(page.locator("#state")).to_have_text("IDLE")


def test_choose_and_preview_voice_and_use_it_for_replies(page):
    open_simulator(page)
    voice = page.locator("#voice")
    current = page.locator("#current-voice")
    state = page.locator("#state")
    expect(current).to_have_text("자동 선택 · Korean (ko-KR)")

    page.evaluate("() => { voiceFixture.voices = []; voiceFixture.updateVoices(); }")
    expect(current).to_contain_text("브라우저 기본 음성")
    page.evaluate("""() => {
      voiceFixture.voices.push({voiceURI: 'ko-alternate', lang: 'ko-KR', name: 'Alternate Korean'});
      voiceFixture.updateVoices();
    }""")
    voice.select_option("ko-alternate")
    expect(current).to_have_text("선택한 음성 · Alternate Korean (ko-KR)")

    page.locator("#tts").uncheck()
    page.locator("#voice-preview").click()
    expect(state).to_have_text("IDLE")
    expect(page.locator("#stop")).to_be_enabled()
    assert page.evaluate("voiceFixture.utterances[0].voice.voiceURI") == "ko-alternate"
    assert "스택찬" in page.evaluate("voiceFixture.utterances[0].text")
    page.evaluate("voiceFixture.utterances[0].onstart()")
    expect(state).to_have_text("SPEAKING")
    expect(current).to_have_text("재생 음성 · Alternate Korean (ko-KR)")
    page.locator("#stop").click()
    expect(state).to_have_text("IDLE")
    expect(page.locator(".message")).to_have_count(0)
    assert page.evaluate("voiceFixture.synthCancelled") == 1

    page.reload()
    expect(voice).to_have_value("ko-alternate")
    page.locator("#tts").check()
    page.locator("#input").fill("선택한 음성으로 말해 줘")
    page.locator("#send").click()
    page.wait_for_function("() => voiceFixture.utterances.length === 1")
    assert page.evaluate("voiceFixture.utterances[0].voice.voiceURI") == "ko-alternate"
    page.evaluate("voiceFixture.utterances[0].onend()")
    expect(page.locator("#voice-preview")).to_be_enabled()
    page.locator("#voice-preview").click()
    # Some engines finish a queued utterance without reporting that it started.
    page.evaluate("voiceFixture.utterances[1].onend()")
    expect(page.locator("#voice-preview")).to_be_enabled()
    expect(state).to_have_text("IDLE")
    expect(page.locator("#activity")).to_have_text("대화 대기 중")


def test_korean_and_english_replies_keep_separate_voice_choices(page):
    open_simulator(page)
    voice_language = page.locator("#voice-language")
    voice = page.locator("#voice")
    # Preserve the English voice picked before preferences were stored by language.
    page.evaluate("localStorage.setItem('stackchan-v2-voice', 'en-alternate')")
    page.reload()
    expect(voice).to_have_value("")
    expect(page.locator("#current-voice")).to_contain_text("Korean (ko-KR)")
    voice.select_option("ko-alternate")
    voice_language.select_option("en-US")
    expect(voice).to_have_value("en-alternate")

    replies = iter(["좋아요. StackChan 음성을 같이 들어봐요!", "Hello, 스택찬 here. Nice to meet you today!"])
    page.route("**/api/reply", lambda route: route.fulfill(json={"text": next(replies)}))
    for index, (expected_voice, locale) in enumerate([
        ("ko-alternate", "ko-KR"), ("en-alternate", "en-GB"),
    ]):
        page.locator("#input").fill("Next reply")
        page.locator("#send").click()
        page.wait_for_function(f"() => voiceFixture.utterances.length === {index + 1}")
        utterance = f"voiceFixture.utterances[{index}]"
        assert page.evaluate(f"{utterance}.voice.voiceURI") == expected_voice
        assert page.evaluate(f"{utterance}.lang") == locale
        page.evaluate(f"{utterance}.onend()")
        expect(page.locator("#state")).to_have_text("IDLE")
