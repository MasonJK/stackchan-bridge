"""OpenRouter Decisions protocol and conservative StackChan execution rules."""

import asyncio
import os
from time import monotonic
from typing import Annotated, Literal, get_args

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .replies import Emotion

MODEL = "typesafe/jev-1.14"
ENDPOINT = "https://openrouter.ai/api/alpha/decisions"
TIMEOUT = 3.5
EVENT_COOLDOWN = 15
Behavior = Literal["none", "nod", "head_tilt", "look_at_user", "small_reaction"]
Event = Literal["reply", "person_detected", "person_left", "conversation_finished", "extended_idle"]
Unit = Annotated[float, Field(ge=0, le=1)]
Tokens = Annotated[int, Field(ge=0)]
EMOTIONS = {
    "neutral": "An ordinary informative reply or ambiguous context.",
    "joy": "Warm celebration or playful delight.",
    "curiosity": "Interest in a discovery, question, or unfamiliar object.",
    "surprise": "A short reaction to a genuinely unexpected detail.",
    "concern": "Gentle sympathy or care.",
    "calm": "Quiet reassurance or patient explanation.",
}
BEHAVIORS = {
    "none": "Stay still apart from normal gaze and speech motion.",
    "nod": "One small acknowledgment nod.",
    "head_tilt": "One gentle sideways inquiry or playful tilt.",
    "look_at_user": "Maintain attention toward a detected face.",
    "small_reaction": "A brief head lift for a clear surprise or celebration.",
}
LEVELS = ["0: absent", "1: faint", "2: gentle", "3: clear", "4: strong, only when warranted"]
QUESTIONS = {
    "emotion": {
        "type": "choice",
        "instructions": "Choose StackChan’s own expression for its fixed reply or the specified event. Do not infer the user's emotions or personal traits.",
        "criteria": EMOTIONS,
    },
    "behavior": {
        "type": "choice",
        "instructions": "Choose a single fitting head gesture for the reply or event. Use none when a gesture adds nothing.",
        "criteria": BEHAVIORS,
    },
    "emotion_intensity": {
        "type": "score", "instructions": "How much emotional expression suits StackChan here?", "criteria": LEVELS,
    },
    "behavior_intensity": {
        "type": "score", "instructions": "How much physical movement suits StackChan here?", "criteria": LEVELS,
    },
}
REACTION = {
    "type": "noul", "instructions": "Is a brief, nonverbal reaction appropriate for this idle event?",
    "criteria": {"true": "Clear useful nonverbal acknowledgment", "false": "Subtle, uncertain, or unnecessary cue"},
}


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class RecentMessage(StrictInput):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=1200)


class DecisionContext(StrictInput):
    mode: Literal["shadow", "active"]
    event: Event = "reply"
    history: list[RecentMessage] = Field(default_factory=list, max_length=4)
    userMessage: str | None = Field(default=None, max_length=1200)
    assistantReply: str | None = Field(default=None, max_length=1200)
    interaction: Literal["IDLE", "GENERATING"]
    previousEmotion: Emotion = "neutral"
    previousBehavior: Behavior = "none"
    faceDetected: bool = False

    @model_validator(mode="after")
    def valid_context(self):
        if self.event == "reply":
            if self.interaction != "GENERATING" or not (self.userMessage or "").strip() or not (self.assistantReply or "").strip():
                raise ValueError("A reply decision needs the current turn")
        elif self.mode != "shadow" or self.interaction != "IDLE" or self.history or self.userMessage is not None or self.assistantReply is not None:
            raise ValueError("Event trials only accept idle metadata in Shadow")
        return self


class ReplyField(BaseModel):
    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    confidence: Unit | None = None


class Choice(ReplyField):
    type: Literal["choice"]
    choice: str
    probabilities: dict[str, Unit] = Field(default_factory=dict)

    def validate_options(self, options: tuple[str, ...]):
        if self.choice not in options or self.probabilities.keys() - set(options):
            raise ValueError("Unexpected choice")
        if self.choice in self.probabilities and max(self.probabilities.values()) - self.probabilities[self.choice] > .01:
            raise ValueError("Choice disagrees with its probabilities")
        return self

    @property
    def trusted(self):
        probability = self.probabilities.get(self.choice)
        if self.confidence is None:
            return probability is not None and probability >= .6
        return self.confidence >= .55 and (probability is None or probability >= .35)


class Score(ReplyField):
    type: Literal["score"]
    score: float = Field(ge=0, le=4)


class Noul(ReplyField):
    type: Literal["noul"]
    noul: Unit


class Usage(BaseModel):
    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    input_tokens: Tokens | None = None
    output_tokens: Tokens | None = None
    cost: float | None = Field(default=None, ge=0)


class JevError(Exception):
    def __init__(self, code: str, latency_ms: int):
        self.code = code
        self.latency_ms = latency_ms


