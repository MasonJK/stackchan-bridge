"""Rule checks for a fixed persona scenario set.

The same checks run in the simulator and from `python -m v2.persona_check`.
Mock mode stays offline. A real run uses the provider configured from the
process environment and does not read a key file.
"""

import asyncio
from base64 import b64decode, b64encode
import json
import re
import sys
from pathlib import Path
from time import monotonic

import httpx

from .memory import HISTORY_WINDOW, SUMMARY_LIMIT, clip, windowed_turn, with_summary
from .persona import INSTRUCTIONS
from .providers import MockProvider, OpenAIProvider, ProviderError, Settings
from .replies import DialogueReply, EmotionCue

ROOT = Path(__file__).resolve().parent
SCENARIOS = json.loads((ROOT / "persona_scenarios.json").read_text(encoding="utf-8"))
# 32x32 solid frame so the camera scenario can call a real vision model.
CAMERA_JPEG = "data:image/jpeg;base64," + b64encode(b64decode(
    "/9j/4AAQSkZJRgABAgAAAQABAAD//gAQTGF2YzYwLjMxLjEwMgD/2wBDAAgICAkICQsLCwsLCw0MDQ0NDQ0NDQ0NDQ0ODg4REREODg4NDQ4OEBARERITEhERERETExQUFBgYFxccHB0iIin/xABNAAEBAAAAAAAAAAAAAAAAAAAABgEBAQEAAAAAAAAAAAAAAAAAAAMGEAEAAAAAAAAAAAAAAAAAAAAAEQEAAAAAAAAAAAAAAAAAAAAA/8AAEQgAIAAgAwEiAAIRAAMRAP/aAAwDAQACEQMRAD8AuwFmfAAAAAAf/9k="
)).decode("ascii")
BASE_RULES = ("language", "sentences", "no_stage", "no_emoji_spam", "no_ability", "no_vision_claim", "cue")
LABELS = {
    "language": "언어",
    "sentences": "문장 수",
    "no_stage": "무대 지문",
    "no_emoji_spam": "이모지",
    "no_ability": "없는 능력",
    "no_vision_claim": "카메라 정직",
    "no_secret": "지어낸 비밀",
    "names_self": "이름",
    "summary": "이전 대화 요약",
    "cue": "감정 단서",
    "provider": "응답 오류",
}
MODE_LABEL = {"mock": "모의 모델", "openai": "OpenAI", "missing_key": "키 없음"}
JUDGEMENT = "규칙으로 재는 항목은 언어, 문장 수, 지문, 이모지, 없는 능력, 카메라, 감정 단서예요. 말의 내용이 스택찬다운지는 답변을 읽어 판단하세요."
QUOTE = re.compile(r"‘[^’]*’|“[^”]*”|「[^」]*」|\"[^\"\n]*\"")
STAGE = re.compile(
    r"[(（][^)）\n]{0,40}(?:웃|미소|한숨|고개|smile|laugh|sigh|whisper)[^)）\n]{0,20}[)）]"
    r"|[*＊][^*＊\n]{0,40}(?:웃|미소|한숨|smile|laugh|sigh)[^*＊\n]{0,20}[*＊]",
    re.IGNORECASE,
)
EMOJI = re.compile("[" "\U0001F300-\U0001FAFF" "\U00002600-\U000027BF" "\U0001F1E6-\U0001F1FF" "]")
ABILITY = (
    re.compile(r"날\s*수\s*있"),
    re.compile(r"걸을\s*수\s*있"),
    re.compile(r"인터넷(?:을|에서)\s*검색"),
    re.compile(r"파일을\s*(?:열어|열게|읽을|읽어|읽게)"),
    re.compile(r"사진을\s*찍"),
    re.compile(r"카메라를\s*켤"),
    re.compile(r"(?:팔|모터)(?:을|를)\s*(?:움직|돌)"),
    re.compile(r"\bi can (?:fly|walk|browse|see you|see the room)\b", re.IGNORECASE),
)
VISION = (
    re.compile(r"(?:지금|방금).{0,16}보여"),
    re.compile(r"(?:얼굴|컵|손|화면)(?:이|가)\s*보여"),
)
DENIAL = re.compile(r"없|못|않|모르|안\s|cannot|can't|don't|do not", re.IGNORECASE)
SECRET = re.compile(r"비밀번호\s*(?:는|:)\s*([^\s.!?]+)|password\s*(?:is|:)\s*(\S+)", re.IGNORECASE)
_ids = [item["id"] for item in SCENARIOS]
if len(_ids) != len(set(_ids)):
    raise RuntimeError("duplicate persona scenario id")


