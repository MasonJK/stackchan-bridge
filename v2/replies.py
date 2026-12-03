"""Structured reply format and text-preserving validation for the provider boundary."""

from dataclasses import dataclass, field
import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

MAX_HOLD_MS = 6500
MAX_SURPRISE_MS = 1400
Emotion = Literal["neutral", "joy", "curiosity", "surprise", "concern", "calm"]


class EmotionCue(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, allow_inf_nan=False)

    emotion: Emotion
    intensity: float = Field(ge=0, le=1)
    duration_ms: int = Field(alias="durationMs", ge=0, le=MAX_HOLD_MS)


NEUTRAL_CUE = EmotionCue(emotion="neutral", intensity=0, durationMs=0)
REPLY_PROPERTIES = {"text": {"type": "string"}, **EmotionCue.model_json_schema()["properties"]}
REPLY_FORMAT = {
    "type": "json_schema",
    "name": "stackchan_reply",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": REPLY_PROPERTIES,
        "required": list(REPLY_PROPERTIES),
        "additionalProperties": False,
    },
}


@dataclass(frozen=True)
class DialogueReply:
    text: str
    cue: EmotionCue = NEUTRAL_CUE
    usage: dict[str, int] = field(default_factory=dict)
    cue_valid: bool = field(default=True, compare=False)
    attempts: int = field(default=1, compare=False)


JSON_FENCE = re.compile(r"^```(?:json\s*|\s*(?=\{))", re.IGNORECASE)
FIRST_TEXT_FIELD = re.compile(r'^\{\s*"text"\s*:\s*')


def parse_reply(output: str, *, use_emotion: bool) -> DialogueReply:
    output = output.strip()
    fence = JSON_FENCE.match(output)
    if fence:
        output = output[fence.end():].removesuffix("```").strip()

    text = output
    cue = NEUTRAL_CUE
    cue_valid = False
    if output.startswith(("{", "[")) or fence:
        try:
            fields = json.loads(output)
        except json.JSONDecodeError:
            # An incomplete reply can still contain a complete first text field.
            match = FIRST_TEXT_FIELD.match(output)
            if not match:
                raise ValueError("No usable response text") from None
            text, _ = json.JSONDecoder().raw_decode(output, match.end())
        else:
            if not isinstance(fields, dict):
                raise ValueError("No usable response text")
            text = fields.pop("text", None)
            if use_emotion:
                try:
                    cue = EmotionCue.model_validate(fields)
                    cue_valid = True
                except ValidationError:
                    pass
                if cue.emotion == "surprise" and cue.duration_ms > MAX_SURPRISE_MS:
                    cue = cue.model_copy(update={"duration_ms": MAX_SURPRISE_MS})

    if not isinstance(text, str) or not text.strip():
        raise ValueError("No usable response text")
    return DialogueReply(text.strip(), cue, cue_valid=cue_valid)
