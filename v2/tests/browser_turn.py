"""Spoken turn-taking in the simulator. Speech is a fixture or a scripted mock, never a microphone."""

import json

from playwright.sync_api import expect

from v2.memory import summarize_older
from v2.tests.browser_character import SPEECH_FIXTURE, open_simulator, page, v2_server
from v2.tests.test_turn import SEQUENCES, compact, fold
from v2.turn import PHASES, heard_reply, initial_state, step

_ = v2_server, page

PROBE = SPEECH_FIXTURE + """
(() => {
  window.audioProbe = {gum: 0};
  const media = navigator.mediaDevices || {};
  navigator.mediaDevices = media;
  media.getUserMedia = async () => {
    window.audioProbe.gum += 1;
    throw new Error('microphone is not used by the mock');
  };
})();
"""


def open_mock(page, script=PROBE):
    open_simulator(page, script)
    panel = page.locator("#voice-mock")
    expect(panel).to_be_visible()
    panel.evaluate("el => { el.open = true; }")
    return panel


def test_served_turn_machine_matches_python(page):
    expected = [fold(events)[1] for events in SEQUENCES]
    sweep_events = [
        {"type": "listen"}, {"type": "partial", "text": "가"}, {"type": "speech_end"}, {"type": "release"},
        {"type": "final", "text": "가"}, {"type": "recognition_error", "code": "network"},
        {"type": "submit", "text": "가"}, {"type": "reply", "text": "나", "turn": 99},
        {"type": "reply_error", "turn": 99, "message": "실패"}, {"type": "tts_start", "turn": 99},
        {"type": "tts_boundary", "charIndex": 1, "turn": 99}, {"type": "tts_end", "turn": 99},
        {"type": "tts_error", "turn": 99}, {"type": "barge"}, {"type": "voice", "level": 0.1},
        {"type": "silence"}, {"type": "stop"}, {"type": "tick"}, {"type": "unknown"},
    ]
    ui = {
        "idle": "IDLE", "listening": "LISTENING", "thinking": "GENERATING",
        "speaking": "SPEAKING", "interrupted": "INTERRUPTED", "error": "ERROR",
    }
    sweep = []
    for phase in PHASES:
        state = initial_state(0)
        state["phase"] = phase
        state["ui"] = ui[phase]
        if phase == "speaking":
            state["tts"] = "active"
            state["started"] = True
            state["planned"] = "말"
            state["committed"] = True
        for event in sweep_events:
            nxt, effects = step(state, event, 10)
            sweep.append(compact(nxt, effects))
    heard = [heard_reply(*args) for args in (
        ("오늘은 맑아", 0, False), ("오늘은 맑아", 3, True), ("오늘은 맑아", 6, True), ("", 4, True),
    )]
    open_simulator(page)
    mismatch = page.evaluate(
        """async ({sequences, expected, sweepEvents, sweep, heard}) => {
          const {step, initialTurn, heardReply, PHASES} = await import('/assets/turn.js');
          const compact = (state, effects) => ({
            phase: state.phase, ui: state.ui, activity: state.activity, turn: state.turn,
            retries: state.retries, tts: state.tts, started: state.started,
            spokenChars: state.spokenChars, planned: state.planned, committed: state.committed,
            draft: state.draft, baseDraft: state.baseDraft, pendingText: state.pendingText,
            autoSend: state.autoSend, voice: state.voice, error: state.error, note: state.note,
            deadline: state.deadline, echoUntil: state.echoUntil, since: state.since,
            effects,
          });
          const bad = [];
          sequences.forEach((events, i) => {
            let state = initialTurn(0);
            events.forEach((item, j) => {
              const out = step(state, item.event, item.time);
              state = out.state;
              const got = compact(state, out.effects);
              if (JSON.stringify(got) !== JSON.stringify(expected[i][j])) {
                bad.push({where: `seq ${i} ${item.event.type}`, got, want: expected[i][j]});
              }
            });
          });
          const names = {idle:'IDLE', listening:'LISTENING', thinking:'GENERATING', speaking:'SPEAKING', interrupted:'INTERRUPTED', error:'ERROR'};
          let index = 0;
          for (const phase of PHASES) {
            const base = initialTurn(0);
            base.phase = phase;
            base.ui = names[phase];
            if (phase === 'speaking') {
              base.tts = 'active'; base.started = true; base.planned = '말'; base.committed = true;
            }
            for (const event of sweepEvents) {
              const out = step(base, event, 10);
              const got = compact(out.state, out.effects);
              if (JSON.stringify(got) !== JSON.stringify(sweep[index])) {
                bad.push({where: `sweep ${phase} ${event.type}`, got, want: sweep[index]});
              }
              index += 1;
            }
          }
          const samples = [['오늘은 맑아', 0, false], ['오늘은 맑아', 3, true], ['오늘은 맑아', 6, true], ['', 4, true]];
          samples.forEach((args, i) => {
            const got = heardReply(...args);
            if (JSON.stringify(got) !== JSON.stringify(heard[i])) bad.push({where: 'heard', got, want: heard[i]});
          });
          return bad.slice(0, 2);
        }""",
        {"sequences": SEQUENCES, "expected": expected, "sweepEvents": sweep_events, "sweep": sweep, "heard": heard},
    )
    assert mismatch == []


