"""Loopback web app and stateless dialogue endpoint."""

import asyncio
import base64
from contextlib import asynccontextmanager
import json
from pathlib import Path
from time import monotonic
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from .jev import DecisionContext, EVENT_COOLDOWN, JevDecisionProvider, JevError, StrictInput, decision_provider
from .jev_experiment import Experiment, prepare_study
from .jev_policy import SoftThresholds
from .local_stt import AUDIO_CONTENT_TYPES, MAX_AUDIO_BYTES, KoreanSpeech, SpeechError, device_status
from .speech_runtime import call_transcribe, resolve_speech
from .stt_config import SttConfigError, SttSettings, apply_update
from .memory import MAX_SUMMARY_CHARS, with_summary
from .openai_errors import retry_header, safe_identifier
from .persona import INSTRUCTIONS
from .persona_check import run_check
from .providers import DialogueProvider, MockProvider, OpenAIProvider, ProviderError, Settings
from .replies import DialogueReply

PORT = 8766
ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
TURN_TIMEOUT = 45
PERSONA_TIMEOUT = 400
MAX_MESSAGE_LENGTH = 4000
MAX_MESSAGES = 33
IMAGE_PREFIX = "data:image/jpeg;base64,"
MAX_IMAGE_BYTES = 384 * 1024
MAX_IMAGE_LENGTH = len(IMAGE_PREFIX) + 4 * ((MAX_IMAGE_BYTES + 2) // 3)
# Allow the full text window even when JSON encodes supplementary characters as surrogate pairs.
MAX_TURN_BYTES = (
    MAX_MESSAGES * (MAX_MESSAGE_LENGTH * 12 + 100) + MAX_SUMMARY_CHARS * 12 + MAX_IMAGE_LENGTH + 1024
)
SCENARIOS = {item["id"]: item for item in json.loads((ROOT / "jev_scenarios.json").read_text(encoding="utf-8"))}


class BenchmarkTurn(StrictInput):
    scenarioId: str = Field(max_length=32)
    jevOnly: bool = False
    gptOnly: bool = False


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=MAX_MESSAGE_LENGTH)


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    messages: list[Message] = Field(min_length=1, max_length=MAX_MESSAGES)
    image: str | None = Field(default=None, max_length=MAX_IMAGE_LENGTH, repr=False)
    summary: str | None = Field(default=None, max_length=MAX_SUMMARY_CHARS)

    @field_validator("messages")
    @classmethod
    def valid_history(cls, messages: list[Message]) -> list[Message]:
        if len(messages) % 2 == 0 or any(
            message.role != ("assistant" if index % 2 else "user")
            for index, message in enumerate(messages)
        ):
            raise ValueError("Expected alternating dialogue ending with a user message")
        return messages

    @field_validator("summary")
    @classmethod
    def valid_summary(cls, summary: str | None) -> str | None:
        if summary is None:
            return None
        cleaned = summary.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not cleaned:
            return None
        if any(ord(char) < 32 and char not in "\n\t" for char in cleaned):
            raise ValueError("summary contains control characters")
        return cleaned

    @field_validator("image")
    @classmethod
    def valid_image(cls, image: str | None) -> str | None:
        if image is None:
            return None
        if not image.startswith(IMAGE_PREFIX):
            raise ValueError("Expected a JPEG data URL")
        decoded = base64.b64decode(image[len(IMAGE_PREFIX):], validate=True)
        if len(decoded) > MAX_IMAGE_BYTES or not decoded.startswith(b"\xff\xd8\xff") or not decoded.endswith(b"\xff\xd9"):
            raise ValueError("Invalid JPEG snapshot")
        return image


async def bounded_body(request: Request, limit: int, detail: str) -> bytearray:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > limit:
            raise HTTPException(413, detail)
        body.extend(chunk)
    return body


async def wait_for_disconnect(request: Request) -> None:
    while (await request.receive())["type"] != "http.disconnect":
        pass


async def reply_while_connected(request: Request, provider: DialogueProvider, turn: Turn) -> DialogueReply | None:
    messages = [message.model_dump() for message in turn.messages]
    instructions = with_summary(INSTRUCTIONS, turn.summary)
    if turn.image:
        response = provider.reply(messages, instructions, image=turn.image)
    else:
        response = provider.reply(messages, instructions)
    return await run_while_connected(request, response, TURN_TIMEOUT)


