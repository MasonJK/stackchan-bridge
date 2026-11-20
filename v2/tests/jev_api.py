import asyncio
import json

import httpx
import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from v2.app import SCENARIOS, create_app, run_while_connected
from v2.jev import BEHAVIORS, EMOTIONS, ENDPOINT, MODEL, DecisionContext, JevDecisionProvider, JevError, normalize_decision
from v2.providers import OpenAIProvider, Settings
from v2.tests.api import BASE, FIRST


TURN = {
    "mode": "shadow", "interaction": "GENERATING", "userMessage": "졸업했어!",
    "assistantReply": "정말 축하해!", "faceDetected": True,
}
EVENT = {"mode": "shadow", "interaction": "IDLE", "event": "person_detected", "faceDetected": True}


def upstream(emotion="joy", behavior="nod", confidence=.9, score=2.8):
    return {"answers": {
        "emotion": {"type": "choice", "choice": emotion, "confidence": confidence, "probabilities": {emotion: .85}},
        "behavior": {"type": "choice", "choice": behavior, "confidence": confidence, "probabilities": {behavior: .84}},
        "emotion_intensity": {"type": "score", "score": score},
        "behavior_intensity": {"type": "score", "score": 3.9},
        "react": {"type": "noul", "noul": .23},
    }, "usage": {"input_tokens": 42, "output_tokens": 12, "cost": .0001}}


@pytest.mark.parametrize("emotion", list(EMOTIONS))
def test_all_emotions_score_and_bounded_duration(emotion):
    result = normalize_decision(upstream(emotion), DecisionContext(**TURN), 87)
    assert result["prediction"]["emotion"] == result["decision"]["emotion"] == emotion
    assert result["decision"]["emotionIntensity"] == pytest.approx(.7)
    assert result["decision"]["behaviorIntensity"] == .8
    assert result["confidence"] == {"emotion": .9, "behavior": .9}
    assert result["latencyMs"] == 87
    assert result["usage"]["input_tokens"] == 42
    if emotion == "surprise":
        assert result["decision"]["durationMs"] == 1100


@pytest.mark.parametrize("behavior", list(BEHAVIORS))
def test_all_gestures_are_independent_of_emotion(behavior):
    result = normalize_decision(upstream(behavior=behavior), DecisionContext(**TURN), 10)
    assert result["decision"]["behavior"] == behavior
    assert result["decision"]["emotion"] == "joy"
    assert result["decision"]["behaviorIntensity"] == (0 if behavior == "none" else .8)


def test_joint_rules_preserve_prediction_and_suppress_unneeded_gestures():
    context = DecisionContext(**TURN)
    conflict = normalize_decision(upstream("concern", "small_reaction"), context, 0)
    assert conflict["prediction"]["behavior"] == "small_reaction"
    assert conflict["decision"]["behavior"] == "none"
    assert conflict["decision"]["emotion"] == "concern"
    assert "gesture_suppressed" in conflict["adjustments"]

    no_face = normalize_decision(upstream(behavior="look_at_user"), context.model_copy(update={"faceDetected": False}), 0)
    assert no_face["decision"]["behavior"] == "none"
    low_confidence = normalize_decision(upstream(confidence=.2), context, 0)
    assert low_confidence["decision"]["emotion"] == "neutral"
    assert low_confidence["decision"]["emotionIntensity"] == 0
    assert low_confidence["decision"]["behavior"] == "none"

    event = normalize_decision(upstream(), DecisionContext(**EVENT), 0)
    assert event["reactionProbability"] == .23
    assert event["decision"]["behavior"] == "none"
    assert "event_suppressed" in event["adjustments"]


@pytest.mark.parametrize(("field", "change"), [
    ("emotion", {"choice": "angry"}), ("behavior", {"choice": "run"}),
    ("emotion", {"confidence": 1.3}), ("emotion_intensity", {"score": 4.1}),
    ("behavior_intensity", {"score": "2"}), ("behavior", {"type": "refusal"}),
    ("emotion", {"probabilities": {"joy": .2, "calm": .8}}),
])
def test_rejects_bad_decision_fields(field, change):
    payload = upstream()
    payload["answers"][field].update(change)
    with pytest.raises(ValueError):
        normalize_decision(payload, DecisionContext(**TURN), 0)


