"""Loopback web app and stateless dialogue endpoint."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from .local_stt import AUDIO_CONTENT_TYPES, MAX_AUDIO_BYTES, KoreanSpeech, SpeechError, installed_korean_speech
from .providers import DialogueProvider, MockProvider, OpenAIProvider, ProviderError, Settings

PORT = 8766
ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
INSTRUCTIONS = (ROOT / "character.txt").read_text(encoding="utf-8")
TURN_TIMEOUT = 45
MAX_MESSAGE_LENGTH = 4000


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=MAX_MESSAGE_LENGTH)


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    messages: list[Message] = Field(min_length=1, max_length=33)

    @field_validator("messages")
    @classmethod
    def valid_history(cls, messages: list[Message]) -> list[Message]:
        if len(messages) % 2 == 0 or any(
            message.role != ("assistant" if index % 2 else "user")
            for index, message in enumerate(messages)
        ):
            raise ValueError("Expected alternating dialogue ending with a user message")
        return messages


async def wait_for_disconnect(request: Request) -> None:
    while (await request.receive())["type"] != "http.disconnect":
        pass


async def reply_while_connected(request: Request, provider: DialogueProvider, turn: Turn) -> str | None:
    reply = asyncio.create_task(provider.reply(
        [message.model_dump() for message in turn.messages], INSTRUCTIONS,
    ))
    disconnected = asyncio.create_task(wait_for_disconnect(request))
    try:
        done, _ = await asyncio.wait(
            {reply, disconnected}, timeout=TURN_TIMEOUT, return_when=asyncio.FIRST_COMPLETED,
        )
        if disconnected in done:
            return None
        if reply in done:
            return reply.result()
        raise ProviderError("응답 시간이 초과됐어요. 다시 보내 주세요.", 504)
    finally:
        for task in (reply, disconnected):
            task.cancel()
        await asyncio.gather(reply, disconnected, return_exceptions=True)


def create_app(
    settings: Settings | None = None, provider: DialogueProvider | None = None,
    *, korean_speech: KoreanSpeech | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with httpx.AsyncClient(timeout=httpx.Timeout(40, connect=8)) as client:
            app.state.provider = provider or (
                MockProvider() if settings.mock else OpenAIProvider(settings, client)
            )
            app.state.korean_speech = korean_speech or installed_korean_speech()
            app.state.korean_lock = asyncio.Lock()
            yield

    app = FastAPI(
        title="StackChan V2", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None,
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    app.mount("/assets", StaticFiles(directory=WEB), name="assets")

    @app.middleware("http")
    async def browser_boundary(request: Request, call_next):
        if request.method == "POST":
            origin = request.headers.get("origin")
            if origin is not None and origin != f"http://{request.url.netloc}":
                return JSONResponse({"detail": "요청 출처를 확인해 주세요."}, status_code=403)
            content_type = request.headers.get("content-type", "").split(";", 1)[0].lower()
            if request.url.path == "/api/speech/transcribe":
                if content_type not in AUDIO_CONTENT_TYPES:
                    return JSONResponse({"detail": "지원되는 녹음 형식이 필요해요."}, status_code=415)
            elif content_type != "application/json":
                return JSONResponse({"detail": "JSON 요청이 필요해요."}, status_code=415)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; img-src 'self' data:; "
            "connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_turn(_: Request, __: RequestValidationError) -> JSONResponse:
        return JSONResponse({"detail": "메시지 형식 또는 길이를 확인해 주세요."}, status_code=422)

    @app.get("/")
    async def simulator() -> FileResponse:
        return FileResponse(WEB / "index.html")

    @app.get("/api/config")
    async def config() -> dict[str, str]:
        return {"model": settings.model, "mode": settings.mode}

    @app.get("/api/speech/status")
    async def speech_status() -> dict[str, bool]:
        return {"korean_ready": app.state.korean_speech is not None}

    @app.post("/api/speech/transcribe")
    async def transcribe(request: Request) -> Response:
        recognizer = app.state.korean_speech
        if recognizer is None:
            raise HTTPException(503, "PC에 한국어 인식 모델을 설치하고 서버를 다시 시작해 주세요.")

        recording = bytearray()
        try:
            async for chunk in request.stream():
                if len(recording) + len(chunk) > MAX_AUDIO_BYTES:
                    raise HTTPException(413, "녹음이 너무 길어요. 짧게 다시 말해 주세요.")
                recording.extend(chunk)
        except ClientDisconnect:
            return Response(status_code=204)
        if not recording:
            raise HTTPException(422, "녹음된 음성이 없어요.")

        lock = app.state.korean_lock
        if lock.locked():
            raise HTTPException(429, "기존 한국어 인식이 끝난 후 다시 시도해 주세요.")
        try:
            async with lock:
                text = await run_in_threadpool(recognizer.transcribe, bytes(recording))
        except SpeechError as error:
            raise HTTPException(error.status, str(error)) from error
        except (ImportError, OSError, RuntimeError, ValueError) as error:
            raise HTTPException(503, "PC의 한국어 인식 엔진을 실행할 수 없어요. 설치를 확인해 주세요.") from error
        return JSONResponse({"text": text[:MAX_MESSAGE_LENGTH].rstrip()})

    @app.post("/api/reply")
    async def reply(request: Request, turn: Turn) -> Response:
        try:
            text = await reply_while_connected(request, app.state.provider, turn)
        except ProviderError as error:
            raise HTTPException(error.status, str(error)) from error
        if text is None:
            return Response(status_code=204)
        return JSONResponse({"text": text[:MAX_MESSAGE_LENGTH].rstrip()})

    return app
