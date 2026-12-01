"""Pure spoken turn-taking. No DOM, no audio, no files.

``step(state, event, time)`` returns the next state and a list of effects.
The browser applies those effects. The same rules are mirrored in
``v2/web/turn.js``.

History policy for barge-in (not for the Stop button):

* A reply that never started, or started without a boundary, is replaced with
  ``(끊김)``. The unspoken words are not kept, so they cannot enter the
  16-turn window or the older summary.
* A boundary index keeps only that prefix, plus ``…(끊김)`` when it is shorter
  than the plan. The index is the synthesizer's character offset, not a
  measured audio time.
* Stop leaves the full on-screen reply in place. Only a new user turn cuts it.
* The local ``interrupted`` flag is for the tab. The request still sends
  ``role`` and ``content`` only, so the persona summary window keeps working.

Echo policy:

* While the robot is speaking, and for a short tail after it stops, recognition
  results are ignored unless the event is an explicit user turn (the mic
  button or the mock barge control) or ``level`` is at least ``ECHO_LEVEL``.
* This is not acoustic echo cancellation. Chrome's Web Speech API does not
  report a microphone level. Live barge-in is the mic button. The mock injector
  is what supplies ``level``.
"""

from __future__ import annotations

PHASES = ("idle", "listening", "thinking", "speaking", "interrupted", "error")
UI = {
    "idle": "IDLE",
    "listening": "LISTENING",
    "thinking": "GENERATING",
    "speaking": "SPEAKING",
    "interrupted": "INTERRUPTED",
    "error": "ERROR",
}
ACTIVITIES = {
    "idle": "idle",
    "listening": "listening",
    "thinking": "thinking",
    "speaking": "speaking",
    "interrupted": "listening",
    "error": "idle",
}

LISTEN_TIMEOUT_MS = 45_000
TRANSCRIBE_TIMEOUT_MS = 8_000
THINK_TIMEOUT_MS = 45_000
TTS_START_TIMEOUT_MS = 7_000
ECHO_LEVEL = 0.72
ECHO_TAIL_MS = 400
MAX_RETRIES = 1
MAX_DRAFT = 4000
UNHEARD = "(끊김)"
CUT_MARK = "…(끊김)"
RETRYABLE = frozenset({"no-speech", "network"})
HEARD_EVENTS = frozenset({"partial", "final", "speech_end", "listen", "barge", "voice"})
DEADLINE_FIRST = frozenset({
    "final", "reply", "tts_start", "tts_end", "recognition_error", "reply_error", "tts_error",
})

MESSAGES = {
    "not-allowed": "브라우저에서 마이크 권한을 허용해 주세요.",
    "service-not-allowed": "브라우저 음성 인식 서비스를 사용할 수 없어요.",
    "audio-capture": "마이크를 찾을 수 없어요. Windows 입력 장치를 확인해 주세요.",
    "no-speech": "음성이 감지되지 않았어요. 버튼을 누른 채 다시 말해 주세요.",
    "network": "음성 인식에 연결하지 못했어요. 네트워크를 확인해 주세요.",
    "language-not-supported": "이 음성 언어를 브라우저에서 사용할 수 없어요.",
    "listen-timeout": "마이크 사용 시간이 초과됐어요. 버튼을 누른 채 다시 말해 주세요.",
    "transcribe-timeout": "음성 인식 결과가 도착하지 않았어요. 마이크 입력을 확인하고 다시 시도해 주세요.",
    "think-timeout": "응답 시간이 초과됐어요. 다시 보내 주세요.",
    "tts-start-timeout": "음성 재생이 시작되지 않았어요. 브라우저의 음성 설정을 확인해 주세요.",
    "tts-timeout": "음성 재생 시간이 초과됐어요.",
    "tts-error": "음성 재생에 실패했어요. Windows의 음성 설정을 확인해 주세요.",
    "recognition": "음성을 인식하지 못했어요. 다시 시도해 주세요.",
    "empty": "빈 답변이 도착했어요.",
    "reply": "대화를 계속할 수 없어요. 다시 시도해 주세요.",
}


def initial_state(time: int = 0) -> dict:
    return {
        "phase": "idle",
        "ui": "IDLE",
        "activity": "idle",
        "since": int(time),
        "deadline": None,
        "turn": 0,
        "retries": 0,
        "echoUntil": 0,
        "tts": "off",
        "started": False,
        "spokenChars": 0,
        "planned": "",
        "committed": False,
        "draft": "",
        "baseDraft": "",
        "pendingText": "",
        "autoSend": False,
        "voice": True,
        "error": "",
        "note": "",
    }


