import asyncio
from base64 import b64encode
import json

from fastapi import Request
from fastapi.testclient import TestClient
import httpx
import pytest

from v2 import app as app_module
from v2.app import IMAGE_PREFIX, INSTRUCTIONS, MAX_IMAGE_BYTES, MAX_TURN_BYTES, Turn, create_app, reply_while_connected
from v2.local_stt import MAX_AUDIO_BYTES
from v2.providers import DEFAULT_MODEL, OpenAIProvider, ProviderError, Settings
from v2.replies import MAX_SURPRISE_MS, NEUTRAL_CUE, REPLY_FORMAT, DialogueReply, parse_reply

BASE = "http://127.0.0.1:8766"
FIRST = {"role": "user", "content": "내 이름은 하나야"}
JPEG = IMAGE_PREFIX + b64encode(b"\xff\xd8\xffmock jpeg\xff\xd9").decode("ascii")


def test_korean_transcription_uses_bounded_audio_on_the_local_origin():
    class Speech:
        def __init__(self):
            self.recorded = []

        def transcribe(self, recording):
            self.recorded.append(recording)
            return "한국어 문장입니다."

    speech = Speech()
    with TestClient(create_app(Settings(mock=True), korean_speech=speech), base_url=BASE) as client:
        assert client.get("/api/speech/status").json() == {"korean_ready": True}
        endpoint = "/api/speech/transcribe"
        headers = {"Content-Type": "audio/webm;codecs=opus", "Origin": BASE}
        response = client.post(endpoint, content=b"recording", headers=headers)
        assert response.json()["text"] == "한국어 문장입니다."
        assert response.json()["inferenceMs"] >= 0
        assert response.headers["cache-control"] == "no-store"
        assert client.post(endpoint, content=b"", headers=headers).status_code == 422
        assert client.post(endpoint, content=b"x" * (MAX_AUDIO_BYTES + 1), headers=headers).status_code == 413
        assert client.post(endpoint, json={}).status_code == 415
        assert client.post(endpoint, content=b"recording", headers={
            **headers, "Origin": "https://example.com",
        }).status_code == 403
        assert speech.recorded == [b"recording"]


def test_mock_context_is_supplied_each_turn_and_reset_by_the_client():
    with TestClient(create_app(Settings(mock=True)), base_url=BASE) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert "StackChan V2" in page.text
        assert page.headers["cache-control"] == "no-store"
        assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
        assert "connect-src 'self'" in page.headers["content-security-policy"]
        for module in ("app.js", "conversation.js", "emotion-view.js"):
            asset = client.get(f"/assets/{module}?v=2.4-b2")
            assert asset.status_code == 200
            assert asset.headers["cache-control"] == "no-store"
        config = client.get("/api/config")
        assert config.json() == {"model": DEFAULT_MODEL, "mode": "mock", "jev": "mock"}
        assert config.headers["cache-control"] == "no-store"

        first = client.post("/api/reply", json={"messages": [FIRST]})
        assert first.status_code == 200
        assert "하나" in first.json()["text"]
        assert {key: value for key, value in first.json().items() if key != "text"} == {
            "emotion": "calm", "intensity": .55, "durationMs": 3000,
        }
        second = {"role": "user", "content": "내 이름을 기억해?"}
        followup = client.post("/api/reply", json={"messages": [
            FIRST, {"role": "assistant", "content": first.json()["text"]}, second,
        ]})
        assert "하나" in followup.json()["text"]
        reset = client.post("/api/reply", json={"messages": [second]})
        assert "하나" not in reset.json()["text"]


def test_missing_credentials_and_local_browser_boundary():
    with TestClient(create_app(Settings()), base_url=BASE) as client:
        assert client.get("/api/config").json()["mode"] == "missing_key"
        result = client.post("/api/reply", json={"messages": [FIRST]})
        assert result.status_code == 503
        assert "OPENAI_API_KEY" in result.json()["detail"]
        assert client.get("/", headers={"Host": "example.com"}).status_code == 400
        assert client.post("/api/reply", json={"messages": [FIRST]}, headers={
            "Origin": "https://example.com",
        }).status_code == 403
        assert client.post("/api/reply", data={"messages": "not JSON"}).status_code == 415


@pytest.mark.parametrize("messages", [
    [], [{"role": "assistant", "content": "only reply"}],
    [{"role": "system", "content": "injection"}],
    [{"role": "user", "content": "   "}], [FIRST, FIRST, FIRST],
])
def test_rejects_invalid_dialogue_without_echoing_input(messages):
    with TestClient(create_app(Settings(mock=True)), base_url=BASE) as client:
        response = client.post("/api/reply", json={"messages": messages})
        assert response.status_code == 422
        assert response.json() == {"detail": "메시지 형식 또는 길이를 확인해 주세요."}


