"""Offline turn-taking. No browser, no microphone, no audio files."""

from pathlib import Path

import pytest

from v2.memory import summarize_older
from v2.turn import (
    ACTIVITIES,
    CUT_MARK,
    ECHO_LEVEL,
    ECHO_TAIL_MS,
    LISTEN_TIMEOUT_MS,
    MESSAGES,
    PHASES,
    TRANSCRIBE_TIMEOUT_MS,
    UNHEARD,
    heard_reply,
    initial_state,
    step,
)

ROOT = Path(__file__).resolve().parents[1]


def compact(state, effects):
    return {
        "phase": state["phase"], "ui": state["ui"], "activity": state["activity"], "turn": state["turn"],
        "retries": state["retries"], "tts": state["tts"], "started": state["started"],
        "spokenChars": state["spokenChars"], "planned": state["planned"], "committed": state["committed"],
        "draft": state["draft"], "baseDraft": state["baseDraft"], "pendingText": state["pendingText"],
        "autoSend": state["autoSend"], "voice": state["voice"], "error": state["error"], "note": state["note"],
        "deadline": state["deadline"], "echoUntil": state["echoUntil"], "since": state["since"],
        "effects": effects,
    }


def fold(events, state=None):
    state = initial_state(0) if state is None else state
    trace = []
    for item in events:
        state, effects = step(state, item["event"], item["time"])
        trace.append(compact(state, effects))
    return state, trace


def types(effects):
    return [effect["type"] for effect in effects]


# Shared with the browser parity check. Each event is applied in order.
SEQUENCES = [
    [{"time": 0, "event": {"type": "listen", "userTurn": True, "level": 1, "baseDraft": "기존", "autoSend": False, "voice": True}}],
    [
        {"time": 10, "event": {"type": "listen", "userTurn": True, "baseDraft": "", "autoSend": True, "voice": True}},
        {"time": 20, "event": {"type": "partial", "text": "안녕", "userTurn": True, "level": 1}},
        {"time": 30, "event": {"type": "release"}},
        {"time": 40, "event": {"type": "final", "text": "안녕 스택찬", "userTurn": True, "autoSend": True, "voice": True}},
        {"time": 50, "event": {"type": "reply", "text": "반가워 나는 스택찬이야", "turn": 1, "voice": True}},
        {"time": 60, "event": {"type": "tts_start", "turn": 1}},
        {"time": 70, "event": {"type": "tts_boundary", "charIndex": 3, "turn": 1}},
        {"time": 80, "event": {"type": "tts_end", "turn": 1}},
    ],
    [
        {"time": 10, "event": {"type": "submit", "text": "날씨", "voice": True}},
        {"time": 20, "event": {"type": "reply", "text": "오늘은 맑아", "turn": 1, "voice": True}},
        {"time": 30, "event": {"type": "tts_start", "turn": 1}},
        {"time": 40, "event": {"type": "tts_boundary", "charIndex": 4, "turn": 1}},
        {"time": 50, "event": {"type": "barge", "userTurn": True, "level": 0.95, "text": "잠깐"}},
        {"time": 60, "event": {"type": "partial", "text": "잠깐만", "userTurn": True, "level": 0.9}},
        {"time": 80, "event": {"type": "silence"}},
    ],
    [
        {"time": 0, "event": {"type": "submit", "text": "생각해", "voice": True}},
        {"time": 10, "event": {"type": "listen", "userTurn": True, "level": 1}},
        {"time": 20, "event": {"type": "reply", "text": "늦은 답", "turn": 1, "voice": True}},
    ],
    [
        {"time": 0, "event": {"type": "submit", "text": "말해", "voice": True}},
        {"time": 5, "event": {"type": "reply", "text": "긴 대답입니다", "turn": 1, "voice": True}},
        {"time": 6, "event": {"type": "tts_start", "turn": 1}},
        {"time": 7, "event": {"type": "partial", "text": "스피커", "level": 0.2}},
        {"time": 8, "event": {"type": "voice", "level": ECHO_LEVEL}},
    ],
    [
        {"time": 0, "event": {"type": "listen", "userTurn": True, "baseDraft": "", "autoSend": False}},
        {"time": 5, "event": {"type": "recognition_error", "code": "no-speech"}},
        {"time": 6, "event": {"type": "recognition_error", "code": "no-speech"}},
        {"time": 7, "event": {"type": "listen", "userTurn": True, "baseDraft": "", "autoSend": False}},
        {"time": 8, "event": {"type": "recognition_error", "code": "not-allowed"}},
    ],
    [
        {"time": 0, "event": {"type": "listen", "userTurn": True, "baseDraft": "", "autoSend": False}},
        {"time": 5, "event": {"type": "speech_end", "userTurn": True}},
        {"time": 5 + TRANSCRIBE_TIMEOUT_MS, "event": {"type": "tick"}},
    ],
    [
        {"time": 0, "event": {"type": "submit", "text": "오류", "voice": False}},
        {"time": 5, "event": {"type": "reply_error", "turn": 1, "message": "응답 시간이 초과됐어요."}},
    ],
    [
        {"time": 0, "event": {"type": "submit", "text": "중지", "voice": True}},
        {"time": 5, "event": {"type": "stop", "keepDraft": True}},
    ],
    [
        {"time": 0, "event": {"type": "submit", "text": "지워", "voice": True}},
        {"time": 5, "event": {"type": "reply", "text": "응", "turn": 1, "voice": True}},
        {"time": 6, "event": {"type": "tts_start", "turn": 1}},
        {"time": 7, "event": {"type": "clear"}},
    ],
]