def heard_reply(planned: str, spoken_chars: int, started: bool) -> dict:
    """Transcript left after the user talks over the robot."""
    planned = planned or ""
    try:
        spoken = int(spoken_chars)
    except (TypeError, ValueError):
        spoken = 0
    if spoken < 0:
        spoken = 0
    if not started or spoken <= 0 or not planned:
        return {"content": UNHEARD, "interrupted": True, "heard": ""}
    if spoken >= len(planned):
        return {"content": planned, "interrupted": False, "heard": planned}
    prefix = planned[:spoken].strip()
    if not prefix:
        return {"content": UNHEARD, "interrupted": True, "heard": ""}
    return {"content": f"{prefix}{CUT_MARK}", "interrupted": True, "heard": prefix}


def merge(base: str, transcript: str) -> str:
    parts = [part for part in (str(base or "").rstrip(), str(transcript or "").strip()) if part]
    return " ".join(parts)[:MAX_DRAFT]


def step(state: dict, event: dict, time: int) -> tuple[dict, list[dict]]:
    if not isinstance(event, dict) or not isinstance(event.get("type"), str):
        return dict(state), [{"type": "ignore", "reason": "bad_event"}]
    current = dict(state)
    time = int(time)
    kind = event["type"]
    if kind == "clear":
        return _clear(current, time)
    if kind == "stop":
        return _stop(current, time, bool(event.get("keepDraft", True)))
    if _echo_rejected(current, event, time):
        return current, [{"type": "ignore", "reason": "echo"}]
    if kind == "barge" or _is_barge(current, event):
        if current["phase"] in {"speaking", "thinking"}:
            return _barge(current, event, time, listen=True)
        return current, [{"type": "ignore", "reason": "barge"}]
    if _deadline_hit(current, time) and kind not in DEADLINE_FIRST:
        return _timeout(current, time)
    if kind == "silence":
        if current["phase"] in {"listening", "interrupted"}:
            return _fail(current, time, MESSAGES["no-speech"], "no-speech")
        return current, [{"type": "ignore", "reason": "silence"}]
    handler = {
        "listen": _listen,
        "partial": _partial,
        "speech_end": _speech_end,
        "release": _release,
        "final": _final,
        "recognition_error": _recognition_error,
        "submit": _submit,
        "reply": _reply,
        "reply_error": _reply_error,
        "tts_start": _tts_start,
        "tts_boundary": _tts_boundary,
        "tts_end": _tts_end,
        "tts_error": _tts_error,
        "voice": _voice,
        "tick": _tick,
    }.get(kind)
    if handler is None:
        return current, [{"type": "ignore", "reason": "unknown"}]
    return handler(current, event, time)


def _accepted(event: dict) -> bool:
    if event.get("userTurn") is True:
        return True
    level = event.get("level")
    if isinstance(level, bool) or not isinstance(level, (int, float)):
        return False
    return float(level) >= ECHO_LEVEL


def _guarded(state: dict, time: int) -> bool:
    if state["phase"] == "speaking":
        return True
    return bool(state["echoUntil"]) and time < state["echoUntil"]


def _echo_rejected(state: dict, event: dict, time: int) -> bool:
    kind = event.get("type")
    if kind in {"release", "barge"}:
        return False
    if kind not in HEARD_EVENTS:
        return False
    if not _guarded(state, time):
        return False
    return not _accepted(event)


def _is_barge(state: dict, event: dict) -> bool:
    if state["phase"] not in {"speaking", "thinking"}:
        return False
    return event.get("type") in {"listen", "voice", "partial"} and _accepted(event)


def _deadline_hit(state: dict, time: int) -> bool:
    deadline = state.get("deadline")
    return isinstance(deadline, int) and not isinstance(deadline, bool) and time >= deadline


def _clear(state: dict, time: int) -> tuple[dict, list[dict]]:
    effects = []
    if state["phase"] != "idle" or state["tts"] != "off":
        effects.append({"type": "halt"})
    fresh = initial_state(time)
    fresh["turn"] = state["turn"] + 1
    effects.append({"type": "clear"})
    effects.append({"type": "restore_draft", "text": ""})
    return fresh, effects


def _stop(state: dict, time: int, keep_draft: bool) -> tuple[dict, list[dict]]:
    if state["phase"] == "idle" and state["tts"] == "off":
        return state, []
    effects = []
    if keep_draft and state["phase"] in {"listening", "interrupted"}:
        effects.append({"type": "restore_draft", "text": state["baseDraft"]})
    elif keep_draft and state["phase"] == "thinking" and not state["committed"]:
        effects.append({"type": "restore_draft", "text": state["pendingText"]})
    effects.append({"type": "halt"})
    state = _idle(state, time)
    state["turn"] += 1
    return state, effects


