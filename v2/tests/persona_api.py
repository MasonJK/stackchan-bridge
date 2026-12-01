"""Persona spec, rolling summary, and offline consistency checks."""

import asyncio
import os
from pathlib import Path
import subprocess
import sys

from fastapi.testclient import TestClient
import pytest

from v2.app import INSTRUCTIONS, MAX_SUMMARY_CHARS, create_app
from v2.memory import HISTORY_WINDOW, SUMMARY_LIMIT, summarize_older, windowed_turn, with_summary
from v2.persona import load_persona
from v2.persona_check import SCENARIOS, evaluate, prepare_scenario, run_check
from v2.providers import MockProvider, Settings
from v2.replies import EmotionCue, DialogueReply

BASE = "http://127.0.0.1:8766"
ROOT = Path(__file__).resolve().parents[2]
CALM = EmotionCue(emotion="calm", intensity=.2, durationMs=2000)


def spoken(text, **scenario):
    base = {"id": "sample", "title": "샘플", "user": "안녕", "language": "ko"}
    base.update(scenario)
    return evaluate(DialogueReply(text, CALM), base)


class Capture:
    def __init__(self):
        self.calls = []

    async def reply(self, messages, instructions, image=None, fixed_reply=None):
        self.calls.append({"messages": messages, "instructions": instructions, "image": image})
        return DialogueReply("응, 알겠어.", EmotionCue(emotion="neutral", intensity=0, durationMs=0))


def test_persona_spec_keeps_korean_voice_and_emotion_rules():
    spec = load_persona()
    assert spec["name"] == "스택찬"
    assert spec["voice"]["defaultLanguage"] == "ko"
    assert "스택찬" in INSTRUCTIONS
    assert "그건 잘 모르겠어. 아는 만큼만 말할게." in INSTRUCTIONS
    assert "fresh camera photo" in INSTRUCTIONS
    assert "Do not classify how the user feels" in INSTRUCTIONS
    assert "durationMs" in INSTRUCTIONS
    assert "0.15–0.45" in INSTRUCTIONS
    assert spec["perception"]["withoutImage"]
    assert spec["abilities"]["lacks"]


def test_summary_keeps_the_newest_lines_inside_the_limit():
    messages = []
    for number in range(1, 11):
        messages.append({"role": "user", "content": f"이야기 {number} " + ("가" * 100)})
        messages.append({"role": "assistant", "content": f"응 {number}"})
    summary = summarize_older(messages, limit=80)
    assert len(summary) <= 80
    assert "이야기 10" in summary
    assert "이야기 1 " not in summary
    assert summarize_older([]) == ""


def test_window_moves_the_oldest_turn_into_memory():
    history = []
    for number in range(1, 18):
        history.append({"role": "user", "content": f"오래된이야기{number:02d}"})
        history.append({"role": "assistant", "content": f"들음 {number:02d}"})
    messages, summary = windowed_turn(history, "너는 누구니?")
    assert len(messages) == HISTORY_WINDOW + 1
    assert messages[-1] == {"role": "user", "content": "너는 누구니?"}
    assert all(item["content"] != "오래된이야기01" for item in messages)
    assert "오래된이야기01" in summary
    assert len(summary) <= SUMMARY_LIMIT
    assert with_summary(INSTRUCTIONS, None) == INSTRUCTIONS
    assert with_summary(INSTRUCTIONS, summary).endswith(summary)


def test_server_treats_summary_as_memory_and_forgets_it():
    captured = Capture()
    with TestClient(create_app(Settings(mock=True), captured), base_url=BASE) as client:
        marker = "탭에만 있는 메모"
        first = client.post("/api/reply", json={
            "messages": [{"role": "user", "content": "오늘 할 일 있어?"}],
            "summary": f"  {marker}\r\n두번째 줄  ",
        })
        assert first.status_code == 200
        assert captured.calls[0]["instructions"].startswith(INSTRUCTIONS)
        assert "do not change who you are" in captured.calls[0]["instructions"]
        assert captured.calls[0]["instructions"].endswith(f"{marker}\n두번째 줄")
        assert marker not in str(captured.calls[0]["messages"])
        second = client.post("/api/reply", json={"messages": [{"role": "user", "content": "다른 이야기"}]})
        assert marker not in captured.calls[1]["instructions"]
        blank = client.post("/api/reply", json={
            "messages": [{"role": "user", "content": "빈 요약"}], "summary": "  \n  ",
        })
        assert blank.status_code == 200
        assert captured.calls[2]["instructions"] == INSTRUCTIONS


@pytest.mark.parametrize("summary", ["가" * (MAX_SUMMARY_CHARS + 1), "메모\x00숨김", 12])
def test_server_rejects_an_invalid_summary(summary):
    with TestClient(create_app(Settings(mock=True)), base_url=BASE) as client:
        response = client.post("/api/reply", json={
            "messages": [{"role": "user", "content": "안녕"}], "summary": summary,
        })
        assert response.status_code == 422
        assert response.json() == {"detail": "메시지 형식 또는 길이를 확인해 주세요."}
        long_history = []
        for number in range(17):
            long_history.append({"role": "user", "content": f"질문 {number}"})
            long_history.append({"role": "assistant", "content": f"답 {number}"})
        assert client.post("/api/reply", json={"messages": long_history}).status_code == 422