def test_phases_cover_the_spoken_loop():
    assert PHASES == ("idle", "listening", "thinking", "speaking", "interrupted", "error")
    assert ACTIVITIES["interrupted"] == "listening"
    assert ACTIVITIES["speaking"] == "speaking"
    assert ECHO_LEVEL == 0.72
    assert LISTEN_TIMEOUT_MS == 45_000


def test_heard_reply_keeps_only_the_prefix_or_an_unheard_marker():
    assert heard_reply("오늘은 맑아", 0, False) == {"content": UNHEARD, "interrupted": True, "heard": ""}
    assert heard_reply("오늘은 맑아", 0, True)["content"] == UNHEARD
    assert heard_reply("오늘은 맑아", 3, True) == {
        "content": f"오늘은{CUT_MARK}", "interrupted": True, "heard": "오늘은",
    }
    full = heard_reply("오늘은 맑아", 6, True)
    assert full == {"content": "오늘은 맑아", "interrupted": False, "heard": "오늘은 맑아"}
    assert heard_reply("", 4, True)["content"] == UNHEARD


def test_every_phase_accepts_every_event_without_leaving_the_set():
    events = [
        {"type": "listen"}, {"type": "partial", "text": "가"}, {"type": "speech_end"}, {"type": "release"},
        {"type": "final", "text": "가"}, {"type": "recognition_error", "code": "network"},
        {"type": "submit", "text": "가"}, {"type": "reply", "text": "나", "turn": 99},
        {"type": "reply_error", "turn": 99, "message": "실패"}, {"type": "tts_start", "turn": 99},
        {"type": "tts_boundary", "charIndex": 1, "turn": 99}, {"type": "tts_end", "turn": 99},
        {"type": "tts_error", "turn": 99}, {"type": "barge"}, {"type": "voice", "level": 0.1},
        {"type": "silence"}, {"type": "stop"}, {"type": "tick"}, {"type": "unknown"},
    ]
    for phase in PHASES:
        state = initial_state(0)
        state["phase"] = phase
        state["ui"] = {
            "idle": "IDLE", "listening": "LISTENING", "thinking": "GENERATING",
            "speaking": "SPEAKING", "interrupted": "INTERRUPTED", "error": "ERROR",
        }[phase]
        if phase == "speaking":
            state["tts"] = "active"
            state["started"] = True
            state["planned"] = "말"
            state["committed"] = True
        for event in events:
            nxt, _effects = step(state, event, 10)
            assert nxt["phase"] in PHASES


def test_listen_transcribe_and_manual_final_stay_idle():
    state, trace = fold([
        {"time": 100, "event": {"type": "listen", "userTurn": True, "baseDraft": "앞", "autoSend": True, "voice": True}},
        {"time": 120, "event": {"type": "partial", "text": "뒤", "userTurn": True}},
        {"time": 140, "event": {"type": "release"}},
        {"time": 160, "event": {"type": "final", "text": "뒤", "userTurn": True, "autoSend": True, "voice": False}},
    ])
    assert trace[0]["phase"] == "listening" and trace[0]["ui"] == "LISTENING"
    assert trace[0]["effects"][1] == {"type": "listen"}
    assert trace[1]["effects"] == [{"type": "fill_draft", "text": "앞 뒤"}]
    assert trace[2]["ui"] == "TRANSCRIBING"
    assert types(trace[2]["effects"]) == ["await_transcript", "activity"]
    # A draft was already in the box, so auto-send does not fire.
    assert state["phase"] == "idle"
    assert types(trace[3]["effects"]) == ["fill_draft", "stop_listen", "end_listen"]
    assert "submit" not in types(trace[3]["effects"])


