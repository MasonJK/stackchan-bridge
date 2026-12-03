"""Speech settings, CUDA refusal, and the optional loopback transcriber. No audio is written."""

from os import cpu_count
from pathlib import Path
import socket
from threading import Thread
from time import sleep

from fastapi.testclient import TestClient
import httpx
import pytest
import uvicorn

from v2.app import create_app
from v2.local_stt import KoreanSpeech, SpeechError, load_options, transcribe_options
from v2.providers import Settings
from v2.stt_config import SttConfigError, SttSettings, network_scope
from v2.stt_remote import RemoteTranscriber, transcribe_remote
from v2.stt_server import create_stt_app, resolve_bind

BASE = "http://127.0.0.1:8766"
ROOT = Path(__file__).resolve().parents[1]


def form(**changes):
    payload = {
        "model": "base", "device": "cpu", "computeType": "int8", "languageFixed": True,
        "initialPrompt": "", "beamSize": 3, "vad": True, "backend": "local",
        "host": "127.0.0.1", "port": 8770, "allowRemote": False,
    }
    payload.update(changes)
    return payload


def test_defaults_match_the_previous_cpu_base_call():
    settings = SttSettings()
    assert settings.model == "base"
    assert load_options(settings, local_only=True) == {
        "device": "cpu", "compute_type": "int8", "local_files_only": True,
        "cpu_threads": min(4, cpu_count() or 1),
    }
    assert transcribe_options(settings) == {
        "language": "ko", "beam_size": 3, "vad_filter": True, "condition_on_previous_text": False,
    }
    assert "initial_prompt" not in transcribe_options(settings)


def test_korean_options_change_only_the_requested_fields():
    settings = SttSettings(language_fixed=False, initial_prompt="스택찬", beam_size=5, vad=False)
    options = transcribe_options(settings)
    assert options["language"] is None
    assert options["initial_prompt"] == "스택찬"
    assert options["beam_size"] == 5
    assert options["vad_filter"] is False
    assert options["condition_on_previous_text"] is False
    cuda = load_options(SttSettings(device="cuda", compute_type="float16"), local_only=True)
    assert cuda == {"device": "cuda", "compute_type": "float16", "local_files_only": True}


def test_env_and_invalid_values(monkeypatch):
    monkeypatch.setenv("STACKCHAN_STT_MODEL", "large-v3")
    monkeypatch.setenv("STACKCHAN_STT_DEVICE", "cuda")
    monkeypatch.setenv("STACKCHAN_STT_COMPUTE", "float16")
    monkeypatch.setenv("STACKCHAN_STT_LANGUAGE", "auto")
    monkeypatch.setenv("STACKCHAN_STT_BEAM", "4")
    monkeypatch.setenv("STACKCHAN_STT_VAD", "0")
    monkeypatch.setenv("STACKCHAN_STT_BACKEND", "local")
    settings = SttSettings.from_env()
    assert settings.model == "large-v3"
    assert settings.device == "cuda"
    assert settings.compute_type == "float16"
    assert settings.language_fixed is False
    assert settings.beam_size == 4
    assert settings.vad is False
    monkeypatch.setenv("STACKCHAN_STT_MODEL", "huge")
    with pytest.raises(SttConfigError):
        SttSettings.from_env()


def test_cuda_unavailable_is_an_error_and_does_not_switch_to_cpu(monkeypatch):
    monkeypatch.setattr("v2.local_stt.cuda_device_count", lambda: 0)
    monkeypatch.setattr("v2.local_stt.expose_cuda_libraries", lambda: False)
    speech = KoreanSpeech(Path("unused"), SttSettings(device="cuda", compute_type="float16"))
    with pytest.raises(SpeechError, match="CPU로 자동 전환하지는 않아요") as caught:
        speech.prepare()
    assert caught.value.status == 503
    assert speech.model is None


def test_cuda_library_error_uses_the_same_message(monkeypatch):
    import sys
    import types

    monkeypatch.setattr("v2.local_stt.cuda_device_count", lambda: 1)
    monkeypatch.setattr("v2.local_stt.expose_cuda_libraries", lambda: True)
    faster = types.ModuleType("faster_whisper")

    class WhisperModel:
        def __init__(self, *_args, **_kwargs):
            raise RuntimeError("Could not locate cublas64_12.dll")

    faster.WhisperModel = WhisperModel
    runtime = types.ModuleType("onnxruntime")
    runtime.disable_telemetry_events = lambda: None
    monkeypatch.setitem(sys.modules, "faster_whisper", faster)
    monkeypatch.setitem(sys.modules, "onnxruntime", runtime)
    speech = KoreanSpeech(Path("."), SttSettings(device="cuda", compute_type="float16"))
    with pytest.raises(SpeechError, match="STACKCHAN_STT_DEVICE=cpu"):
        speech.prepare()


