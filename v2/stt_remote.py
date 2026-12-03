"""Forward one utterance to a Whisper server. The bytes stay in memory."""

import httpx

from .local_stt import SpeechError
from .stt_config import SttSettings


def transcribe_remote(
    settings: SttSettings, recording: bytes, content_type: str, *, client: httpx.Client,
) -> str:
    settings.require_remote_target()
    headers = {"Content-Type": content_type}
    if settings.token:
        headers["Authorization"] = f"Bearer {settings.token}"
    try:
        response = client.post(settings.transcribe_url(), content=recording, headers=headers)
    except httpx.HTTPError as error:
        raise SpeechError(
            f"{settings.host}:{settings.port} 의 받아쓰기 서버에 연결하지 못했어요. 주소와 실행 여부를 확인하세요.",
            502,
        ) from error
    if response.status_code == 401:
        raise SpeechError("받아쓰기 서버가 토큰을 거절했어요.", 401)
    if response.status_code >= 400:
        raise SpeechError("다른 PC의 받아쓰기가 실패했어요. 서버 창의 안내를 확인하세요.", 502)
    try:
        payload = response.json()
    except ValueError as error:
        raise SpeechError("받아쓰기 서버의 응답을 읽지 못했어요.", 502) from error
    text = payload.get("text") if isinstance(payload, dict) else None
    if not isinstance(text, str) or not text.strip():
        raise SpeechError("다른 PC가 한국어 문장을 비워서 보냈어요.", 422)
    return text.strip()


class RemoteTranscriber:
    """HTTP client. It does not write the recording."""

    def __init__(self, settings: SttSettings):
        self.settings = settings

    def transcribe(self, recording: bytes, content_type: str = "audio/webm") -> str:
        timeout = httpx.Timeout(30, connect=3)
        with httpx.Client(timeout=timeout, follow_redirects=False) as client:
            return transcribe_remote(self.settings, recording, content_type, client=client)