@pytest.mark.parametrize("kind", ["ok", "event", "auth", "timeout", "invalid"])
def test_openrouter_wire_format_single_call_and_safe_errors(kind):
    calls = []

    def transport(request):
        calls.append(json.loads(request.content))
        assert str(request.url) == ENDPOINT
        assert request.headers["Authorization"] == "Bearer synthetic-key"
        if kind == "auth":
            return httpx.Response(401, json={"error": {"message": "upstream private detail"}})
        if kind == "timeout":
            raise httpx.ReadTimeout("upstream private detail", request=request)
        return httpx.Response(200, json=upstream() if kind != "invalid" else {"answers": []})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            provider = JevDecisionProvider(http, api_key="synthetic-key")
            context = DecisionContext(**(EVENT if kind == "event" else TURN))
            if kind in ("auth", "timeout", "invalid"):
                with pytest.raises(JevError) as failure:
                    await provider.decide(context)
                assert failure.value.code == {"auth": "authentication", "timeout": "timeout", "invalid": "invalid_response"}[kind]
                assert "upstream private" not in str(failure.value)
            else:
                assert (await provider.decide(context))["prediction"]["emotion"] == "joy"

    asyncio.run(run())
    assert len(calls) == 1
    payload = calls[0]
    assert payload["model"] == MODEL
    assert not {"mode", "image", "emotion", "intensity"} & payload["state"].keys()
    assert payload["questions"]["emotion"]["type"] == "choice"
    assert payload["questions"]["behavior"]["type"] == "choice"
    assert len(payload["questions"]["emotion_intensity"]["criteria"]) == 5
    assert ("react" in payload["questions"]) is (kind == "event")
    if kind == "event":
        assert payload["questions"]["react"]["type"] == "noul"
        assert "userMessage" not in payload["state"]


def test_explicit_decisions_boundary_and_event_cooldown():
    class Provider:
        mode = "mock"
        calls = []

        async def decide(self, context):
            self.calls.append(context)
            return normalize_decision(upstream(), context, 0)

    provider = Provider()
    with TestClient(create_app(Settings(mock=True), jev=provider), base_url=BASE) as client:
        assert client.post("/api/reply", json={"messages": [FIRST]}).status_code == 200
        assert provider.calls == []
        for extra in ({"mode": "llm"}, {"image": "jpeg"}, {"gptEmotion": "joy"}):
            assert client.post("/api/jev/decision", json={**TURN, **extra}).status_code == 422
        assert client.post("/api/jev/decision", json={**EVENT, "mode": "active"}).status_code == 422
        assert client.post("/api/jev/decision", json={**EVENT, "interaction": "GENERATING"}).status_code == 422
        assert client.post("/api/jev/decision", json=TURN, headers={"Origin": "https://example.com"}).status_code == 403
        assert provider.calls == []
        assert client.post("/api/jev/decision", json=TURN).status_code == 200
        assert client.post("/api/jev/decision", json=EVENT).status_code == 200
        limited = client.post("/api/jev/decision", json={**EVENT, "event": "person_left"})
        assert limited.status_code == 429
        assert limited.json() == {"error": "cooldown"}
        assert [call.event for call in provider.calls] == ["reply", "person_detected"]


def test_cancel_disconnected_decision():
    async def run():
        incoming = asyncio.Queue()
        started = asyncio.Event()
        cancelled = asyncio.Event()

        async def pending():
            started.set()
            try:
                await asyncio.Future()
            finally:
                cancelled.set()

        request = Request({"type": "http"}, receive=incoming.get)
        task = asyncio.create_task(run_while_connected(request, pending(), 5))
        await started.wait()
        await incoming.put({"type": "http.disconnect"})
        assert await task is None
        assert cancelled.is_set()

    asyncio.run(run())


def test_benchmark_uses_fixed_reply_and_same_context_for_both_models():
    scenario = SCENARIOS["multi-01"]
    requests = []

    def send(request):
        payload = json.loads(request.content)
        requests.append(payload)
        if str(request.url) == ENDPOINT:
            assert payload["state"]["history"] == scenario["history"]
            assert payload["state"]["assistantReply"] == scenario["reply"]
            assert payload["state"]["userMessage"] == scenario["user"]
            return httpx.Response(200, json=upstream())
        assert payload["input"][:-1] == scenario["history"]
        assert json.loads(payload["input"][-1]["content"]) == {
            "userMessage": scenario["user"], "assistantReply": scenario["reply"],
        }
        assert payload["text"]["format"]["schema"]["properties"]["text"]["enum"] == [scenario["reply"]]
        text = json.dumps({"text": scenario["reply"], "emotion": "calm", "intensity": .3, "durationMs": 3000})
        return httpx.Response(200, json={"status": "completed", "usage": {"input_tokens": 123}, "output": [
            {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]},
        ]})

    settings = Settings(api_key="synthetic-gpt")
    transport = httpx.MockTransport(send)
    http = httpx.AsyncClient(transport=transport)
    app = create_app(settings, provider=OpenAIProvider(settings, http), jev=JevDecisionProvider(http, api_key="synthetic-jev"))
    with TestClient(app, base_url=BASE) as client:
        assert len(client.get("/api/jev/scenarios").json()) == 56
        assert client.post("/api/jev/benchmark", json={"scenarioId": "missing"}).status_code == 404
        result = client.post("/api/jev/benchmark", json={"scenarioId": scenario["id"]}).json()
        assert result["scenarioId"] == scenario["id"]
        assert result["llm"]["emotion"] == "calm"
        assert result["llm"]["usage"] == {"input_tokens": 123}
        assert result["jev"]["prediction"]["emotion"] == "joy"
        assert result["endToEndMs"] >= result["jev"]["latencyMs"]
        assert scenario["reply"] not in json.dumps(result, ensure_ascii=False)
    asyncio.run(http.aclose())
    assert len(requests) == 2