def test_settings_round_trip_hides_the_token_and_blocks_non_loopback():
    with TestClient(create_app(Settings(mock=True), stt_settings=SttSettings()), base_url=BASE) as client:
        current = client.get("/api/speech/settings").json()
        assert current["model"] == "base"
        assert current["device"] == "cpu"
        assert current["computeType"] == "int8"
        assert current["languageFixed"] is True
        assert current["beamSize"] == 3
        assert current["vad"] is True
        assert current["backend"] == "local"
        assert current["host"] == "127.0.0.1"
        assert current["allowRemote"] is False
        assert "token" not in current
        refused = client.post("/api/speech/settings", json=form(
            backend="remote", host="10.0.0.8", allowRemote=False, token="lab-token",
        ))
        assert refused.status_code == 422
        assert "127.0.0.1" in refused.json()["detail"]
        assert client.get("/api/speech/settings").json()["backend"] == "local"
        public = client.post("/api/speech/settings", json=form(
            backend="remote", host="8.8.8.8", allowRemote=True, token="lab-token",
        ))
        assert public.status_code == 422
        missing = client.post("/api/speech/settings", json=form(
            backend="remote", host="10.0.0.8", allowRemote=True,
        ))
        assert missing.status_code == 422
        cuda = client.post("/api/speech/settings", json=form(
            model="small", device="cuda", computeType="float16", initialPrompt="스택찬",
        ))
        assert cuda.status_code == 200
        assert cuda.json()["device"] == "cuda"
        assert "CUDA" in cuda.json()["deviceError"]
        assert "자동 전환하지는 않아요" in cuda.json()["deviceError"]
        applied = client.post("/api/speech/settings", json=form(
            backend="remote", host="10.0.0.8", allowRemote=True, token="lab-token",
        ))
        assert applied.status_code == 200
        body = applied.json()
        assert body["backend"] == "remote"
        assert body["tokenConfigured"] is True
        assert body["deviceError"] == ""
        assert "lab-token" not in applied.text


def test_sources_do_not_persist_audio():
    for name in ("stt_remote.py", "stt_server.py", "local_stt.py", "speech_runtime.py"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "write_bytes" not in text
        assert "NamedTemporaryFile" not in text
    script = (ROOT / "web" / "voice-timing.js").read_text(encoding="utf-8")
    assert "localStorage" not in script
    assert "sessionStorage" not in script
    assert "indexedDB" not in script


def test_bind_policy_refuses_public_and_unauthenticated_lan():
    assert resolve_bind("127.0.0.1", allow_lan=False, token="") == "127.0.0.1"
    assert resolve_bind("192.168.0.20", allow_lan=True, token="secret") == "192.168.0.20"
    assert network_scope("10.1.2.3") == "lan"
    assert network_scope("8.8.8.8") == "public"
    with pytest.raises(SystemExit):
        resolve_bind("192.168.0.20", allow_lan=False, token="secret")
    with pytest.raises(SystemExit):
        resolve_bind("192.168.0.20", allow_lan=True, token="")
    with pytest.raises(SystemExit):
        resolve_bind("8.8.8.8", allow_lan=True, token="secret")
    with pytest.raises(SystemExit):
        resolve_bind("0.0.0.0", allow_lan=True, token="secret")


def test_remote_client_does_not_follow_redirects_or_write_audio(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.host, request.content))
        return httpx.Response(302, headers={"location": "http://203.0.113.9/v1/transcribe"})

    settings = SttSettings(backend="remote", host="127.0.0.1", port=9)
    with httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False) as client:
        with pytest.raises(SpeechError):
            transcribe_remote(settings, b"not-stored", "audio/webm", client=client)
    assert calls == [("127.0.0.1", b"not-stored")]
    assert list(tmp_path.iterdir()) == []
    with pytest.raises(SttConfigError):
        transcribe_remote(
            SttSettings(backend="remote", host="10.0.0.8"), b"not-stored", "audio/webm",
            client=httpx.Client(transport=httpx.MockTransport(handler)),
        )
    assert len(calls) == 1


def test_reference_server_requires_the_token_and_keeps_audio_in_memory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    seen = {}

    def transcriber(recording: bytes) -> str:
        seen["audio"] = recording
        return "루프백 문장"

    app = create_stt_app(transcriber, token="lab-token")
    with TestClient(app, base_url="http://127.0.0.1:8770") as client:
        assert client.get("/health").json() == {"ok": True}
        refused = client.post("/v1/transcribe", content=b"nope", headers={"Content-Type": "audio/webm"})
        assert refused.status_code == 401
        accepted = client.post("/v1/transcribe", content=b"fake-webm", headers={
            "Content-Type": "audio/webm", "Authorization": "Bearer lab-token",
        })
        assert accepted.json() == {"text": "루프백 문장"}
    assert seen["audio"] == b"fake-webm"
    assert list(tmp_path.iterdir()) == []


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_v2_forwards_one_utterance_to_a_loopback_server(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    seen = {}

    def transcriber(recording: bytes) -> str:
        seen["audio"] = bytes(recording)
        return "실험실 문장"

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(
        create_stt_app(transcriber, token="lab-token"),
        host="127.0.0.1", port=port, log_level="error", access_log=False,
    ))
    thread = Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(50):
            if server.started:
                break
            sleep(0.05)
        else:
            pytest.fail("loopback STT server did not start")
        settings = SttSettings(backend="remote", host="127.0.0.1", port=port, token="lab-token")
        with TestClient(create_app(Settings(mock=True), stt_settings=settings), base_url=BASE) as client:
            assert client.get("/api/speech/status").json() == {"korean_ready": True}
            response = client.post("/api/speech/transcribe", content=b"utterance", headers={
                "Content-Type": "audio/webm", "Origin": BASE,
            })
            assert response.status_code == 200
            assert response.json()["text"] == "실험실 문장"
            assert response.json()["inferenceMs"] >= 0
        assert seen["audio"] == b"utterance"
        assert list(tmp_path.iterdir()) == []
        plain = RemoteTranscriber(SttSettings(backend="remote", host="127.0.0.1", port=port))
        with pytest.raises(SpeechError, match="토큰"):
            plain.transcribe(b"again", "audio/webm")
    finally:
        server.should_exit = True
        thread.join(5)