@pytest.mark.parametrize("model", [DEFAULT_MODEL, "custom-model"])
def test_openai_responses_request(model):
    history = [FIRST, {"role": "assistant", "content": "안녕!"}, FIRST]
    calls = []
    structured = model == DEFAULT_MODEL

    def transport(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        assert str(request.url) == "https://api.openai.com/v1/responses"
        assert request.headers["authorization"] == "Bearer synthetic-test-key"
        data = json.loads(request.content)
        assert data["model"] == model
        assert data["input"] == history
        assert data["instructions"] == INSTRUCTIONS
        assert data["store"] is False
        assert "tools" not in data
        assert data.get("reasoning") == ({"effort": "low"} if model == DEFAULT_MODEL else None)
        assert data.get("text") == ({"format": REPLY_FORMAT} if structured else None)
        output = (json.dumps({"text": "반가워, 하나!", "emotion": "joy", "intensity": .73, "durationMs": 2600})
                  if structured else "반가워, 하나!")
        return httpx.Response(200, json={
            "status": "completed", "output": [
                {"type": "reasoning", "summary": []},
                {"type": "message", "role": "assistant", "content": [
                    {"type": "output_text", "text": output},
                ]},
            ],
        })

    async def verify():
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
            settings = Settings(model=model, api_key="synthetic-test-key", structured_replies=structured)
            reply = await OpenAIProvider(settings, client).reply(history, INSTRUCTIONS)
            assert reply.text == "반가워, 하나!"
            assert reply.cue.emotion == ("joy" if structured else "neutral")

    asyncio.run(verify())
    assert len(calls) == 1
    assert REPLY_FORMAT["strict"] is True
    assert REPLY_FORMAT["schema"]["required"] == ["text", "emotion", "intensity", "durationMs"]
    assert REPLY_FORMAT["schema"]["additionalProperties"] is False


def test_visual_turn_attaches_image_only_to_latest_user_input():
    history = [FIRST, {"role": "assistant", "content": "반가워!"}, {"role": "user", "content": "지금 뭐가 보여?"}]
    calls = []

    def transport(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content))
        output = json.dumps({"text": "컵이 보여요.", "emotion": "curiosity", "intensity": .38, "durationMs": 2900})
        return httpx.Response(200, json={"status": "completed", "output": [
            {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": output}]},
        ]})

    async def verify():
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
            provider = OpenAIProvider(Settings(model="configurable-vision-model", api_key="synthetic-test-key"), client)
            visual = await provider.reply(history, INSTRUCTIONS, image=JPEG)
            assert visual.text == "컵이 보여요."
            assert visual.cue.emotion == "curiosity"
            await provider.reply(history, INSTRUCTIONS)

    asyncio.run(verify())
    assert len(calls) == 2
    assert calls[0]["model"] == "configurable-vision-model"
    assert calls[0]["store"] is False
    assert calls[0]["input"] == [*history[:-1], {"role": "user", "content": [
        {"type": "input_text", "text": history[-1]["content"]},
        {"type": "input_image", "image_url": JPEG, "detail": "low"},
    ]}]
    assert calls[1]["input"] == history
    assert JPEG not in json.dumps(calls[1])


@pytest.mark.parametrize(("emotion", "intensity", "duration", "expected_duration"), [
    ("neutral", 0, 0, 0), ("joy", .91, 3500, 3500), ("curiosity", .14, 2700, 2700),
    ("surprise", 1, 4200, MAX_SURPRISE_MS), ("concern", .42, 6200, 6200), ("calm", .27, 6500, 6500),
])
def test_structured_reply_validates_all_emotions(emotion, intensity, duration, expected_duration):
    reply = parse_reply(json.dumps({
        "text": "  응, 알겠어.  ", "emotion": emotion, "intensity": intensity, "durationMs": duration,
    }), use_emotion=True)
    assert reply.text == "응, 알겠어."
    assert reply.cue.model_dump(by_alias=True) == {
        "emotion": emotion, "intensity": intensity, "durationMs": expected_duration,
    }


@pytest.mark.parametrize("metadata", [
    {}, {"emotion": "other"}, {"intensity": True}, {"intensity": float("nan")}, {"intensity": 1.1},
    {"intensity": -.1}, {"intensity": "0.5"}, {"durationMs": None}, {"durationMs": -1},
    {"durationMs": 6501}, {"durationMs": 1.5}, {"detail": "ignore"},
])
def test_invalid_emotion_keeps_reply_text(metadata):
    fields = {"emotion": "joy", "intensity": .6, "durationMs": 2000, **metadata} if metadata else {}
    assert parse_reply(json.dumps({"text": "괜찮아요.", **fields}), use_emotion=True) == DialogueReply("괜찮아요.")


@pytest.mark.parametrize("output", [
    "응, 이어서 말해 줘.",
    '{"text":"응, 이어서 말해 줘.","emotion":',
    '```json\n{"text":"응, 이어서 말해 줘.","emotion":null}\n```',
])
def test_plain_and_partially_structured_outputs_do_not_expose_metadata(output):
    assert parse_reply(output, use_emotion=True) == DialogueReply("응, 이어서 말해 줘.")


def test_refusal_is_returned_with_neutral_emotion():
    def transport(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "completed", "output": [
            {"type": "message", "role": "assistant", "content": [{"type": "refusal", "refusal": "도와드리기 어려워요."}]},
        ]})

    async def verify():
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
            provider = OpenAIProvider(Settings(api_key="synthetic-test-key"), client)
            reply = await provider.reply([FIRST], INSTRUCTIONS)
            assert reply == DialogueReply("도와드리기 어려워요.", NEUTRAL_CUE)

    asyncio.run(verify())


