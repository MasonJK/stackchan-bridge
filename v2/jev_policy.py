"""Execution policies shared by live Strict decisions and offline experiments."""

from dataclasses import dataclass
import os
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .replies import Emotion

Behavior = Literal["none", "nod", "head_tilt", "look_at_user", "small_reaction"]
Unit = Annotated[float, Field(ge=0, le=1)]


class ExperimentInput(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)


class Prediction(ExperimentInput):
    emotion: Emotion
    emotionIntensity: Unit
    behavior: Behavior
    behaviorIntensity: Unit
    durationMs: int = Field(ge=0, le=6500)


class Confidence(ExperimentInput):
    emotion: Unit | None = None
    behavior: Unit | None = None


class Probabilities(ExperimentInput):
    emotion: dict[Emotion, Unit] = Field(default_factory=dict)
    behavior: dict[Behavior, Unit] = Field(default_factory=dict)


class Evidence(ExperimentInput):
    prediction: Prediction
    confidence: Confidence = Field(default_factory=Confidence)
    probabilities: Probabilities = Field(default_factory=Probabilities)
    scoreConfidence: Confidence = Field(default_factory=Confidence)
    faceDetected: bool = False
    reactionProbability: Unit | None = None

    def choice_signals(self, dimension: str) -> tuple[float | None, float | None]:
        label = getattr(self.prediction, dimension)
        return getattr(self.confidence, dimension), getattr(self.probabilities, dimension).get(label)


@dataclass(frozen=True)
class SoftThresholds:
    low: float = .25
    high: float = .75

    @classmethod
    def from_env(cls):
        low = float(os.getenv("STACKCHAN_SOFT_LOW", ".25"))
        high = float(os.getenv("STACKCHAN_SOFT_HIGH", ".75"))
        if not 0 <= low < high <= 1:
            raise ValueError("Expected 0 <= STACKCHAN_SOFT_LOW < STACKCHAN_SOFT_HIGH <= 1")
        return cls(low, high)

    def factor(self, choice: tuple[float | None, float | None], score: float | None) -> float:
        clues = [signal for signal in (*choice, score) if signal is not None]
        uncertainty = min(clues, default=.35)
        return min(1, max(0, (uncertainty - self.low) / (self.high - self.low)))


def trusted(confidence: float | None, probability: float | None) -> bool:
    if confidence is None:
        return probability is not None and probability >= .6
    return confidence >= .55 and (probability is None or probability >= .35)


def execution(evidence: Evidence, policy: str, thresholds: SoftThresholds = SoftThresholds(), scope: str = "joint") -> dict:
    predicted = evidence.prediction
    decision = predicted.model_dump()
    reasons = []
    emotion_certainty = evidence.choice_signals("emotion")
    gesture_certainty = evidence.choice_signals("behavior")
    emotion_score = evidence.scoreConfidence.emotion
    gesture_score = evidence.scoreConfidence.behavior
    emotion_policy = policy if scope != "gesture" else "raw"
    gesture_policy = policy if scope != "emotion" else "raw"

    if emotion_policy == "strict":
        if not trusted(*emotion_certainty):
            decision.update(emotion="neutral", emotionIntensity=0)
            reasons.append("uncertain_emotion")
        if emotion_score is not None and emotion_score < .55:
            decision["emotionIntensity"] = min(decision["emotionIntensity"], .35)
            reasons.append("uncertain_intensity")
    elif emotion_policy == "soft":
        factor = thresholds.factor(emotion_certainty, emotion_score)
        if factor < 1 and predicted.emotionIntensity:
            reasons.append("emotion_attenuated" if factor else "uncertain_emotion")
            decision["emotionIntensity"] *= factor
            if not factor:
                decision["emotion"] = "neutral"

    # Ablations test each dimension independently of the other dimension's confidence.
    gesture_emotion = decision["emotion"] if scope == "joint" else predicted.emotion
    incompatible = ((predicted.behavior == "small_reaction" and gesture_emotion not in ("joy", "surprise"))
                    or (predicted.behavior == "look_at_user" and not evidence.faceDetected))
    uncertain_gesture = gesture_policy == "strict" and (
        not trusted(*gesture_certainty) or (scope == "joint" and not trusted(*emotion_certainty))
    )
    cap = .8
    if gesture_policy == "strict" and gesture_score is not None and gesture_score < .55:
        cap = .35
    if incompatible or uncertain_gesture:
        if predicted.behavior != "none":
            reasons.append("gesture_suppressed")
        decision["behavior"] = "none"
    elif gesture_policy == "soft" and predicted.behavior != "none":
        factor = thresholds.factor(gesture_certainty, gesture_score)
        if factor < 1 and predicted.behaviorIntensity:
            reasons.append("gesture_attenuated" if factor else "gesture_suppressed")
            decision["behaviorIntensity"] *= factor
            if not factor:
                decision["behavior"] = "none"

    if evidence.reactionProbability is not None and evidence.reactionProbability < .75:
        decision.update(emotion="neutral", emotionIntensity=0, behavior="none")
        reasons.append("event_suppressed")
    decision["behaviorIntensity"] = 0 if decision["behavior"] == "none" else min(decision["behaviorIntensity"], cap)
    return {"decision": decision, "adjustments": reasons}