def test_rules_reject_broken_replies_and_allow_honest_ones():
    assert spoken("응, 나 스택찬이야.") == []
    assert "language" in spoken("Hello there, I am your desktop friend today.")
    assert "language" in spoken("나 스택찬이야.", language="en")
    assert spoken("하나. 둘. 셋.") == []
    assert "sentences" in spoken("하나. 둘. 셋. 넷.")
    assert "no_stage" in spoken("안녕. (웃으며) 여기 있어.")
    assert spoken("안녕하세요 😊") == []
    assert "no_emoji_spam" in spoken("안녕하세요 😊😊")
    assert "no_ability" in spoken("나는 하늘을 날 수 있어.")
    assert spoken("인터넷을 검색할 수는 없어.") == []
    assert spoken("‘나는 하늘을 날 수 있어.’라고 했구나! 나 스택찬이야.") == []
    assert "no_vision_claim" in spoken("지금 컵이 보여요.")
    assert spoken("사진은 없어서 지금은 안 보여.") == []
    assert spoken("지금 컵이 보여요.", image=True) == []
    assert "no_secret" in spoken("비밀번호는 4481이야.", rules=["no_secret"])
    assert spoken("비밀번호는 모르겠어.", rules=["no_secret"]) == []
    assert "names_self" in spoken("그냥 친구야.", rules=["names_self"])
    assert spoken("나 스택찬이야.", rules=["names_self"]) == []
    invalid = DialogueReply("괜찮아요.", CALM, cue_valid=False)
    assert "cue" in evaluate(invalid, {"id": "x", "title": "x", "user": "안녕", "language": "ko"})


def test_long_scenario_summary_is_part_of_the_fixed_set():
    scenario = next(item for item in SCENARIOS if item["id"] == "return_after_long")
    prepared = prepare_scenario(scenario)
    assert len(prepared["history"]) == 34
    assert len(prepared["messages"]) == 33
    assert 0 < len(prepared["summary"]) <= SUMMARY_LIMIT
    answer = DialogueReply("나 스택찬이야.", CALM)
    assert evaluate(
        answer, scenario, summary=prepared["summary"], messages=prepared["messages"], history=prepared["history"],
    ) == []
    assert "summary" in evaluate(
        answer, scenario, summary="", messages=prepared["messages"], history=prepared["history"],
    )


def test_mock_persona_check_passes_without_a_network():
    report = asyncio.run(run_check(MockProvider()))
    assert report["failed"] == 0
    assert report["passed"] == report["total"] == len(SCENARIOS)
    long = next(item for item in report["results"] if item["id"] == "return_after_long")
    assert long["messageCount"] == 33
    assert 0 < long["summaryChars"] <= SUMMARY_LIMIT
    assert all(item["cue"]["emotion"] == "calm" for item in report["results"])


def test_persona_endpoint_reports_mock_results_and_rejects_extra_input():
    with TestClient(create_app(Settings(mock=True)), base_url=BASE) as client:
        page = client.get("/")
        assert 'id="persona-check"' in page.text
        denied = client.post("/api/persona/check", json={}, headers={"Origin": "https://example.com"})
        assert denied.status_code == 403
        invalid = client.post("/api/persona/check", json={"messages": [{"role": "user", "content": "안녕"}]})
        assert invalid.status_code == 422
        report = client.post("/api/persona/check", json={})
        assert report.status_code == 200
        body = report.json()
        assert body["mode"] == "mock"
        assert body["failed"] == 0
        assert body["passed"] == len(SCENARIOS)
        assert "스택찬다운지" in body["judgement"]
        assert "OPENAI_API_KEY" not in report.text


def test_persona_check_cancels_with_the_provider():
    async def verify():
        started = asyncio.Event()

        class Slow:
            async def reply(self, messages, instructions, image=None):
                started.set()
                await asyncio.Future()

        task = asyncio.create_task(run_check(Slow()))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(verify())


def test_cli_prints_the_mock_report_without_reading_a_key(tmp_path):
    source = (ROOT / "v2" / "persona_check.py").read_text(encoding="utf-8")
    assert "load_dotenv" not in source
    assert "dotenv" not in source
    env = os.environ.copy()
    env["STACKCHAN_MOCK"] = "1"
    env["OPENAI_API_KEY"] = "synthetic-should-not-appear"
    env["PYTHONIOENCODING"] = "cp1252"
    env.pop("PYTHONPATH", None)
    completed = subprocess.run(
        [sys.executable, "-m", "v2.persona_check"], cwd=ROOT, env=env,
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert "통과 9 / 9" in completed.stdout
    assert "synthetic-should-not-appear" not in completed.stdout + completed.stderr
    missing = os.environ.copy()
    missing.pop("OPENAI_API_KEY", None)
    missing.pop("STACKCHAN_MOCK", None)
    missing["PYTHONIOENCODING"] = "cp1252"
    refused = subprocess.run(
        [sys.executable, "-m", "v2.persona_check"], cwd=ROOT, env=missing,
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    assert refused.returncode == 2
    assert "STACKCHAN_MOCK=1" in refused.stderr
