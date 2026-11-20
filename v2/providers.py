"""Replaceable dialogue providers with text context, an optional image, and reply emotion."""

import asyncio
from dataclasses import dataclass, field
import os
from typing import Protocol

import httpx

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

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            model=os.getenv("OPENAI_MODEL", "").strip() or DEFAULT_MODEL,
            api_key=os.getenv("OPENAI_API_KEY", "").strip(),
            mock=os.getenv("STACKCHAN_MOCK") == "1",
            structured_replies=os.getenv("STACKCHAN_STRUCTURED_REPLIES") != "0",
        )

    @property
    def mode(self) -> str:
        if self.mock:
            return "mock"
        return "openai" if self.api_key else "missing_key"


class ProviderError(Exception):
    def __init__(
        self, message: str, status: int = 502, *, category: str = "provider_error",
        upstream_status: int | None = None,
    ):
        super().__init__(message)
        self.status = status
        self.category = category
        self.upstream_status = upstream_status

    @property
    def recoverable(self) -> bool:
        return self.category in ("rate_limit", "timeout", "network", "unavailable")


class DialogueProvider(Protocol):
    async def reply(
        self, messages: list[dict[str, str]], instructions: str, *,
        image: str | None = None, fixed_reply: str | None = None,
    ) -> DialogueReply:
        ...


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
        else:
            current = messages[-1]["content"][:100]
            if len(messages) > 1:
                previous = messages[-3]["content"][:100]
                text = f"아까는 ‘{previous}’라고 했고, 이번에는 ‘{current}’라고 했네!"
            else:
                text = f"‘{current}’라고 했구나! 더 이야기해 줘."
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

    async def reply(
        self, messages: list[dict[str, str]], instructions: str, *,
        image: str | None = None, fixed_reply: str | None = None,
    ) -> DialogueReply:
        if not self.settings.api_key:
            raise ProviderError("서버에서 OPENAI_API_KEY를 설정하거나 모의 모드로 실행해 주세요.", 503, category="missing_key")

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
        try:
            response = await self.client.post(
                RESPONSES_URL, json=payload,
                headers={"Authorization": f"Bearer {self.settings.api_key}"},
            )
        except httpx.TimeoutException as error:
            raise ProviderError("응답 시간이 초과됐어요. 다시 보내 주세요.", 504, category="timeout") from error
        except httpx.RequestError as error:
            raise ProviderError("OpenAI에 연결하지 못했어요. 네트워크를 확인해 주세요.", category="network") from error

        if response.status_code in (401, 403):
            raise ProviderError("OpenAI API 키와 프로젝트 권한을 확인해 주세요.", category="authentication", upstream_status=response.status_code)
        if response.status_code == 429:
            raise ProviderError("OpenAI 사용 한도에 도달했어요. 잠시 기다리거나 결제 설정을 확인해 주세요.", 429, category="rate_limit", upstream_status=429)
        if structured and rejects_structured_output(response):
            if fixed_reply is None:
                self.structured_replies = False
            raise ProviderError("이 모델은 구조화 응답을 지원하지 않아요. 남은 메시지를 다시 보내면 일반 답변으로 이어갈게요.",
                                category="unsupported", upstream_status=response.status_code)
        if image and response.status_code in (400, 415, 422):
            raise ProviderError("OpenAI가 카메라 이미지를 처리하지 못했어요. 이미지 입력을 지원하는 OPENAI_MODEL을 확인해 주세요.",
                                category="unsupported", upstream_status=response.status_code)
        if response.status_code in (400, 404, 422):
            raise ProviderError("OPENAI_MODEL 설정과 프로젝트의 모델 사용 권한을 확인해 주세요.",
                                category="unsupported", upstream_status=response.status_code)
        if not response.is_success:
            category = "timeout" if response.status_code == 408 else "unavailable" if response.status_code >= 500 else "provider_error"
            raise ProviderError("OpenAI에서 오류가 발생했어요. 다시 보내 주세요.",
                                category=category, upstream_status=response.status_code)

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
            raise ProviderError("OpenAI 응답을 읽을 수 없어요. 다시 보내 주세요.", category="parsing",
                                upstream_status=response.status_code) from error
        if refusal:
            return DialogueReply(refusal)
        try:
            parsed = parse_reply(text, use_emotion=structured)
        except ValueError as error:
            raise ProviderError("아직 표시할 답변이 없어요. 더 짧게 질문해 보세요.", category="parsing",
                                upstream_status=response.status_code) from error
        if fixed_reply is not None and not parsed.cue_valid:
            raise ProviderError("비교용 감정 필드를 읽을 수 없어요.", category="parsing", upstream_status=response.status_code)
        usage = data.get("usage")
        tokens = {}
        if isinstance(usage, dict):
            for name in ("input_tokens", "output_tokens"):
                value = usage.get(name)
                if type(value) is int and value >= 0:
                    tokens[name] = value
        return DialogueReply(parsed.text, parsed.cue, tokens)