def _idle(state: dict, time: int) -> dict:
    turn = state["turn"]
    state.update(initial_state(time))
    state["turn"] = turn
    return state


def _fail(state: dict, time: int, message: str, code: str) -> tuple[dict, list[dict]]:
    effects = []
    visible = message
    if state["phase"] in {"listening", "interrupted"} and (state["draft"] or state["baseDraft"]):
        text = merge(state["baseDraft"], state["draft"])
        if text:
            effects.append({"type": "fill_draft", "text": text})
            if state["draft"]:
                visible = f"{message} 입력창에 남은 문장을 수정해서 보낼 수 있어요."
    if state["phase"] == "thinking" and not state["committed"] and state["pendingText"]:
        effects.append({"type": "restore_draft", "text": state["pendingText"]})
    effects.append({"type": "fail", "message": visible, "code": code})
    turn = state["turn"] + 1
    state.update(initial_state(time))
    state["phase"] = "error"
    state["ui"] = "ERROR"
    state["turn"] = turn
    state["error"] = visible
    return state, effects


def _timeout(state: dict, time: int) -> tuple[dict, list[dict]]:
    if state["ui"] == "TRANSCRIBING":
        return _fail(state, time, MESSAGES["transcribe-timeout"], "transcribe-timeout")
    if state["phase"] == "thinking" and state["tts"] == "queued":
        return _fail(state, time, MESSAGES["tts-start-timeout"], "tts-start-timeout")
    if state["phase"] == "thinking":
        return _fail(state, time, MESSAGES["think-timeout"], "think-timeout")
    if state["phase"] == "speaking":
        return _fail(state, time, MESSAGES["tts-timeout"], "tts-timeout")
    if state["phase"] in {"listening", "interrupted"}:
        return _fail(state, time, MESSAGES["listen-timeout"], "listen-timeout")
    return state, [{"type": "ignore", "reason": "timeout"}]


def _begin_listen(state: dict, event: dict, time: int) -> tuple[dict, list[dict]]:
    state["phase"] = "listening"
    state["ui"] = "LISTENING"
    state["activity"] = "listening"
    state["since"] = time
    state["deadline"] = time + LISTEN_TIMEOUT_MS
    state["retries"] = 0
    state["error"] = ""
    state["note"] = ""
    state["baseDraft"] = str(event.get("baseDraft") or "")
    state["draft"] = ""
    state["autoSend"] = bool(event.get("autoSend"))
    state["voice"] = bool(event.get("voice", True))
    state["echoUntil"] = 0
    return state, [{"type": "activity", "value": "listening"}, {"type": "listen"}]


def _begin_thinking(state: dict, time: int, text: str, voice: bool, effects: list[dict]) -> dict:
    state["turn"] += 1
    state["phase"] = "thinking"
    state["ui"] = "GENERATING"
    state["activity"] = "thinking"
    state["since"] = time
    state["deadline"] = time + THINK_TIMEOUT_MS
    state["pendingText"] = text
    state["planned"] = ""
    state["spokenChars"] = 0
    state["started"] = False
    state["committed"] = False
    state["tts"] = "off"
    state["error"] = ""
    state["note"] = ""
    state["draft"] = ""
    state["echoUntil"] = 0
    state["voice"] = bool(voice)
    effects.append({"type": "stop_listen"})
    effects.append({"type": "activity", "value": "thinking"})
    effects.append({"type": "submit", "text": text, "turn": state["turn"], "voice": bool(voice)})
    return state


def _barge(state: dict, event: dict, time: int, listen: bool) -> tuple[dict, list[dict]]:
    effects = [{"type": "cut", "ui": "INTERRUPTED"}]
    if state["committed"]:
        marked = heard_reply(state["planned"], state["spokenChars"], state["started"])
        effects.append({"type": "mark_partial", **marked, "turn": state["turn"]})
    else:
        effects.append({"type": "drop_unheard", "turn": state["turn"]})
    incoming = event.get("text") if isinstance(event.get("text"), str) else ""
    state["turn"] += 1
    state["phase"] = "interrupted"
    state["ui"] = "INTERRUPTED"
    state["activity"] = "listening"
    state["since"] = time
    state["deadline"] = time + LISTEN_TIMEOUT_MS
    state["echoUntil"] = time + ECHO_TAIL_MS
    state["tts"] = "off"
    state["started"] = False
    state["spokenChars"] = 0
    state["planned"] = ""
    state["committed"] = False
    state["pendingText"] = ""
    state["retries"] = 0
    state["error"] = ""
    state["note"] = ""
    state["baseDraft"] = ""
    state["draft"] = incoming.strip()
    state["autoSend"] = bool(event["autoSend"]) if "autoSend" in event else False
    state["voice"] = bool(event.get("voice", state["voice"]))
    effects.append({"type": "activity", "value": "listening"})
    if listen:
        effects.append({"type": "listen"})
    if state["draft"]:
        effects.append({"type": "fill_draft", "text": state["draft"]})
    return state, effects