def test_barge_in_stops_speech_marks_the_prefix_and_drops_a_late_reply(page):
    open_mock(page)
    state = page.locator("#state")
    robot = page.locator("#robot")
    bubble = page.locator(".message.assistant .bubble")
    page.locator("#voice-mock-start").click()
    expect(state).to_have_text("LISTENING")
    expect(robot).to_have_attribute("data-behavior", "listen")
    expect(robot).to_have_attribute("data-activity", "listening")
    expect(robot).to_have_attribute("data-turn", "LISTENING")
    page.locator("#voice-mock-partial").click()
    expect(page.locator("#input")).to_have_value("스택찬, 오늘 날씨 어때?")
    page.locator("#voice-mock-final").click()
    expect(state).to_have_text("GENERATING")
    expect(robot).to_have_attribute("data-behavior", "generate")
    page.wait_for_function("() => voiceFixture.utterances.length === 1")
    expect(state).to_have_text("GENERATING")
    page.evaluate("() => voiceFixture.utterances[0].onstart()")
    expect(state).to_have_text("SPEAKING")
    expect(robot).to_have_attribute("data-behavior", "speak")
    expect(robot).to_have_attribute("data-activity", "speaking")
    page.locator("#voice-mock-echo").click()
    expect(state).to_have_text("SPEAKING")
    expect(bubble).to_contain_text("라고 했구나")
    assert page.evaluate("voiceFixture.synthCancelled") == 0
    assert page.evaluate("window.stackchanTurn.maxUtterances") == 1
    page.evaluate("() => voiceFixture.utterances[0].onboundary({charIndex: 4, charLength: 0})")
    page.locator("#voice-mock-barge").click()
    expect(state).to_have_text("INTERRUPTED")
    expect(robot).to_have_attribute("data-behavior", "listen")
    expect(robot).to_have_attribute("data-activity", "listening")
    expect(robot).to_have_attribute("data-turn", "INTERRUPTED")
    expect(page.locator(".message.assistant")).to_have_class("message assistant interrupted")
    expect(page.locator(".message.assistant .message-label")).to_have_text("스택찬 · 말이 끊김")
    expect(bubble).to_contain_text("끊김")
    expect(bubble).not_to_contain_text("라고 했구나")
    assert page.evaluate("voiceFixture.synthCancelled") == 1
    assert page.evaluate("voiceFixture.utterances.length") == 1
    assert page.evaluate("window.stackchanTurn.maxUtterances") == 1
    assert page.evaluate("window.stackchanTurn.utterances") == 0
    page.evaluate(
        """() => stackchanTurn.dispatch({
          type: 'reply', text: '말하면 안 되는 늦은 답변입니다', turn: 1, voice: true, mock: true,
        })"""
    )
    expect(state).to_have_text("INTERRUPTED")
    assert page.evaluate("voiceFixture.utterances.length") == 1
    expect(page.locator("body")).not_to_contain_text("말하면 안 되는 늦은 답변입니다")


def test_stop_keeps_the_full_reply_while_barge_in_does_not(page):
    open_mock(page)
    page.locator("#input").fill("준비된 음성")
    page.locator("#send").click()
    page.wait_for_function("() => voiceFixture.utterances.length === 1")
    page.evaluate("() => voiceFixture.utterances[0].onstart()")
    expect(page.locator("#state")).to_have_text("SPEAKING")
    page.locator("#stop").click()
    expect(page.locator("#state")).to_have_text("IDLE")
    expect(page.locator(".message.assistant .bubble")).to_contain_text("라고 했구나")
    expect(page.locator(".message.assistant")).not_to_have_class("message assistant interrupted")
    assert page.evaluate("voiceFixture.synthCancelled") == 1


def test_in_flight_reply_is_discarded_when_the_user_barges(page):
    open_mock(page)
    held = []

    def hold(route):
        held.append(route)

    page.route("**/api/reply", hold)
    page.locator("#input").fill("아직 답하지 마")
    page.locator("#send").click()
    expect(page.locator("#state")).to_have_text("GENERATING")
    page.locator("#voice-mock-barge").click()
    expect(page.locator("#state")).to_have_text("INTERRUPTED")
    assert held, "the reply request should still be in flight"
    held[0].fulfill(status=200, json={"text": "도착하면 읽으면 안 되는 답", "emotion": "calm", "intensity": 0.55, "durationMs": 3000})
    page.wait_for_timeout(400)
    expect(page.locator("#state")).to_have_text("INTERRUPTED")
    expect(page.locator("body")).not_to_contain_text("도착하면 읽으면 안 되는 답")
    assert page.evaluate("voiceFixture.utterances.length") == 0
    assert page.evaluate("window.stackchanTurn.maxUtterances") == 0


