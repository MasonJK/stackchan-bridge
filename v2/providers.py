"""Replaceable dialogue providers with text context and a per-turn image."""

import asyncio
from dataclasses import dataclass, field
import os
from typing import Protocol

import httpx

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

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            model=os.getenv("OPENAI_MODEL", "").strip() or DEFAULT_MODEL,
            api_key=os.getenv("OPENAI_API_KEY", "").strip(),
            mock=os.getenv("STACKCHAN_MOCK") == "1",
        )

    @property
    def mode(self) -> str:
        if self.mock:
            return "mock"
        return "openai" if self.api_key else "missing_key"


class ProviderError(Exception):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


class DialogueProvider(Protocol):
    async def reply(self, messages: list[dict[str, str]], instructions: str, *, image: str | None = None) -> str:
        ...


class MockProvider:
    async def reply(self, messages: list[dict[str, str]], instructions: str, *, image: str | None = None) -> str:
        await asyncio.sleep(0.35)
        if image:
            return "카메라 이미지 한 장이 도착했어요. 지금은 이미지 연결을 확인하는 모의 모드예요."
        current = messages[-1]["content"][:100]
        if len(messages) > 1:
            previous = messages[-3]["content"][:100]
            return f"아까는 ‘{previous}’라고 했고, 이번에는 ‘{current}’라고 했네!"
        return f"‘{current}’라고 했구나! 더 이야기해 줘."


class OpenAIProvider:
    def __init__(self, settings: Settings, client: httpx.AsyncClient):
        self.settings = settings
        self.client = client

    async def reply(self, messages: list[dict[str, str]], instructions: str, *, image: str | None = None) -> str:
        if not self.settings.api_key:
            raise ProviderError("서버에서 OPENAI_API_KEY를 설정하거나 모의 모드로 실행해 주세요.", 503)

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
        try:
            response = await self.client.post(
                RESPONSES_URL, json=payload,
                headers={"Authorization": f"Bearer {self.settings.api_key}"},
            )
        except httpx.TimeoutException as error:
            raise ProviderError("응답 시간이 초과됐어요. 다시 보내 주세요.", 504) from error
        except httpx.RequestError as error:
            raise ProviderError("OpenAI에 연결하지 못했어요. 네트워크를 확인해 주세요.") from error

        if response.status_code in (401, 403):
            raise ProviderError("OpenAI API 키와 프로젝트 권한을 확인해 주세요.")
        if response.status_code == 429:
            raise ProviderError("OpenAI 사용 한도에 도달했어요. 잠시 기다리거나 결제 설정을 확인해 주세요.", 429)
        if image and response.status_code in (400, 415, 422):
            raise ProviderError("OpenAI가 카메라 이미지를 처리하지 못했어요. 이미지 입력을 지원하는 OPENAI_MODEL을 확인해 주세요.")
        if response.status_code in (400, 404):
            raise ProviderError("OPENAI_MODEL 설정과 프로젝트의 모델 사용 권한을 확인해 주세요.")
        if not response.is_success:
            raise ProviderError("OpenAI에서 오류가 발생했어요. 다시 보내 주세요.")

        try:
            data = response.json()
            if data.get("status") not in ("completed", "incomplete"):
                raise ValueError("No completed reply")
            parts = []
            for item in data["output"]:
                if item.get("type") != "message" or item.get("role") != "assistant":
                    continue
                for part in item["content"]:
                    if part.get("type") == "output_text":
                        parts.append(part["text"])
                    elif part.get("type") == "refusal":
                        parts.append(part["refusal"])
            text = "\n".join(parts).strip()
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            raise ProviderError("OpenAI 응답을 읽을 수 없어요. 다시 보내 주세요.") from error
        if not text:
            raise ProviderError("아직 표시할 답변이 없어요. 더 짧게 질문해 보세요.")
        return text
