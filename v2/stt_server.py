"""Reference Whisper server for a lab PC. It keeps each recording in memory.

Run it yourself later. StackChan does not start this process, and the default
bind address is loopback. See docs/stt-remote.md before using any other address.
"""

import argparse
from hmac import compare_digest
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from .local_stt import AUDIO_CONTENT_TYPES, MAX_AUDIO_BYTES, SpeechError


def resolve_bind(host: str, *, allow_lan: bool, token: str) -> str:
    from .stt_config import clean_host, network_scope

    cleaned = clean_host(host)
    scope = network_scope(cleaned)
    if scope == "loopback":
        return cleaned
    if scope == "unspecified":
        raise SystemExit("Refusing 0.0.0.0 and ::. Bind a loopback or one LAN address, and do not publish it.")
    if not allow_lan:
        raise SystemExit(
            "Refusing a non-loopback bind. Pass --allow-lan only on a trusted LAN or VPN, with a token."
        )
    if not token:
        raise SystemExit("A non-loopback bind requires --token. Do not expose this server without one.")
    if scope == "public":
        raise SystemExit("Refusing a public address. Use loopback, a private LAN address, or a VPN address.")
    return cleaned


def create_stt_app(transcriber, *, token: str = "") -> FastAPI:
    app = FastAPI(title="StackChan STT", docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/health")
    async def health() -> dict[str, bool]:
        return {"ok": True}

    @app.post("/v1/transcribe")
    async def transcribe(request: Request) -> JSONResponse:
        if token:
            supplied = request.headers.get("authorization", "")
            expected = f"Bearer {token}"
            if not compare_digest(supplied, expected):
                raise HTTPException(401, "받아쓰기 토큰이 필요해요.")
        content_type = request.headers.get("content-type", "").split(";", 1)[0].lower()
        if content_type not in AUDIO_CONTENT_TYPES:
            raise HTTPException(415, "지원되는 녹음 형식이 필요해요.")
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_AUDIO_BYTES:
                raise HTTPException(413, "녹음이 너무 길어요.")
            body.extend(chunk)
        if not body:
            raise HTTPException(422, "녹음된 음성이 없어요.")
        try:
            text = await run_in_threadpool(transcriber, bytes(body))
        except SpeechError as error:
            raise HTTPException(error.status, str(error)) from error
        if not isinstance(text, str) or not text.strip():
            raise HTTPException(422, "한국어 문장을 인식하지 못했어요.")
        return JSONResponse({"text": text.strip()})

    return app


def main() -> None:
    from dotenv import load_dotenv

    from .stt_config import SttSettings

    load_dotenv(Path(__file__).with_name(".env"))
    settings = SttSettings.from_env()
    parser = argparse.ArgumentParser(description="Reference in-memory Whisper server for a trusted LAN or VPN.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=settings.port)
    parser.add_argument("--token", default=settings.token)
    parser.add_argument("--allow-lan", action="store_true", default=settings.allow_remote)
    args = parser.parse_args()
    host = resolve_bind(args.host, allow_lan=args.allow_lan, token=args.token)
    from .local_stt import KoreanSpeech, model_path

    speech = KoreanSpeech(model_path(settings, local_only=True), settings)

    def transcribe_bytes(recording: bytes) -> str:
        return speech.transcribe(recording)

    uvicorn.run(
        create_stt_app(transcribe_bytes, token=args.token),
        host=host, port=args.port, proxy_headers=False, access_log=False,
    )


if __name__ == "__main__":
    main()