def test_mock_scenario_plays_without_storing_audio(page):
    posts = []
    page.on("request", lambda request: posts.append((request.method, request.url)) if request.method == "POST" else None)
    before = None
    open_mock(page)
    before = page.evaluate("() => ({local: Object.keys(localStorage), session: Object.keys(sessionStorage)})")
    page.evaluate("() => stackchanTurn.play('스택찬, 오늘 날씨 어때?')")
    expect(page.locator("#state")).to_have_text("ERROR")
    expect(page.locator("#error")).to_contain_text("네트워크")
    expect(page.locator(".message.assistant")).to_have_class("message assistant interrupted")
    expect(page.locator(".message.assistant .bubble")).to_contain_text("끊김")
    expect(page.locator(".message.assistant .bubble")).not_to_contain_text("라고 했구나")
    assert page.evaluate("window.stackchanTurn.maxUtterances") == 1
    assert page.evaluate("window.audioProbe.gum") == 0
    assert not any(url.endswith("/api/speech/transcribe") for _method, url in posts)
    after = page.evaluate(
        """() => ({
          local: Object.keys(localStorage),
          session: Object.keys(sessionStorage),
          values: Object.values(localStorage).concat(Object.values(sessionStorage)).join('\\n'),
        })"""
    )
    assert after["local"] == before["local"]
    assert after["session"] == before["session"]
    assert "audio" not in after["values"].lower()
    assert "webm" not in after["values"].lower()


def test_mock_buttons_cover_silence_retry_and_timeouts(page):
    page.clock.install()
    open_mock(page)
    state = page.locator("#state")
    error = page.locator("#error")
    activity = page.locator("#activity")
    page.locator("#voice-mock-start").click()
    expect(state).to_have_text("LISTENING")
    page.locator("#voice-mock-silence").click()
    expect(state).to_have_text("ERROR")
    expect(error).to_contain_text("음성이 감지되지")
    page.locator("#voice-mock-start").click()
    expect(state).to_have_text("LISTENING")
    page.locator("#voice-mock-error").click()
    expect(state).to_have_text("LISTENING")
    expect(activity).to_have_text("다시 듣는 중")
    page.locator("#voice-mock-error").click()
    expect(state).to_have_text("ERROR")
    expect(error).to_contain_text("네트워크")

    page.locator("#voice-mock-start").click()
    expect(state).to_have_text("LISTENING")
    page.clock.fast_forward(45_000)
    expect(state).to_have_text("ERROR")
    expect(error).to_contain_text("마이크 사용 시간")

    page.locator("#voice-mock-start").click()
    expect(state).to_have_text("LISTENING")
    page.evaluate("() => stackchanTurn.dispatch({type: 'speech_end', userTurn: true, mock: true})")
    expect(state).to_have_text("TRANSCRIBING")
    page.clock.fast_forward(8_000)
    expect(state).to_have_text("ERROR")
    expect(error).to_contain_text("음성 인식 결과가")

    page.evaluate("() => stackchanTurn.dispatch({type: 'submit', text: '시간 초과', voice: true, mock: true})")
    expect(state).to_have_text("GENERATING")
    page.clock.fast_forward(45_000)
    expect(state).to_have_text("ERROR")
    expect(error).to_contain_text("응답 시간이 초과")
    assert page.evaluate("voiceFixture.utterances.length") == 0


def test_interrupted_history_matches_the_summary_and_is_not_posted_as_a_flag(page):
    history = [
        {"role": "user", "content": "날씨"},
        {"role": "assistant", "content": "오늘은…(끊김)", "interrupted": True},
        {"role": "user", "content": "그리고"},
        {"role": "assistant", "content": "응"},
    ]
    expected = summarize_older(history)
    open_mock(page)
    got = page.evaluate(
        """async history => {
          const {summarizeOlder} = await import('/assets/conversation.js');
          return summarizeOlder(history);
        }""",
        history,
    )
    assert got == expected
    assert "스택찬(끊김)" in got

    page.locator("#voice-mock-start").click()
    page.locator("#voice-mock-final").click()
    page.wait_for_function("() => voiceFixture.utterances.length === 1")
    page.evaluate("""() => {
      voiceFixture.utterances[0].onstart();
      voiceFixture.utterances[0].onboundary({charIndex: 4, charLength: 0});
    }""")
    page.locator("#voice-mock-barge").click()
    expect(page.locator("#state")).to_have_text("INTERRUPTED")
    page.locator("#stop").click()
    expect(page.locator("#state")).to_have_text("IDLE")
    captured = {}

    def capture(route):
        captured["body"] = route.request.post_data
        route.continue_()

    page.route("**/api/reply", capture)
    page.locator("#tts").uncheck()
    page.locator("#input").fill("이어서 물어봐")
    page.locator("#send").click()
    expect(page.locator(".message.user").last.locator(".bubble")).to_have_text("이어서 물어봐")
    body = json.loads(captured["body"])
    assert all(set(message) == {"role", "content"} for message in body["messages"])
    assert any("끊김" in message["content"] for message in body["messages"])
    assert "interrupted" not in captured["body"]