def normalize_decision(payload: dict, context: DecisionContext, latency_ms: int) -> dict:
    answers = payload["answers"]
    emotion = Choice.model_validate(answers["emotion"]).validate_options(get_args(Emotion))
    behavior = Choice.model_validate(answers["behavior"]).validate_options(get_args(Behavior))
    emotion_score = Score.model_validate(answers["emotion_intensity"])
    behavior_score = Score.model_validate(answers["behavior_intensity"])
    reaction = Noul.model_validate(answers["react"]) if context.event != "reply" else None
    usage = Usage.model_validate(payload["usage"]).model_dump(exclude_none=True) if payload.get("usage") is not None else {}
    prediction = {
        "emotion": emotion.choice, "emotionIntensity": emotion_score.score / 4,
        "behavior": behavior.choice, "behaviorIntensity": behavior_score.score / 4,
        "durationMs": {"surprise": 1100, "concern": 3500, "calm": 3800}.get(emotion.choice, 2600),
    }
    decision = prediction.copy()
    adjustments = []
    if not emotion.trusted:
        decision.update(emotion="neutral", emotionIntensity=0)
        adjustments.append("uncertain_emotion")
    if emotion_score.confidence is not None and emotion_score.confidence < .55:
        decision["emotionIntensity"] = min(decision["emotionIntensity"], .35)
        adjustments.append("uncertain_intensity")
    if (not behavior.trusted or not emotion.trusted
        or (decision["behavior"] == "small_reaction" and decision["emotion"] not in ("joy", "surprise"))
        or (decision["behavior"] == "look_at_user" and not context.faceDetected)):
        if decision["behavior"] != "none":
            adjustments.append("gesture_suppressed")
        decision["behavior"] = "none"
    if reaction is not None and reaction.noul < .75:
        decision.update(emotion="neutral", emotionIntensity=0, behavior="none")
        adjustments.append("event_suppressed")
    strength_cap = .35 if behavior_score.confidence is not None and behavior_score.confidence < .55 else .8
    decision["behaviorIntensity"] = 0 if decision["behavior"] == "none" else min(decision["behaviorIntensity"], strength_cap)
    return {
        "prediction": prediction, "decision": decision, "adjustments": adjustments,
        "confidence": {"emotion": emotion.confidence, "behavior": behavior.confidence},
        "probabilities": {"emotion": emotion.probabilities, "behavior": behavior.probabilities},
        "reactionProbability": reaction.noul if reaction else None, "latencyMs": latency_ms, "usage": usage,
    }


class JevDecisionProvider:
    def __init__(self, client: httpx.AsyncClient, *, api_key: str = "", mock: bool = False):
        self.client = client
        self.api_key = api_key
        self.mock = mock

    @property
    def mode(self) -> str:
        return "mock" if self.mock else "available" if self.api_key else "disabled"

    async def decide(self, context: DecisionContext) -> dict:
        if self.mode == "disabled":
            raise JevError("missing_key", 0)
        started = monotonic()

        def elapsed() -> int:
            return round((monotonic() - started) * 1000)

        event = context.event != "reply"
        questions = {**QUESTIONS, "react": REACTION} if event else QUESTIONS
        if self.mock:
            return normalize_decision({"answers": {
                "emotion": {"type": "choice", "choice": "curiosity", "confidence": .9},
                "behavior": {"type": "choice", "choice": "head_tilt", "confidence": .9},
                "emotion_intensity": {"type": "score", "score": 2.5},
                "behavior_intensity": {"type": "score", "score": 2},
                "react": {"type": "noul", "noul": .8},
            }}, context, elapsed())
        try:
            response = await asyncio.wait_for(self.client.post(
                ENDPOINT,
                json={"model": MODEL, "state": context.model_dump(exclude={"mode"}, exclude_none=True),
                      "questions": questions, "provider": {"allow_fallbacks": False}},
                headers={"Authorization": f"Bearer {self.api_key}"}, timeout=TIMEOUT,
            ), timeout=TIMEOUT)
        except (asyncio.TimeoutError, httpx.TimeoutException) as error:
            raise JevError("timeout", elapsed()) from error
        except httpx.RequestError as error:
            raise JevError("network", elapsed()) from error
        if not response.is_success:
            code = {401: "authentication", 403: "authentication", 402: "credits", 429: "rate_limit"}.get(
                response.status_code, "provider_error",
            )
            raise JevError(code, elapsed())
        try:
            return normalize_decision(response.json(), context, elapsed())
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            raise JevError("invalid_response", elapsed()) from error


def decision_provider(client: httpx.AsyncClient, mock: bool) -> JevDecisionProvider:
    return JevDecisionProvider(client, api_key=os.getenv("OPENROUTER_API_KEY", "").strip(), mock=mock)