def test_auto_send_speaks_once_and_a_second_reply_cannot_overlap():
    state, trace = fold(SEQUENCES[1])
    speaks = [effect for item in trace for effect in item["effects"] if effect["type"] == "speak"]
    assert len(speaks) == 1
    assert speaks[0]["text"] == "반가워 나는 스택찬이야"
    assert trace[4]["phase"] == "thinking" and trace[4]["tts"] == "queued"
    assert trace[5]["phase"] == "speaking" and trace[5]["ui"] == "SPEAKING"
    assert trace[5]["activity"] == "speaking"
    assert trace[6]["spokenChars"] == 3
    assert state["phase"] == "idle" and state["tts"] == "off"
    again, effects = step(state, {"type": "reply", "text": "또", "turn": 1, "voice": True}, 90)
    assert types(effects) == ["discard_reply"]
    assert again["tts"] == "off"


def test_barge_in_cancels_speech_marks_the_prefix_and_drops_a_late_reply():
    state, trace = fold(SEQUENCES[2])
    barge = trace[4]
    assert barge["phase"] == "interrupted"
    assert barge["ui"] == "INTERRUPTED"
    assert barge["activity"] == "listening"
    assert types(barge["effects"])[:3] == ["cut", "mark_partial", "activity"]
    marked = next(effect for effect in barge["effects"] if effect["type"] == "mark_partial")
    assert marked["heard"] == "오늘은"
    assert marked["content"] == f"오늘은{CUT_MARK}"
    assert "맑아" not in marked["content"]
    assert marked["interrupted"] is True
    assert "speak" not in types(barge["effects"])
    assert state["phase"] == "error"
    assert MESSAGES["no-speech"] in state["error"]
    # The late reply from the interrupted turn is not spoken.
    thinking, late = fold(SEQUENCES[3])
    assert thinking["phase"] == "interrupted"
    assert types(late[1]["effects"]) == ["cut", "drop_unheard", "activity", "listen"]
    assert types(late[2]["effects"]) == ["discard_reply"]
    assert all(effect["type"] != "speak" for item in late for effect in item["effects"])


def test_stop_keeps_the_reply_and_echo_below_the_threshold_is_ignored():
    _state, stopped = fold(SEQUENCES[8])
    assert stopped[1]["phase"] == "idle"
    assert "mark_partial" not in types(stopped[1]["effects"])
    assert types(stopped[1]["effects"]) == ["restore_draft", "halt"]
    assert stopped[1]["effects"][0]["text"] == "중지"
    echo_state, echo = fold(SEQUENCES[4])
    assert echo[3]["phase"] == "speaking"
    assert echo[3]["effects"] == [{"type": "ignore", "reason": "echo"}]
    assert echo_state["phase"] == "interrupted"
    assert echo[4]["activity"] == "listening"


def test_echo_tail_ignores_a_weak_result_and_accepts_a_user_turn():
    state, _trace = fold(SEQUENCES[2][:5])
    assert state["phase"] == "interrupted"
    weak, effects = step(state, {"type": "partial", "text": "에코", "level": ECHO_LEVEL - 0.02}, state["since"] + 10)
    assert effects == [{"type": "ignore", "reason": "echo"}]
    assert weak["draft"] == "잠깐"
    heard, effects = step(state, {"type": "partial", "text": "진짜", "userTurn": True}, state["since"] + 10)
    assert heard["draft"] == "진짜"
    assert effects[0]["type"] == "fill_draft"
    after = state["echoUntil"] + 1
    assert after == state["since"] + ECHO_TAIL_MS + 1
    later, effects = step(state, {"type": "partial", "text": "이후", "level": 0.1}, after)
    assert later["draft"] == "이후"
    assert effects[0]["type"] == "fill_draft"