def _arm_transcribe(state: dict, time: int) -> tuple[dict, list[dict]]:
    if state["ui"] == "TRANSCRIBING":
        return state, []
    state["ui"] = "TRANSCRIBING"
    state["activity"] = "thinking"
    state["since"] = time
    state["deadline"] = time + TRANSCRIBE_TIMEOUT_MS
    state["note"] = ""
    return state, [{"type": "await_transcript"}, {"type": "activity", "value": "thinking"}]


def _listen(state: dict, event: dict, time: int) -> tuple[dict, list[dict]]:
    if state["phase"] in {"listening", "interrupted"}:
        return state, [{"type": "ignore", "reason": "listening"}]
    if state["phase"] not in {"idle", "error"}:
        return state, [{"type": "ignore", "reason": "listen"}]
    return _begin_listen(state, event, time)


def _partial(state: dict, event: dict, time: int) -> tuple[dict, list[dict]]:
    del time
    if state["phase"] not in {"listening", "interrupted"}:
        return state, [{"type": "ignore", "reason": "partial"}]
    text = event.get("text") if isinstance(event.get("text"), str) else ""
    state["draft"] = text.strip()
    state["note"] = ""
    return state, [{"type": "fill_draft", "text": merge(state["baseDraft"], state["draft"])}]


def _speech_end(state: dict, event: dict, time: int) -> tuple[dict, list[dict]]:
    del event
    if state["phase"] not in {"listening", "interrupted"}:
        return state, [{"type": "ignore", "reason": "speech_end"}]
    return _arm_transcribe(state, time)


def _release(state: dict, event: dict, time: int) -> tuple[dict, list[dict]]:
    del event
    if state["phase"] not in {"listening", "interrupted"}:
        return state, [{"type": "ignore", "reason": "release"}]
    return _arm_transcribe(state, time)


def _final(state: dict, event: dict, time: int) -> tuple[dict, list[dict]]:
    if state["phase"] in {"speaking", "thinking"} and _accepted(event):
        state, effects = _barge(state, event, time, listen=False)
        text = merge("", event.get("text") or state["draft"])
        auto = bool(event["autoSend"]) if "autoSend" in event else False
        if auto and text.strip():
            return _begin_thinking(state, time, text.strip(), state["voice"], effects), effects
        if text:
            effects.append({"type": "fill_draft", "text": text})
        effects.append({"type": "halt"})
        state = _idle(state, time)
        state["turn"] += 1
        return state, effects
    if state["phase"] not in {"listening", "interrupted"}:
        return state, [{"type": "ignore", "reason": "final"}]
    supplied = event.get("text") if event.get("text") is not None else state["draft"]
    text = merge(state["baseDraft"], supplied)
    effects = []
    if text:
        effects.append({"type": "fill_draft", "text": text})
    auto = bool(event["autoSend"]) if "autoSend" in event else state["autoSend"]
    voice = bool(event["voice"]) if "voice" in event else state["voice"]
    if auto and not str(state["baseDraft"]).strip() and text.strip():
        return _begin_thinking(state, time, text.strip(), voice, effects), effects
    effects.append({"type": "stop_listen"})
    effects.append({"type": "end_listen"})
    return _idle(state, time), effects


def _recognition_error(state: dict, event: dict, time: int) -> tuple[dict, list[dict]]:
    if state["phase"] not in {"listening", "interrupted"}:
        return state, [{"type": "ignore", "reason": "recognition"}]
    code = str(event.get("code") or "recognition")
    message = event.get("message") or MESSAGES.get(code) or MESSAGES["recognition"]
    if code in RETRYABLE and state["retries"] < MAX_RETRIES:
        state["retries"] += 1
        state["since"] = time
        state["deadline"] = time + LISTEN_TIMEOUT_MS
        state["ui"] = "LISTENING" if state["phase"] == "listening" else "INTERRUPTED"
        state["note"] = "다시 듣는 중"
        state["error"] = ""
        return state, [{"type": "retry_listen"}, {"type": "status", "text": state["note"]}]
    return _fail(state, time, message, code)