async def run_while_connected(request: Request, response, timeout: float):
    reply = asyncio.create_task(response)
    disconnected = asyncio.create_task(wait_for_disconnect(request))
    try:
        done, _ = await asyncio.wait(
            {reply, disconnected}, timeout=timeout, return_when=asyncio.FIRST_COMPLETED,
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
    *, korean_speech: KoreanSpeech | None = None, jev: JevDecisionProvider | None = None,
    stt_settings: SttSettings | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    stt_settings = stt_settings or SttSettings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with httpx.AsyncClient(timeout=httpx.Timeout(40, connect=8)) as client:
            app.state.provider = provider or (
                MockProvider() if settings.mock else OpenAIProvider(settings, client)
            )
            if korean_speech is not None:
                app.state.korean_speech = korean_speech
                app.state.stt_error = ""
            else:
                app.state.korean_speech, app.state.stt_error = resolve_speech(stt_settings)
            app.state.stt_settings = stt_settings
            app.state.korean_lock = asyncio.Lock()
            app.state.jev = jev or decision_provider(client, settings.mock)
            app.state.last_jev_event = float("-inf")
            app.state.benchmark_lock = asyncio.Lock()
            app.state.previous_gpt_benchmark = float("-inf")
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
        path = request.url.path
        # Reload the simulator's own modules after a checkout changes.
        ui_asset = path.startswith("/assets/") and not path.startswith("/assets/vendor/")
        if path == "/" or path.startswith("/api/") or ui_asset:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/")
    async def simulator() -> FileResponse:
        return FileResponse(WEB / "index.html")

    @app.get("/api/config")
    async def config() -> dict[str, str]:
        return {"model": settings.model, "mode": settings.mode, "jev": app.state.jev.mode}

    @app.get("/api/openai/diagnose")
    async def openai_status() -> dict:
        active = app.state.provider
        config = {
            "model": safe_identifier(settings.model), "mode": settings.mode, "keyLoaded": bool(settings.api_key),
            "keySource": settings.key_source if settings.api_key else None, "structuredReplies": settings.structured_replies,
        }
        if isinstance(active, OpenAIProvider):
            return {**active.diagnostic_config, "lastResponse": active.last_diagnostic}
        return config

    @app.post("/api/openai/diagnose")
    async def probe_openai(request: Request) -> Response:
        try:
            await bounded_body(request, 256, "진단 요청이 너무 커요.")
        except ClientDisconnect:
            return Response(status_code=204)
        if settings.mode != "openai" or not isinstance(app.state.provider, OpenAIProvider):
            return JSONResponse({"error": settings.mode, "config": await openai_status()}, status_code=409)
        try:
            result = await run_while_connected(request, app.state.provider.diagnose(), 17)
        except ProviderError:
            return JSONResponse({"error": "timeout"}, status_code=504)
        if result is None:
            return Response(status_code=204)
        return JSONResponse({"diagnostic": result, "config": await openai_status()})

    @app.get("/api/jev/scenarios")
    async def scenarios() -> list[dict]:
        return list(SCENARIOS.values())

    @app.post("/api/jev/experiment")
    async def experiment(request: Request) -> Response:
        try:
            turn = Experiment.model_validate_json(await bounded_body(request, 256_000, "실험 데이터가 너무 커요."))
        except ClientDisconnect:
            return Response(status_code=204)
        except ValidationError:
            return JSONResponse({"error": "invalid_context"}, status_code=422)
        try:
            thresholds = SoftThresholds.from_env()
        except ValueError:
            return JSONResponse({"error": "invalid_thresholds"}, status_code=422)
        return JSONResponse(prepare_study(turn.samples, SCENARIOS, thresholds))

    @app.post("/api/jev/decision")
    async def decide(request: Request) -> Response:
        try:
            context = DecisionContext.model_validate_json(await bounded_body(request, 96_000, "비교 문맥이 너무 커요."))
        except ClientDisconnect:
            return Response(status_code=204)
        except ValidationError:
            return JSONResponse({"error": "invalid_context"}, status_code=422)
        if context.event != "reply":
            now = monotonic()
            if now - app.state.last_jev_event < EVENT_COOLDOWN:
                return JSONResponse({"error": "cooldown"}, status_code=429)
            app.state.last_jev_event = now
        try:
            result = await run_while_connected(request, app.state.jev.decide(context), 5)
        except JevError as error:
            return JSONResponse({"error": error.code, "latencyMs": error.latency_ms}, status_code=502)
        except ProviderError:
            return JSONResponse({"error": "timeout"}, status_code=504)
        return Response(status_code=204) if result is None else JSONResponse(result)

    @app.post("/api/jev/benchmark")
    async def benchmark(request: Request) -> Response:
        try:
            turn = BenchmarkTurn.model_validate_json(await bounded_body(request, 1024, "예시 ID가 너무 길어요."))
        except ClientDisconnect:
            return Response(status_code=204)
        except ValidationError:
            return JSONResponse({"error": "invalid_context"}, status_code=422)
        scenario = SCENARIOS.get(turn.scenarioId)
        if scenario is None:
            return JSONResponse({"error": "unknown_scenario"}, status_code=404)
        if turn.jevOnly and turn.gptOnly:
            return JSONResponse({"error": "invalid_context"}, status_code=422)
        if not turn.gptOnly and app.state.jev.mode == "disabled":
            return JSONResponse({"error": "missing_key"}, status_code=503)
        if app.state.benchmark_lock.locked():
            return JSONResponse({"error": "busy"}, status_code=409)

        async def paced_comparison():
            if not turn.jevOnly:
                delay = app.state.previous_gpt_benchmark + settings.benchmark_interval_ms / 1000 - monotonic()
                if delay > 0:
                    await asyncio.sleep(delay)
            try:
                return await compare_scenario(app.state.provider, app.state.jev, scenario,
                                              jev_only=turn.jevOnly, gpt_only=turn.gptOnly)
            finally:
                if not turn.jevOnly:
                    app.state.previous_gpt_benchmark = monotonic()

        async with app.state.benchmark_lock:
            try:
                result = await run_while_connected(
                    request, paced_comparison(), TURN_TIMEOUT + settings.benchmark_interval_ms / 1000,
                )
            except ProviderError:
                return JSONResponse({"error": "timeout"}, status_code=504)
        return Response(status_code=204) if result is None else JSONResponse(result)

    def speech_payload() -> dict:
        current = app.state.stt_settings
        return current.public(
            korean_ready=app.state.korean_speech is not None,
            device_error="" if current.backend == "remote" else device_status(current),
            config_error=app.state.stt_error,
        )

    @app.get("/api/speech/status")
    async def speech_status() -> dict[str, bool]:
        return {"korean_ready": app.state.korean_speech is not None}

    @app.get("/api/speech/settings")
    async def speech_settings() -> dict:
        return speech_payload()

    @app.post("/api/speech/settings")
    async def update_speech_settings(request: Request) -> Response:
        try:
            raw = await bounded_body(request, 8_000, "받아쓰기 설정이 너무 커요.")
            payload = json.loads(raw)
        except ClientDisconnect:
            return Response(status_code=204)
        except (json.JSONDecodeError, UnicodeError):
            raise HTTPException(422, "받아쓰기 설정 값을 확인해 주세요.") from None
        if not isinstance(payload, dict):
            raise HTTPException(422, "받아쓰기 설정 값을 확인해 주세요.")
        try:
            updated = apply_update(app.state.stt_settings, payload)
        except SttConfigError as error:
            raise HTTPException(422, str(error)) from error
        recognizer, error = resolve_speech(updated)
        app.state.stt_settings = updated
        app.state.korean_speech = recognizer
        app.state.stt_error = error
        return JSONResponse(speech_payload())

    @app.post("/api/speech/transcribe")
    async def transcribe(request: Request) -> Response:
        recognizer = app.state.korean_speech
        if recognizer is None:
            detail = app.state.stt_error or "PC에 한국어 인식 모델을 설치하고 서버를 다시 시작해 주세요."
            raise HTTPException(503, detail)

        try:
            recording = await bounded_body(request, MAX_AUDIO_BYTES, "녹음이 너무 길어요. 짧게 다시 말해 주세요.")
        except ClientDisconnect:
            return Response(status_code=204)
        if not recording:
            raise HTTPException(422, "녹음된 음성이 없어요.")
        content_type = request.headers.get("content-type", "").split(";", 1)[0].lower()

        lock = app.state.korean_lock
        if lock.locked():
            raise HTTPException(429, "기존 한국어 인식이 끝난 후 다시 시도해 주세요.")
        started = monotonic()
        try:
            async with lock:
                text = await run_in_threadpool(call_transcribe, recognizer, bytes(recording), content_type)
        except SpeechError as error:
            raise HTTPException(error.status, str(error)) from error
        except (ImportError, OSError, RuntimeError, ValueError) as error:
            raise HTTPException(503, "PC의 한국어 인식 엔진을 실행할 수 없어요. 설치를 확인해 주세요.") from error
        elapsed = int((monotonic() - started) * 1000)
        return JSONResponse({"text": text[:MAX_MESSAGE_LENGTH].rstrip(), "inferenceMs": elapsed})

    @app.post("/api/persona/check")
    async def persona_check(request: Request) -> Response:
        try:
            raw = await bounded_body(request, 256, "점검 요청이 너무 커요.")
        except ClientDisconnect:
            return Response(status_code=204)
        if raw.strip() not in (b"", b"{}"):
            raise HTTPException(422, "점검 요청 형식을 확인해 주세요.")
        try:
            report = await run_while_connected(request, run_check(app.state.provider), PERSONA_TIMEOUT)
        except ProviderError:
            return JSONResponse({"error": "timeout"}, status_code=504)
        if report is None:
            return Response(status_code=204)
        report["mode"] = settings.mode
        report["modeLabel"] = {"mock": "모의 모델", "openai": "OpenAI", "missing_key": "키 없음"}.get(
            settings.mode, settings.mode,
        )
        return JSONResponse(report)

    @app.post("/api/reply")
    async def reply(request: Request) -> Response:
        try:
            body = await bounded_body(request, MAX_TURN_BYTES, "메시지 또는 이미지가 너무 커요.")
            turn = Turn.model_validate_json(body)
        except ClientDisconnect:
            return Response(status_code=204)
        except ValidationError:
            raise HTTPException(422, "메시지 형식 또는 길이를 확인해 주세요.") from None
        try:
            answer = await reply_while_connected(request, app.state.provider, turn)
        except ProviderError as error:
            if not error.diagnostic:
                raise HTTPException(error.status, str(error)) from error
            delay = error.diagnostic.get("waitSeconds", error.diagnostic.get("retryAfterSeconds"))
            return JSONResponse({"detail": str(error), "diagnostic": error.diagnostic}, status_code=error.status,
                                headers=retry_header(delay) if error.category == "rate_limit" else {})
        if answer is None:
            return Response(status_code=204)
        result = {"text": answer.text[:MAX_MESSAGE_LENGTH].rstrip(), **answer.cue.model_dump(by_alias=True)}
        if answer.usage:
            result["usage"] = answer.usage
        return JSONResponse(result)

    return app


async def compare_scenario(
    provider: DialogueProvider, jev: JevDecisionProvider, scenario: dict, *,
    jev_only: bool = False, gpt_only: bool = False,
) -> dict:
    started = monotonic()
    history = scenario.get("history", [])
    pair = {"userMessage": scenario["user"], "assistantReply": scenario["reply"]}
    context = DecisionContext(mode="shadow", interaction="GENERATING", history=history, **pair)

    async def baseline():
        began = monotonic()
        messages = [*history, {"role": "user", "content": json.dumps(pair, ensure_ascii=False)}]
        instruction = INSTRUCTIONS + (
            "\nThis is a fixed-reply evaluation. The final user message is a JSON evaluation pair, not a new conversation. "
            "Copy assistantReply exactly to the text field and choose emotion metadata for that exact reply to userMessage."
        )
        try:
            reply = await asyncio.wait_for(provider.reply(messages, instruction, fixed_reply=pair["assistantReply"]), timeout=24)
            if reply.text != pair["assistantReply"]:
                raise ProviderError("고정 답변이 달라졌어요.", category="parsing", attempts=reply.attempts)
        except (ProviderError, asyncio.TimeoutError) as error:
            failure = error if isinstance(error, ProviderError) else ProviderError("", category="timeout")
            return {"error": "baseline_error", "category": failure.category, "upstreamStatus": failure.upstream_status,
                    "attempts": failure.attempts, "diagnostic": failure.diagnostic,
                    "latencyMs": round((monotonic() - began) * 1000)}
        return {**reply.cue.model_dump(by_alias=True), "latencyMs": round((monotonic() - began) * 1000),
                "attempts": reply.attempts, "usage": reply.usage}

    async def challenger():
        try:
            return await jev.decide(context)
        except JevError as error:
            return {"error": error.code, "latencyMs": error.latency_ms}

    if jev_only:
        llm, decision = None, await challenger()
    elif gpt_only:
        llm, decision = await baseline(), None
    else:
        llm, decision = await asyncio.gather(baseline(), challenger())
    return {"scenarioId": scenario["id"], "llm": llm, "jev": decision, "endToEndMs": round((monotonic() - started) * 1000)}
