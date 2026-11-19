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


def create_app(settings: Settings | None = None, provider: DialogueProvider | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with httpx.AsyncClient(timeout=httpx.Timeout(40, connect=8)) as client:
            app.state.provider = provider or (
                MockProvider() if settings.mock else OpenAIProvider(settings, client)
            )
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
            if request.headers.get("content-type", "").split(";", 1)[0].lower() != "application/json":
                return JSONResponse({"detail": "JSON 요청이 필요해요."}, status_code=415)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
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
