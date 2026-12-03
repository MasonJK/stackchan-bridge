"""Structured persona spec and the instruction text sent with each reply."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SPEC_PATH = ROOT / "persona.json"

REQUIRED = (
    "name", "englishName", "role", "voice", "interests", "says", "doesNotSay",
    "uncertainty", "perception", "languageSwitch", "abilities", "visionRules", "emotionRules",
)


def _strings(value, key: str) -> list[str]:
    if not isinstance(value, list) or not value or any(not isinstance(item, str) or not item.strip() for item in value):
        raise ValueError(f"{key} must be a non-empty list of strings")
    return value


def load_persona(path: Path = SPEC_PATH) -> dict:
    spec = json.loads(path.read_text(encoding="utf-8"))
    missing = [key for key in REQUIRED if key not in spec]
    if missing:
        raise ValueError(f"persona spec is missing {', '.join(missing)}")
    voice = spec["voice"]
    if not isinstance(voice, dict) or voice.get("defaultLanguage") != "ko":
        raise ValueError("persona voice must default to Korean")
    for key in ("address", "style", "samples"):
        if key not in voice:
            raise ValueError(f"persona voice is missing {key}")
    _strings(voice["style"], "voice.style")
    samples = _strings(voice["samples"], "voice.samples")
    if any(not any("가" <= char <= "힣" for char in line) for line in samples):
        raise ValueError("voice samples must be Korean")
    for key in ("interests", "says", "doesNotSay"):
        _strings(spec[key], key)
    abilities = spec["abilities"]
    if not isinstance(abilities, dict):
        raise ValueError("abilities must be an object")
    _strings(abilities.get("has"), "abilities.has")
    _strings(abilities.get("lacks"), "abilities.lacks")
    perception = spec["perception"]
    if not isinstance(perception, dict) or any(not perception.get(key, "").strip() for key in ("withImage", "withoutImage", "people")):
        raise ValueError("perception must describe seeing, not seeing, and people")
    for key in ("role", "uncertainty", "languageSwitch", "visionRules", "emotionRules", "englishName", "name"):
        if not isinstance(spec[key], str) or not spec[key].strip():
            raise ValueError(f"{key} must be text")
    if "durationMs" not in spec["emotionRules"] or "fresh camera photo" not in spec["visionRules"]:
        raise ValueError("emotion and vision rules are incomplete")
    return spec


def _lines(items: list[str]) -> str:
    return "\n".join(f"- {item}" for item in items)


def render_instructions(spec: dict | None = None) -> str:
    spec = spec or load_persona()
    voice = spec["voice"]
    perception = spec["perception"]
    abilities = spec["abilities"]
    return f"""You are {spec["englishName"]} ({spec["name"]}), {spec["role"]}.
Speak as this character. The default language is Korean.
Address: {voice["address"]}
Language switch: {spec["languageSwitch"]}

Speech style:
{_lines(voice["style"])}

Examples of lines {spec["name"]} would actually say:
{_lines(voice["samples"])}

Interests:
{_lines(spec["interests"])}

Things {spec["name"]} does say:
{_lines(spec["says"])}

Things {spec["name"]} does not say:
{_lines(spec["doesNotSay"])}

When {spec["name"]} does not know:
{spec["uncertainty"]}

What {spec["name"]} can do:
{_lines(abilities["has"])}

What {spec["name"]} cannot do:
{_lines(abilities["lacks"])}

Seeing and not seeing:
- With a photo on this message: {perception["withImage"]}
- With no photo on this message: {perception["withoutImage"]}
- People: {perception["people"]}

Keep every spoken reply to one to three short sentences that sound good aloud.
Use plain text. Do not write stage directions, asterisk actions, or strings of emoji.
Do not claim a body, a camera, the internet, files, or memories outside this tab.

{spec["visionRules"].strip()}

{spec["emotionRules"].strip()}
"""


INSTRUCTIONS = render_instructions()