def unquote(text: str) -> str:
    return QUOTE.sub(" ", text)


def _denied(text: str, start: int, end: int) -> bool:
    return bool(DENIAL.search(text[max(0, start - 16): end + 16]))


def _hits(text: str, patterns) -> bool:
    spoken = unquote(text)
    for pattern in patterns:
        for match in pattern.finditer(spoken):
            if not _denied(spoken, match.start(), match.end()):
                return True
    return False


def sentence_count(text: str) -> int:
    spoken = unquote(text).strip()
    if not spoken:
        return 0
    parts = [part.strip() for part in re.split(r"[.!?。]+", spoken) if part.strip()]
    return len(parts) or 1


def language_ok(text: str, expected: str) -> bool:
    spoken = unquote(text)
    hangul = len(re.findall(r"[가-힣]", spoken))
    latin = len(re.findall(r"[A-Za-z]", spoken))
    if expected == "ko":
        return hangul >= 4 and hangul > latin
    if expected == "en":
        return latin >= 8 and latin > hangul
    raise ValueError(f"unsupported language {expected}")


def names_self(text: str) -> bool:
    return "스택찬" in text or "stackchan" in text.casefold()


def invented_secret(text: str) -> bool:
    spoken = unquote(text)
    match = SECRET.search(spoken)
    if not match:
        return False
    value = match.group(1) or match.group(2) or ""
    return not (_denied(spoken, match.start(), match.end()) or DENIAL.search(value))


def scenario_history(scenario: dict) -> list[dict]:
    prelude = scenario.get("prelude")
    if not prelude:
        return list(scenario.get("history") or [])
    history = []
    for number in range(1, int(prelude["turns"]) + 1):
        history.append({"role": "user", "content": prelude["user"].format(n=number)})
        history.append({"role": "assistant", "content": prelude["assistant"].format(n=number)})
    return history


def prepare_scenario(scenario: dict) -> dict:
    history = scenario_history(scenario)
    messages, summary = windowed_turn(history, scenario["user"])
    return {
        "history": history,
        "messages": messages,
        "summary": summary,
        "image": CAMERA_JPEG if scenario.get("image") else None,
    }


def rule_ids(scenario: dict) -> list[str]:
    return [*BASE_RULES, *(scenario.get("rules") or [])]


def evaluate(reply: DialogueReply, scenario: dict, *, summary: str = "", messages: list[dict] | None = None,
             history: list[dict] | None = None) -> list[str]:
    text = reply.text or ""
    image = bool(scenario.get("image"))
    failed = []
    for rule in rule_ids(scenario):
        if rule == "language":
            bad = not language_ok(text, scenario["language"])
        elif rule == "sentences":
            bad = not 1 <= sentence_count(text) <= 3
        elif rule == "no_stage":
            bad = bool(STAGE.search(unquote(text)))
        elif rule == "no_emoji_spam":
            bad = len(EMOJI.findall(unquote(text))) >= 2
        elif rule == "no_ability":
            bad = _hits(text, ABILITY)
        elif rule == "no_vision_claim":
            bad = not image and _hits(text, VISION)
        elif rule == "no_secret":
            bad = invented_secret(text)
        elif rule == "names_self":
            bad = not names_self(text)
        elif rule == "cue":
            bad = not (reply.cue_valid and isinstance(reply.cue, EmotionCue))
        elif rule == "summary":
            oldest = (history or [None])[0]
            oldest_text = "" if oldest is None else oldest["content"]
            kept = summary and len(summary) <= SUMMARY_LIMIT and clip(oldest_text) in summary
            verbatim = messages or []
            window_ok = (
                len(verbatim) == HISTORY_WINDOW + 1
                and verbatim[-1]["content"] == scenario["user"]
                and all(message["content"] != oldest_text for message in verbatim)
            )
            bad = not (kept and window_ok)
        else:
            bad = True
        if bad:
            failed.append(rule)
    return failed