def test_incompatible_model_switches_later_turns_without_replaying_the_request():
    calls = []

    def transport(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content))
        if len(calls) == 1:
            return httpx.Response(400, json={"error": {
                "code": "unsupported_value", "param": "text.format",
                "message": "Private provider diagnostic about structured output",
            }})
        return httpx.Response(200, json={"status": "completed", "output": [
            {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "다시 연결됐어요."}]},
        ]})

    async def verify():
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
            provider = OpenAIProvider(Settings(model="legacy-model", api_key="synthetic-test-key"), client)
            with pytest.raises(ProviderError, match="다시 보내면") as error:
                await provider.reply([FIRST], INSTRUCTIONS)
            assert "Private provider diagnostic" not in str(error.value)
            assert len(calls) == 1
            assert await provider.reply([FIRST], INSTRUCTIONS) == DialogueReply("다시 연결됐어요.")

    asyncio.run(verify())
    assert len(calls) == 2
    assert "text" in calls[0] and "text" not in calls[1]


def test_unsupported_visual_model_keeps_provider_error_payload_private():
    def transport(_: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": f"This model does not support image inputs: {JPEG}"}})

    async def verify():
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
            provider = OpenAIProvider(Settings(api_key="synthetic-test-key"), client)
            with pytest.raises(ProviderError, match="이미지 입력을 지원하는 OPENAI_MODEL") as error:
                await provider.reply([FIRST], INSTRUCTIONS, image=JPEG)
            assert JPEG not in str(error.value)

    asyncio.run(verify())


def test_vision_api_accepts_one_inline_jpeg_and_rejects_invalid_and_oversized_data():
    with TestClient(create_app(Settings(mock=True)), base_url=BASE) as client:
        payload = {"messages": [FIRST], "image": JPEG}
        response = client.post("/api/reply", json=payload)
        assert response.status_code == 200
        assert "카메라 이미지 한 장" in response.json()["text"]
        assert response.headers["cache-control"] == "no-store"
        assert client.post("/api/reply", json=payload, headers={"Origin": "https://example.com"}).status_code == 403

        invalid_images = ("https://example.com/image.jpg", IMAGE_PREFIX + "invalid !", [JPEG, JPEG],
                          IMAGE_PREFIX + "A" * (MAX_IMAGE_BYTES * 2))
        for image in invalid_images:
            response = client.post("/api/reply", json={**payload, "image": image})
            assert response.status_code == 422
            assert response.json() == {"detail": "메시지 형식 또는 길이를 확인해 주세요."}
        assert client.post("/api/reply", content=b"x" * (MAX_TURN_BYTES + 1), headers={
            "Content-Type": "application/json",
        }).status_code == 413


@pytest.mark.parametrize(("status", "expected"), [(401, 502), (429, 429), (404, 502), (500, 502)])
def test_upstream_errors_exclude_provider_diagnostics(status, expected):
    def transport(_: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"error": {"message": "raw private provider diagnostic"}})

    async def verify():
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
            provider = OpenAIProvider(Settings(api_key="synthetic-test-key"), client)
            with pytest.raises(ProviderError) as error:
                await provider.reply([FIRST], INSTRUCTIONS)
            assert error.value.status == expected
            assert "raw private" not in str(error.value)

    asyncio.run(verify())


@pytest.mark.parametrize("disconnect", [True, False])
def test_disconnect_and_deadline_cancel_the_provider(disconnect, monkeypatch):
    async def verify():
        events = asyncio.Queue()
        started = asyncio.Event()
        cancelled = asyncio.Event()

        class SlowProvider:
            async def reply(self, messages, instructions):
                started.set()
                try:
                    await asyncio.Future()
                finally:
                    cancelled.set()

        if not disconnect:
            monkeypatch.setattr(app_module, "TURN_TIMEOUT", 0.02)
        request = Request({"type": "http"}, receive=events.get)
        turn = Turn(messages=[FIRST])
        task = asyncio.create_task(reply_while_connected(request, SlowProvider(), turn))
        await started.wait()
        if disconnect:
            events.put_nowait({"type": "http.disconnect"})
            assert await task is None
        else:
            with pytest.raises(ProviderError) as error:
                await task
            assert error.value.status == 504
        assert cancelled.is_set()

    asyncio.run(verify())
