"""Choose the local model or the optional remote transcriber."""

from .local_stt import installed_korean_speech
from .stt_config import SttConfigError, SttSettings
from .stt_remote import RemoteTranscriber


def call_transcribe(recognizer, recording: bytes, content_type: str) -> str:
    method = recognizer.transcribe
    code = getattr(method, "__code__", None)
    if code is not None and code.co_argcount >= 3:
        return method(recording, content_type)
    return method(recording)


def resolve_speech(settings: SttSettings):
    if settings.backend != "remote":
        return installed_korean_speech(settings), ""
    try:
        settings.require_remote_target()
    except SttConfigError as error:
        return None, str(error)
    return RemoteTranscriber(settings), ""