def _submit(state: dict, event: dict, time: int) -> tuple[dict, list[dict]]:
    if state["phase"] not in {"idle", "error"}:
        return state, [{"type": "ignore", "reason": "busy"}]
    text = event.get("text") if isinstance(event.get("text"), str) else ""
    if not text.strip():
        return state, [{"type": "ignore", "reason": "empty"}]
    effects: list[dict] = []
    return _begin_thinking(state, time, text.strip(), bool(event.get("voice", True)), effects), effects


def _reply(state: dict, event: dict, time: int) -> tuple[dict, list[dict]]:
    turn = event.get("turn")
    if turn != state["turn"] or state["phase"] != "thinking" or state["tts"] != "off":
        return state, [{"type": "discard_reply", "turn": turn}]
    text = event.get("text")
    if not isinstance(text, str) or not text.strip():
        return _fail(state, time, MESSAGES["empty"], "empty")
    text = text.strip()
    state["planned"] = text
    state["committed"] = True
    state["spokenChars"] = 0
    state["started"] = False
    state["pendingText"] = ""
    voice = bool(event["voice"]) if "voice" in event else state["voice"]
    effects = [{"type": "commit_reply", "text": text, "turn": state["turn"]}]
    if voice:
        state["tts"] = "queued"
        state["deadline"] = time + TTS_START_TIMEOUT_MS
        effects.append({"type": "speak", "text": text, "turn": state["turn"]})
        return state, effects
    effects.append({"type": "finish"})
    state = _idle(state, time)
    state["turn"] += 1
    return state, effects


def _reply_error(state: dict, event: dict, time: int) -> tuple[dict, list[dict]]:
    if event.get("turn") != state["turn"] or state["phase"] != "thinking":
        return state, [{"type": "ignore", "reason": "stale_reply"}]
    message = event.get("message") or MESSAGES["reply"]
    return _fail(state, time, message, "reply")


def _tts_start(state: dict, event: dict, time: int) -> tuple[dict, list[dict]]:
    if event.get("turn") != state["turn"] or state["tts"] != "queued":
        return state, [{"type": "ignore", "reason": "stale_tts"}]
    state["phase"] = "speaking"
    state["ui"] = "SPEAKING"
    state["activity"] = "speaking"
    state["tts"] = "active"
    state["started"] = True
    state["since"] = time
    state["note"] = ""
    span = max(45_000, min(240_000, len(state["planned"]) * 250))
    state["deadline"] = time + span
    return state, [{"type": "activity", "value": "speaking"}]


def _tts_boundary(state: dict, event: dict, time: int) -> tuple[dict, list[dict]]:
    del time
    if state["phase"] != "speaking" or event.get("turn") != state["turn"] or state["tts"] != "active":
        return state, [{"type": "ignore", "reason": "stale_tts"}]
    raw = event.get("charIndex")
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return state, []
    index = int(raw)
    if index < 0:
        index = 0
    limit = len(state["planned"])
    if index > limit:
        index = limit
    if index > state["spokenChars"]:
        state["spokenChars"] = index
    return state, []


def _tts_end(state: dict, event: dict, time: int) -> tuple[dict, list[dict]]:
    # Some engines report the end without a start. The reply is already on screen.
    ended = state["tts"] == "active" and state["phase"] == "speaking"
    missed_start = state["tts"] == "queued" and state["phase"] == "thinking"
    if event.get("turn") != state["turn"] or not (ended or missed_start):
        return state, [{"type": "ignore", "reason": "stale_tts"}]
    state = _idle(state, time)
    state["turn"] += 1
    return state, [{"type": "finish"}]


def _tts_error(state: dict, event: dict, time: int) -> tuple[dict, list[dict]]:
    if event.get("turn") != state["turn"] or state["phase"] not in {"speaking", "thinking"}:
        return state, [{"type": "ignore", "reason": "stale_tts"}]
    return _fail(state, time, event.get("message") or MESSAGES["tts-error"], "tts-error")


def _voice(state: dict, event: dict, time: int) -> tuple[dict, list[dict]]:
    del event, time
    return state, [{"type": "ignore", "reason": "voice"}]


def _tick(state: dict, event: dict, time: int) -> tuple[dict, list[dict]]:
    del event
    if _deadline_hit(state, time):
        return _timeout(state, time)
    return state, [{"type": "ignore", "reason": "tick"}]
