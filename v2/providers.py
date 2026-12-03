"""Replaceable dialogue providers with text context, an optional image, and reply emotion."""

import asyncio
from dataclasses import dataclass, field
import os
from random import uniform
from time import monotonic
from typing import Protocol

import httpx

from .openai_errors import ProviderError, advised_delay, diagnostics, safe_identifier
from .replies import DialogueReply, EmotionCue, REPLY_FORMAT, REPLY_PROPERTIES, parse_reply

DEFAULT_MODEL = "gpt-6-luna"
RESPONSES_URL = "https://api.openai.com/v1/responses"
LOW_EFFORT_FAMILIES = (
    "gpt-6-luna", "gpt-6-sol", "gpt-6.1-sol", "gpt-6-astra", "gpt-6.2-astra",
)


@dataclass(frozen=True)
class Settings:
    model: str = DEFAULT_MODEL
    api_key: str = field(default="", repr=False)
    mock: bool = False
    structured_replies: bool = True
    key_source: str = "environment"
    benchmark_interval_ms: int = 1500

    @classmethod
    def from_env(cls, *, key_source: str = "environment") -> "Settings":
        try:
            interval = int(os.getenv("STACKCHAN_GPT_BENCHMARK_INTERVAL_MS", "1500"))
        except ValueError:
            interval = 1500
        return cls(
            model=os.getenv("OPENAI_MODEL", "").strip() or DEFAULT_MODEL,
            api_key=os.getenv("OPENAI_API_KEY", "").strip(),
            mock=os.getenv("STACKCHAN_MOCK") == "1",
            structured_replies=os.getenv("STACKCHAN_STRUCTURED_REPLIES") != "0",
            key_source=key_source, benchmark_interval_ms=max(0, min(interval, 30000)),
        )

    @property
    def mode(self) -> str:
        if self.mock:
            return "mock"
        return "openai" if self.api_key else "missing_key"


class DialogueProvider(Protocol):
    async def reply(
        self, messages: list[dict[str, str]], instructions: str, *,
        image: str | None = None, fixed_reply: str | None = None,
    ) -> DialogueReply:
        ...


def _english_request(text: str) -> bool:
    hangul = sum(1 for char in text if "가" <= char <= "힣")
    latin = sum(1 for char in text if "A" <= char <= "Z" or "a" <= char <= "z")
    return hangul == 0 and latin >= 8


class MockProvider:
    async def reply(
        self, messages: list[dict[str, str]], instructions: str, *,
        image: str | None = None, fixed_reply: str | None = None,
    ) -> DialogueReply:
        await asyncio.sleep(0.35)
        if fixed_reply is not None:
            text = fixed_reply
        elif image:
            text = "카메라 이미지 한 장이 도착했어요. 지금은 이미지 연결을 확인하는 모의 모드예요."
        elif _english_request(messages[-1]["content"]):
            current = messages[-1]["content"][:80]
            text = f"You said ‘{current}’. I am StackChan, a small desk companion."
        else:
            current = messages[-1]["content"][:100]
            if len(messages) > 1:
                previous = messages[-3]["content"][:100]
                text = f"아까는 ‘{previous}’라고 했고, 이번에는 ‘{current}’라고 했네! 나 스택찬이야."
            else:
                text = f"‘{current}’라고 했구나! 나 스택찬이야."
        return DialogueReply(text, EmotionCue(emotion="calm", intensity=.55, durationMs=3000))


def rejects_structured_output(response: httpx.Response) -> bool:
    if response.status_code not in (400, 422):
        return False
    try:
        error = response.json()["error"]
        param = error.get("param")
        message = str(error.get("message", "")).casefold()
        code = error.get("code")
    except (AttributeError, KeyError, TypeError, ValueError):
        return False
    mentions_format = param in ("text.format", "text.format.type") or any(
        name in message for name in ("structured output", "text.format", "json_schema")
    )
    unsupported = code in ("unsupported_value", "unsupported_parameter") or any(
        phrase in message for phrase in ("not supported", "does not support", "unsupported")
    )
    return mentions_format and unsupported