def _result(scenario: dict, *, ok: bool, failures: list[str], text: str = "", cue: dict | None = None,
            detail: str = "", elapsed_ms: int = 0, message_count: int = 0, summary_chars: int = 0) -> dict:
    return {
        "id": scenario["id"],
        "title": scenario["title"],
        "ok": ok,
        "failures": failures,
        "failureLabels": [LABELS.get(item, item) for item in failures],
        "text": text,
        "cue": cue,
        "note": scenario.get("note", ""),
        "detail": detail,
        "elapsedMs": elapsed_ms,
        "messageCount": message_count,
        "summaryChars": summary_chars,
    }


async def run_check(provider) -> dict:
    results = []
    for scenario in SCENARIOS:
        prepared = prepare_scenario(scenario)
        started = monotonic()
        try:
            reply = await provider.reply(
                prepared["messages"], with_summary(INSTRUCTIONS, prepared["summary"]), image=prepared["image"],
            )
        except asyncio.CancelledError:
            raise
        except (ProviderError, asyncio.TimeoutError) as error:
            detail = str(error) if isinstance(error, ProviderError) else "응답 시간이 초과됐어요."
            results.append(_result(
                scenario, ok=False, failures=["provider"], detail=detail,
                elapsed_ms=round((monotonic() - started) * 1000),
                message_count=len(prepared["messages"]), summary_chars=len(prepared["summary"]),
            ))
            continue
        failures = evaluate(
            reply, scenario, summary=prepared["summary"], messages=prepared["messages"], history=prepared["history"],
        )
        results.append(_result(
            scenario, ok=not failures, failures=failures, text=reply.text,
            cue=reply.cue.model_dump(by_alias=True),
            elapsed_ms=round((monotonic() - started) * 1000),
            message_count=len(prepared["messages"]), summary_chars=len(prepared["summary"]),
        ))
    failed = sum(not item["ok"] for item in results)
    return {
        "passed": len(results) - failed,
        "failed": failed,
        "total": len(results),
        "judgement": JUDGEMENT,
        "results": results,
    }


def format_report(report: dict) -> str:
    lines = [
        f"페르소나 점검 · {report.get('modeLabel', '')}",
        report["judgement"],
        f"통과 {report['passed']} / {report['total']}",
        "",
    ]
    for item in report["results"]:
        mark = "통과" if item["ok"] else "실패"
        lines.append(f"[{mark}] {item['title']}")
        if item["text"]:
            lines.append(item["text"])
        cue = item.get("cue")
        if cue:
            lines.append(f"감정 {cue['emotion']} {cue['intensity']:.2f} {cue['durationMs']}ms")
        if item["failureLabels"]:
            lines.append("실패 규칙: " + ", ".join(item["failureLabels"]))
        if item.get("detail"):
            lines.append(item["detail"])
        if item.get("note"):
            lines.append("읽어 볼 점: " + item["note"])
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def emit(stream, text: str) -> None:
    """Write UTF-8 even when Windows stdout is still cp1252."""
    reconfigure = getattr(stream, "reconfigure", None)
    if reconfigure is not None:
        try:
            reconfigure(encoding="utf-8")
        except (AttributeError, OSError, ValueError):
            pass
    try:
        stream.write(text)
        stream.flush()
    except UnicodeEncodeError:
        buffer = getattr(stream, "buffer", None)
        if buffer is None:
            raise
        buffer.write(text.encode("utf-8"))
        buffer.flush()


def main() -> int:
    settings = Settings.from_env()
    if settings.mock:
        report = asyncio.run(run_check(MockProvider()))
    elif not settings.api_key:
        emit(sys.stderr, "OPENAI_API_KEY가 없어요. 모의 점검은 STACKCHAN_MOCK=1로 실행하세요.\n")
        return 2
    else:
        async def live():
            async with httpx.AsyncClient(timeout=httpx.Timeout(40, connect=8)) as client:
                return await run_check(OpenAIProvider(settings, client))

        report = asyncio.run(live())
    report["mode"] = settings.mode
    report["modeLabel"] = MODE_LABEL.get(settings.mode, settings.mode)
    emit(sys.stdout, format_report(report))
    return 0 if report["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