def test_timeouts_and_one_recognition_retry():
    _state, trace = fold(SEQUENCES[6])
    assert trace[1]["ui"] == "TRANSCRIBING"
    assert trace[2]["phase"] == "error"
    assert trace[2]["effects"][-1]["code"] == "transcribe-timeout"
    assert MESSAGES["transcribe-timeout"] in trace[2]["error"]
    state = initial_state(0)
    state, effects = step(state, {"type": "listen", "userTurn": True, "baseDraft": "", "autoSend": False}, 0)
    state, effects = step(state, {"type": "tick"}, LISTEN_TIMEOUT_MS - 1)
    assert effects == [{"type": "ignore", "reason": "tick"}]
    state, effects = step(state, {"type": "tick"}, LISTEN_TIMEOUT_MS)
    assert state["phase"] == "error"
    assert effects[-1]["code"] == "listen-timeout"
    retried, trace = fold(SEQUENCES[5])
    assert trace[1]["phase"] == "listening" and trace[1]["retries"] == 1
    assert trace[1]["note"] == "다시 듣는 중"
    assert types(trace[1]["effects"]) == ["retry_listen", "status"]
    assert trace[2]["phase"] == "error"
    assert MESSAGES["no-speech"] in trace[2]["error"]
    assert retried["phase"] == "error"
    assert MESSAGES["not-allowed"] in retried["error"]
    assert "다시" not in types(trace[3]["effects"]) or trace[3]["phase"] == "listening"


def test_playback_can_end_without_a_start_event():
    state, effects = step(initial_state(0), {"type": "submit", "text": "안녕", "voice": True}, 0)
    state, effects = step(state, {"type": "reply", "text": "반가워", "turn": state["turn"], "voice": True}, 5)
    assert state["tts"] == "queued" and state["phase"] == "thinking"
    state, effects = step(state, {"type": "tts_end", "turn": 1}, 6)
    assert state["phase"] == "idle" and state["tts"] == "off"
    assert effects == [{"type": "finish"}]


def test_reply_error_restores_the_draft_and_voice_off_does_not_speak():
    state, trace = fold(SEQUENCES[7])
    assert state["phase"] == "error"
    assert trace[1]["effects"][0] == {"type": "restore_draft", "text": "오류"}
    assert "시간이 초과" in state["error"]
    quiet, effects = step(initial_state(0), {"type": "submit", "text": "글", "voice": False}, 0)
    quiet, effects = step(quiet, {"type": "reply", "text": "답", "turn": quiet["turn"], "voice": False}, 5)
    assert quiet["phase"] == "idle"
    assert "speak" not in types(effects)


def test_clear_invalidates_the_turn_and_a_stale_start_is_ignored():
    state, trace = fold(SEQUENCES[9])
    assert state["phase"] == "idle"
    assert "clear" in types(trace[-1]["effects"])
    stale, effects = step(state, {"type": "tts_end", "turn": 1}, 20)
    assert effects == [{"type": "ignore", "reason": "stale_tts"}]
    assert stale["phase"] == "idle"


def test_no_sequence_speaks_over_itself():
    for events in SEQUENCES:
        state = initial_state(0)
        open_speech = False
        for item in events:
            state, effects = step(state, item["event"], item["time"])
            for effect in effects:
                if effect["type"] == "speak":
                    assert open_speech is False
                    open_speech = True
                if effect["type"] in {"cut", "halt", "fail", "finish", "tts_end"} or state["tts"] == "off":
                    if effect["type"] in {"cut", "halt", "fail", "finish"}:
                        open_speech = False
            if state["tts"] == "off":
                open_speech = False


def test_interrupted_summary_stays_inside_the_window_contract():
    heard = heard_reply("오늘은 맑다고 길게 말했어", 3, True)
    history = [
        {"role": "user", "content": "날씨"},
        {"role": "assistant", "content": heard["content"], "interrupted": True},
        {"role": "user", "content": "그리고"},
        {"role": "assistant", "content": "응"},
    ]
    summary = summarize_older(history)
    assert "스택찬(끊김)" in summary
    assert heard["heard"] in summary
    assert "길게 말했어" not in summary
    plain = [{"role": "user", "content": "이야기 1"}, {"role": "assistant", "content": "들음 1"}]
    assert summarize_older(plain) == "사용자: 이야기 1 / 스택찬: 들음 1"


def test_turn_sources_do_not_store_audio():
    for name in ("turn.py", "web/turn.js", "web/turn-session.js", "web/voice-mock.js"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "localStorage" not in text
        assert "sessionStorage" not in text
        assert "indexedDB" not in text
        assert "MediaRecorder" not in text
        assert "OPENAI_API_KEY" not in text


@pytest.mark.parametrize("event", [
    {"type": "listen"}, {"type": "submit", "text": ""}, {"type": "silence"}, {"type": "barge"}, {"type": "tick"},
])
def test_idle_ignores_events_that_are_not_a_new_turn(event):
    state, effects = step(initial_state(0), event, 0)
    if event["type"] == "listen":
        assert state["phase"] == "listening"
    else:
        assert state["phase"] == "idle"
        assert effects[0]["type"] == "ignore"