class OpenAIProvider:
    def __init__(self, settings: Settings, client: httpx.AsyncClient):
        self.settings = settings
        self.client = client
        self.structured_replies = settings.structured_replies
        self.last_diagnostic: dict | None = None
        self._request_lock = asyncio.Lock()
        self._cooldown: tuple[float, ProviderError] | None = None

    @property
    def diagnostic_config(self) -> dict:
        return {
            "model": safe_identifier(self.settings.model), "mode": self.settings.mode,
            "keyLoaded": bool(self.settings.api_key),
            "keySource": self.settings.key_source if self.settings.api_key else None,
            "structuredReplies": self.structured_replies,
        }

    def _payload(self, messages, instructions, image=None, fixed_reply=None):
        model = self.settings.model
        model_input: list[dict] = list(messages)
        if image:
            model_input[-1] = {
                "role": "user",
                "content": [
                    {"type": "input_text", "text": messages[-1]["content"]},
                    {"type": "input_image", "image_url": image, "detail": "low"},
                ],
            }
        payload = {
            "model": model,
            "instructions": instructions,
            "input": model_input,
            "store": False,
            "max_output_tokens": 800,
        }
        if any(model == family or model.startswith(family + "-") for family in LOW_EFFORT_FAMILIES):
            payload["reasoning"] = {"effort": "low"}
        structured = self.structured_replies
        if fixed_reply is not None and not structured:
            raise ProviderError("고정 답변 비교에는 구조화 응답을 지원하는 모델이 필요해요.", category="unsupported")
        if structured:
            output_format = REPLY_FORMAT
            if fixed_reply is not None:
                properties = {**REPLY_PROPERTIES, "text": {"type": "string", "enum": [fixed_reply]}}
                output_format = {**REPLY_FORMAT, "schema": {**REPLY_FORMAT["schema"], "properties": properties}}
            payload["text"] = {"format": output_format}
        return payload

    def _response_error(self, response, diagnostic, *, image, fixed_reply, probe):
        category = diagnostic["category"]
        summary = diagnostic["message"]
        if category in ("quota", "rate_limit", "unknown_429", "project_access", "authentication"):
            message = summary
        elif self.structured_replies and rejects_structured_output(response):
            if fixed_reply is None and not probe:
                self.structured_replies = False
            message = "이 모델은 구조화 응답을 지원하지 않아요. 남은 메시지를 다시 보내면 일반 답변으로 이어갈게요."
        elif image and response.status_code in (400, 415, 422):
            message = "OpenAI가 카메라 이미지를 처리하지 못했어요. 이미지 입력을 지원하는 OPENAI_MODEL을 확인해 주세요."
        elif category == "unsupported":
            message = "OPENAI_MODEL 설정과 프로젝트의 모델 사용 권한을 확인해 주세요."
        else:
            message = "OpenAI에서 오류가 발생했어요. 다시 보내 주세요."
        return ProviderError(
            message, 429 if response.status_code == 429 else 502,
            category=category, upstream_status=response.status_code, diagnostic=diagnostic,
        )

    async def _send(self, payload, *, image=None, fixed_reply=None, probe=False):
        deadline = monotonic() + (15 if probe else 23 if fixed_reply is not None else 32)
        limit = 1 if probe else 3
        attempts = 0

        async def send_in_order():
            nonlocal attempts
            async with self._request_lock:
                if self._cooldown:
                    until, previous = self._cooldown
                    delay = until - monotonic()
                    if delay > 0:
                        if probe or delay >= deadline - monotonic():
                            diagnostic = {**previous.diagnostic, "waitSeconds": round(delay, 3), "attempts": 0}
                            raise ProviderError(str(previous), previous.status, category=previous.category,
                                                upstream_status=previous.upstream_status, diagnostic=diagnostic, attempts=0)
                        await asyncio.sleep(delay)
                for attempt in range(1, limit + 1):
                    attempts = attempt
                    remaining = deadline - monotonic()
                    timeout = min(8 if fixed_reply is not None else 28, remaining)
                    try:
                        response = await asyncio.wait_for(self.client.post(
                            RESPONSES_URL, json=payload,
                            headers={"Authorization": f"Bearer {self.settings.api_key}"},
                        ), timeout=timeout)
                    except (httpx.TimeoutException, asyncio.TimeoutError):
                        error = ProviderError("응답 시간이 초과됐어요. 다시 보내 주세요.", 504, category="timeout")
                    except httpx.RequestError:
                        error = ProviderError("OpenAI에 연결하지 못했어요. 네트워크를 확인해 주세요.", category="network")
                    else:
                        diagnostic = {**diagnostics(response, self.settings.model, self.settings.mode), "attempts": attempts}
                        self.last_diagnostic = diagnostic
                        if response.is_success:
                            return response, attempts, diagnostic
                        error = self._response_error(response, diagnostic, image=image, fixed_reply=fixed_reply, probe=probe)
                    error.attempts = attempts
                    if error.diagnostic is None:
                        error.diagnostic = {
                            **self.diagnostic_config, "source": "openai", "category": error.category, "attempts": attempts,
                        }
                        self.last_diagnostic = error.diagnostic
                    transient = error.category == "rate_limit" or (fixed_reply is not None and error.recoverable)
                    if not transient:
                        raise error
                    hint = advised_delay(error.diagnostic) if error.upstream_status is not None else None
                    delay = hint if hint is not None else uniform(.5, 1) * 2 ** (attempt - 1)
                    if error.category == "rate_limit":
                        error.diagnostic["waitSeconds"] = delay
                        self._cooldown = (monotonic() + delay, error)
                    if attempt == limit or delay >= deadline - monotonic():
                        raise error
                    await asyncio.sleep(delay)

        try:
            return await asyncio.wait_for(send_in_order(), timeout=max(0, deadline - monotonic()))
        except asyncio.TimeoutError:
            self.last_diagnostic = {
                **self.diagnostic_config, "source": "openai", "category": "timeout", "attempts": attempts,
            }
            raise ProviderError("응답 시간이 초과됐어요. 다시 보내 주세요.", 504, category="timeout",
                                diagnostic=self.last_diagnostic, attempts=attempts) from None

    async def diagnose(self) -> dict:
        if not self.settings.api_key or self.settings.mock:
            return self.diagnostic_config
        payload = self._payload([{"role": "user", "content": "안녕."}], "Respond briefly in Korean.")
        payload["max_output_tokens"] = 160
        try:
            _, _, diagnostic = await self._send(payload, probe=True)
            return diagnostic
        except ProviderError as error:
            return error.diagnostic

    async def reply(
        self, messages: list[dict[str, str]], instructions: str, *,
        image: str | None = None, fixed_reply: str | None = None,
    ) -> DialogueReply:
        if not self.settings.api_key:
            raise ProviderError("서버에서 OPENAI_API_KEY를 설정하거나 모의 모드로 실행해 주세요.", 503, category="missing_key", attempts=0)
        structured = self.structured_replies
        payload = self._payload(messages, instructions, image, fixed_reply)
        response, attempts, received = await self._send(payload, image=image, fixed_reply=fixed_reply)

        def parsing_error(message):
            diagnostic = {**received, "category": "parsing", "message": message}
            self.last_diagnostic = diagnostic
            return ProviderError(message, category="parsing", upstream_status=response.status_code,
                                 diagnostic=diagnostic, attempts=attempts)

        try:
            data = response.json()
            if data.get("status") not in ("completed", "incomplete"):
                raise ValueError("No completed reply")
            parts = []
            refusals = []
            for item in data["output"]:
                if item.get("type") != "message" or item.get("role") != "assistant":
                    continue
                for part in item["content"]:
                    if part.get("type") == "output_text":
                        parts.append(part["text"])
                    elif part.get("type") == "refusal":
                        refusals.append(part["refusal"])
            text = "\n".join(parts).strip()
            refusal = "\n".join(refusals).strip()
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            raise parsing_error("OpenAI 응답을 읽을 수 없어요. 다시 보내 주세요.") from error
        if refusal:
            return DialogueReply(refusal, attempts=attempts)
        try:
            parsed = parse_reply(text, use_emotion=structured)
        except ValueError as error:
            raise parsing_error("아직 표시할 답변이 없어요. 더 짧게 질문해 보세요.") from error
        if fixed_reply is not None and not parsed.cue_valid:
            raise parsing_error("비교용 감정 필드를 읽을 수 없어요.")
        usage = data.get("usage")
        tokens = {}
        if isinstance(usage, dict):
            for name in ("input_tokens", "output_tokens"):
                value = usage.get(name)
                if type(value) is int and value >= 0:
                    tokens[name] = value
        return DialogueReply(parsed.text, parsed.cue, tokens, attempts=attempts)
