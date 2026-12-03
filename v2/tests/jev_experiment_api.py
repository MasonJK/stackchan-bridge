import asyncio

import pytest
from fastapi.testclient import TestClient

from v2.app import SCENARIOS, compare_scenario, create_app
from v2.jev import DecisionContext, normalize_decision
from v2.jev_experiment import Sample, prepare_study
from v2.jev_policy import Evidence, SoftThresholds, execution
from v2.providers import ProviderError, Settings
from v2.replies import DialogueReply
from v2.tests.api import BASE
from v2.tests.jev_api import TURN, upstream


def evidence(**changes):
    data = {
        "prediction": {"emotion": "joy", "emotionIntensity": .8, "behavior": "nod", "behaviorIntensity": .7, "durationMs": 2600},
        "confidence": {"emotion": .4, "behavior": .5},
        "probabilities": {"emotion": {"joy": .68}, "behavior": {"nod": .8}},
    }
    return Evidence(**{**data, **changes})


def test_same_prediction_uses_three_policies():
    sample = evidence()
    strict = execution(sample, "strict")
    assert strict["decision"] == {**sample.prediction.model_dump(), "emotion": "neutral", "emotionIntensity": 0,
                                  "behavior": "none", "behaviorIntensity": 0}
    assert strict["adjustments"] == ["uncertain_emotion", "gesture_suppressed"]
    soft = execution(sample, "soft")
    assert soft["decision"]["emotionIntensity"] == pytest.approx(.24)
    assert soft["decision"]["behaviorIntensity"] == pytest.approx(.35)
    assert soft["adjustments"] == ["emotion_attenuated", "gesture_attenuated"]
    assert execution(sample, "raw")["decision"] == sample.prediction.model_dump()


def test_high_confidence_and_very_low_confidence():
    high = evidence(confidence={"emotion": .9, "behavior": .91},
                    probabilities={"emotion": {"joy": .93}, "behavior": {"nod": .9}})
    for policy in ("strict", "soft", "raw"):
        assert execution(high, policy)["decision"] == high.prediction.model_dump()
    low = evidence(confidence={"emotion": .23, "behavior": .1})
    result = execution(low, "soft")["decision"]
    assert result["emotion"] == "neutral" and result["behavior"] == "none"
    assert result["emotionIntensity"] == result["behaviorIntensity"] == 0
    config = SoftThresholds(low=.1, high=.7)
    assert execution(low, "soft", config)["decision"]["emotionIntensity"] > 0


def test_hard_constraints_and_ablations():
    base = evidence()
    for scope, held, varying in [
        ("gesture", ("emotion", "emotionIntensity"), "behaviorIntensity"),
        ("emotion", ("behavior", "behaviorIntensity"), "emotionIntensity"),
    ]:
        decisions = [execution(base, policy, scope=scope)["decision"] for policy in ("strict", "soft", "raw")]
        assert len({tuple(decision[field] for field in held) for decision in decisions}) == 1
        assert len({decision[varying] for decision in decisions}) == 3
    body = {**base.prediction.model_dump(), "behaviorIntensity": 1, "behavior": "look_at_user"}
    assert execution(evidence(prediction=body), "raw")["decision"]["behavior"] == "none"
    assert execution(evidence(prediction=body, faceDetected=True), "raw")["decision"]["behaviorIntensity"] == .8


def test_strict_legacy_receipt_recovers_documented_score_caps():
    raw = upstream()
    raw["answers"]["emotion_intensity"]["confidence"] = .48
    raw["answers"]["behavior_intensity"]["confidence"] = .47
    receipt = normalize_decision(raw, DecisionContext(**TURN), 0)
    assert receipt["decision"]["emotionIntensity"] == receipt["decision"]["behaviorIntensity"] == .35
    receipt.pop("scoreConfidence")
    sample = Sample(scenarioId=next(iter(SCENARIOS)), jev=receipt)
    study = prepare_study([sample], SCENARIOS, SoftThresholds())
    assert study["rows"][0]["legacy"]
    assert study["rows"][0]["conditions"]["joint"]["strict"]["decision"] == receipt["decision"]


def test_fixed_pilot_and_failure_rows_without_model_calls():
    source = evidence().model_dump()
    samples = [{"scenarioId": key, "jev": source} for key in SCENARIOS]
    with TestClient(create_app(Settings()), base_url=BASE) as client:
        response = client.post("/api/jev/experiment", json={"samples": samples})
        assert response.status_code == 200
        study = response.json()
        assert len(study["rows"]) == 56 and len(study["pilot"]) == 28
        assert client.post("/api/jev/experiment", json={"samples": samples[::-1]}).json()["pilot"] == study["pilot"]
        top = samples[0]["scenarioId"]
        error = client.post("/api/jev/experiment", json={"samples": [{"scenarioId": top, "jev": {"error": "timeout"}}]}).json()
    assert error["rows"][0]["error"] == "timeout"
    assert sum(row.get("error") == "missing" for row in error["rows"]) == 55


def test_jev_only_benchmark_and_sanitized_single_provider_attempt():
    class Gpt:
        def __init__(self, category):
            self.category = category
            self.calls = 0

        async def reply(self, messages, instruction, *, fixed_reply):
            self.calls += 1
            if self.calls == 1:
                raise ProviderError("private upstream detail", category=self.category, upstream_status=429 if self.category == "rate_limit" else 400)
            return DialogueReply(fixed_reply)

    class Jev:
        calls = 0

        async def decide(self, context):
            self.calls += 1
            return normalize_decision(upstream(), context, 0)

    async def run():
        case = next(iter(SCENARIOS.values()))
        jev = Jev()
        gpt = Gpt("rate_limit")
        only = await compare_scenario(gpt, jev, case, jev_only=True)
        assert only["llm"] is None and gpt.calls == 0 and jev.calls == 1
        paired = await compare_scenario(gpt, jev, case)
        assert paired["llm"]["attempts"] == 1 and jev.calls == 2
        assert paired["llm"]["category"] == "rate_limit" and gpt.calls == 1
        failure = await compare_scenario(Gpt("unsupported"), jev, case)
        assert failure["llm"]["category"] == "unsupported"
        assert failure["llm"]["upstreamStatus"] == 400 and failure["llm"]["attempts"] == 1
        assert "private upstream detail" not in str(failure)

    asyncio.run(run())
