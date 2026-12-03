"""Pure per-frame head motion for the StackChan V2 simulator.

``frame_command(state, time, cue)`` returns the next state and one bounded
command. The same clamp covers gaze, emotion posture, one-shot gestures,
listening / thinking / speaking loops, speech nods, and idle drift.

Two software profiles exist. ``simulator`` matches the on-screen head limits
(yaw ±30°, pitch ±19°). ``hardware`` is a conservative command window for a
future adapter: pitch stays inside the stated 5–85° servo guidance, with 45°
(the midpoint of that window) as visual center, and yaw stays inside ±20°.
Those figures are guidance, not measured travel or speed of a physical robot.
Rate caps are software limits so a command cannot step abruptly.

Keep the numeric constants and formulas aligned with ``v2/web/motion-frame.js``.
"""

from __future__ import annotations

import math

MAX_HOLD_MS = 6500
EMOTIONS = ("neutral", "joy", "curiosity", "surprise", "concern", "calm")

# Rates are degrees per second. They are software caps, not measured servo speeds.
PROFILES = {
    "simulator": {
        "yaw_min": -30.0,
        "yaw_max": 30.0,
        "pitch_min": -19.0,
        "pitch_max": 19.0,
        "pitch_center": 0.0,
        "yaw_rate": 120.0,
        "pitch_rate": 120.0,
    },
    "hardware": {
        "yaw_min": -20.0,
        "yaw_max": 20.0,
        "pitch_min": 5.0,
        "pitch_max": 85.0,
        "pitch_center": 45.0,
        "yaw_rate": 50.0,
        "pitch_rate": 50.0,
    },
}

POSTURES = {
    "neutral": (0.0, 0.0),
    "joy": (1.8, 1.6),
    "curiosity": (-3.0, 2.8),
    "surprise": (0.0, 2.0),
    "concern": (1.6, -4.0),
    "calm": (0.0, -0.9),
}

GESTURES = {
    "neutral": ((0, 0.0, 0.0),),
    "joy": (
        (0, 0.0, 0.0), (180, -2.2, 2.4), (360, 2.4, -3.2),
        (560, -1.2, 2.8), (820, 1.6, -1.2), (1150, 0.0, 0.0),
    ),
    "curiosity": (
        (0, 0.0, 0.0), (280, -3.2, 1.2), (620, -4.0, 2.4), (980, 1.2, 1.0), (1460, 0.0, 0.0),
    ),
    "surprise": (
        (0, 0.0, 0.0), (210, 0.0, 7.4), (440, 0.0, 6.1), (1040, 0.0, 0.0),
    ),
    "concern": (
        (0, 0.0, 0.0), (420, 1.4, -1.6), (900, 0.6, -3.2), (1400, 1.0, -1.2), (1800, 0.0, 0.0),
    ),
    "calm": (
        (0, 0.0, 0.0), (500, 0.4, -0.8), (1100, -0.3, 0.6), (1700, 0.2, -0.5), (2200, 0.0, 0.0),
    ),
}

SELECTED = {
    "none": ((0, 0.0, 0.0),),
    "nod": ((0, 0.0, 0.0), (240, 0.0, -7.0), (530, 0.0, 2.0), (820, 0.0, 0.0)),
    "head_tilt": ((0, 0.0, 0.0), (430, 9.0, 3.0), (790, 7.0, 2.0), (1420, 0.0, 0.0)),
    "look_at_user": ((0, 0.0, 0.0), (400, 0.0, 3.0), (1030, 0.0, 2.0), (1550, 0.0, 0.0)),
    "small_reaction": ((0, 0.0, 0.0), (180, -2.0, 8.0), (440, 1.0, 4.0), (860, 0.0, 0.0)),
}

# Continuous visual-degree loops while a dialogue state is active.
STATE_LOOPS = {
    "listening": {"yaw": 3.2, "pitch": 1.5, "period": 2400.0, "pitch_phase": 0.8},
    "thinking": {"yaw": 4.8, "pitch": 1.6, "period": 1700.0, "pitch_phase": 1.3},
    "speaking": {"yaw": 0.75, "pitch": 0.0, "period": 1450.0, "pitch_phase": 0.0},
}

GAIN_TAU_MS = 180.0
ACTIVITIES = ("idle", "listening", "thinking", "speaking")


def clamp(value, low, high):
    return low if value < low else high if value > high else value


def ease(progress):
    """Smootherstep. Zero derivative at both ends."""
    t = clamp(progress, 0.0, 1.0)
    return t * t * t * (t * (t * 6.0 - 15.0) + 10.0)


def seed_phase(seed):
    """Deterministic phase in ``[0, 2π)``. Not a hardware measurement."""
    x = (int(seed) % 100000) + 1
    return ((x * 97) % 1000) / 1000.0 * (2.0 * math.pi)


def normalize_intensity(value, default=0.0):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    number = float(value)
    if not math.isfinite(number):
        return default
    return clamp(number, 0.0, 1.0)


def normalize_duration(value):
    """Finite reply holds stay inside the schema cap. ``None`` means manual hold."""
    if value is None or isinstance(value, bool) or not isinstance(value, int):
        return None
    return int(clamp(value, 0, MAX_HOLD_MS))


def normalize_command(command):
    command = command or {}
    emotion = command.get("emotion", "neutral")
    if emotion not in GESTURES:
        emotion = "neutral"
    duration = command.get("durationMs", command.get("duration_ms"))
    return {
        "emotion": emotion,
        "intensity": normalize_intensity(command.get("intensity", 0.0)),
        "durationMs": normalize_duration(duration),
    }


def normalize_selection(selection):
    if not selection:
        return None
    behavior = selection.get("behavior")
    if behavior not in SELECTED:
        return None
    return {
        "behavior": behavior,
        "behaviorIntensity": normalize_intensity(selection.get("behaviorIntensity", 0.0)),
    }


def sample(keyframes, time):
    nxt = next((index for index, frame in enumerate(keyframes) if frame[0] > time), None)
    if nxt is None or nxt < 1:
        return {"yaw": 0.0, "pitch": 0.0}
    start, yaw, pitch = keyframes[nxt - 1]
    end, next_yaw, next_pitch = keyframes[nxt]
    span = end - start
    weight = ease((time - start) / span) if span else 1.0
    return {"yaw": yaw + (next_yaw - yaw) * weight, "pitch": pitch + (next_pitch - pitch) * weight}


def gesture_offset(state, time, sustain):
    command = state["command"]
    elapsed = max(0.0, time - state["started_at"])
    intensity = command["intensity"]
    speed = 0.86 + intensity * 0.21 if command["emotion"] in ("joy", "surprise") else 1.0
    selection = state["selection"]
    if selection is not None:
        gesture = sample(SELECTED[selection["behavior"]], elapsed)
        strength = selection["behaviorIntensity"]
        gesture_sustain = 1.0
    else:
        gesture = sample(GESTURES[command["emotion"]], elapsed * speed)
        strength = intensity
        gesture_sustain = sustain
    tail = 1.0 - ease(elapsed / 420.0)
    residual = state["residual"]
    return {
        "yaw": residual["yaw"] * tail + gesture["yaw"] * strength * gesture_sustain,
        "pitch": residual["pitch"] * tail + gesture["pitch"] * strength * gesture_sustain,
    }


def rest_command(profile_name):
    profile = PROFILES[profile_name]
    return {"yaw": 0.0, "pitch": profile["pitch_center"]}


def initial_state(profile="simulator", seed=1):
    name = profile if profile in PROFILES else "simulator"
    return {
        "profile": name,
        "seed": max(0, int(seed)),
        "started_at": 0.0,
        "command": {"emotion": "neutral", "intensity": 0.0, "durationMs": None},
        "selection": None,
        "residual": {"yaw": 0.0, "pitch": 0.0},
        "gaze": {"yaw": 0.0, "pitch": 0.0},
        "speech": 0.0,
        "last_time": None,
        "previous": rest_command(name),
        "gains": {"listening": 0.0, "thinking": 0.0, "speaking": 0.0},
    }


def clone_state(state):
    return {
        "profile": state["profile"],
        "seed": state["seed"],
        "started_at": state["started_at"],
        "command": dict(state["command"]),
        "selection": dict(state["selection"]) if state["selection"] else None,
        "residual": dict(state["residual"]),
        "gaze": dict(state["gaze"]),
        "speech": state["speech"],
        "last_time": state["last_time"],
        "previous": dict(state["previous"]) if state["previous"] else None,
        "gains": dict(state["gains"]),
    }


def trigger(state, time, command, sustain, selection=None):
    """Start a gesture from the pose the previous gesture has at ``time``."""
    state = clone_state(state)
    state["residual"] = gesture_offset(state, time, float(sustain))
    state["started_at"] = time
    state["command"] = normalize_command(command)
    state["selection"] = normalize_selection(selection)
    return state


def approach(current, target, elapsed):
    if elapsed <= 0.0:
        return current
    weight = 1.0 - math.exp(-elapsed / GAIN_TAU_MS)
    return current + (target - current) * weight


def idle_gain(activity, gesture_size, speaking, reduced):
    """Full at rest, smaller while listening or thinking, nearly off while speaking or gesturing."""
    if reduced or activity not in ACTIVITIES:
        return 0.0
    if speaking or activity == "speaking":
        return 0.08
    base = {"idle": 1.0, "listening": 0.35, "thinking": 0.22}[activity]
    if gesture_size > 0.4:
        return base * 0.15
    return base


def idle_offset(time, seed, gain):
    if gain == 0.0:
        return 0.0, 0.0
    phase = seed_phase(seed)
    breath = math.sin(time / 3200.0 * (2.0 * math.pi) + phase)
    yaw = math.sin(time / 5400.0 * (2.0 * math.pi) + phase * 1.7)
    drift = math.sin(time / 7100.0 * (2.0 * math.pi) + phase * 0.4)
    return yaw * 0.85 * gain, breath * 0.48 * gain + drift * 0.26 * gain


def state_offset(time, seed, gains):
    phase = seed_phase(seed)
    yaw = 0.0
    pitch = 0.0
    for name, loop in STATE_LOOPS.items():
        gain = gains[name]
        if gain == 0.0:
            continue
        angle = time / loop["period"] * (2.0 * math.pi) + phase
        yaw += loop["yaw"] * math.sin(angle) * gain
        pitch += loop["pitch"] * math.sin(angle + loop["pitch_phase"]) * gain
    return yaw, pitch


def rate_limit(value, previous, elapsed, rate):
    step = rate * elapsed / 1000.0
    return clamp(value, previous - step, previous + step)


def clamp_motion(visual_yaw, visual_pitch, profile_name, previous, elapsed):
    """Map a visual pose into the profile and rate-limit it against ``previous``.

    This is the only clamp. Simulator pitch stays visual. Hardware pitch is the
    servo-guidance angle (center 45°). Hardware yaw stays in visual degrees.
    """
    profile = PROFILES[profile_name]
    yaw = clamp(visual_yaw, profile["yaw_min"], profile["yaw_max"])
    pitch = clamp(profile["pitch_center"] + visual_pitch, profile["pitch_min"], profile["pitch_max"])
    if previous is not None and elapsed > 0.0:
        yaw = clamp(rate_limit(yaw, previous["yaw"], elapsed, profile["yaw_rate"]), profile["yaw_min"], profile["yaw_max"])
        pitch = clamp(
            rate_limit(pitch, previous["pitch"], elapsed, profile["pitch_rate"]),
            profile["pitch_min"], profile["pitch_max"],
        )
    return {"yaw": yaw, "pitch": pitch, "profile": profile_name}


def frame_command(state, time, cue):
    """Advance one frame. Does not mutate ``state``.

    ``cue`` may contain ``gaze`` ``{yaw, pitch}``, ``mood`` ``{weights, sustain}``,
    ``speaking``, ``activity`` (``idle``, ``listening``, ``thinking``, ``speaking``),
    and ``reduced_motion``.
    """
    state = clone_state(state)
    if state["last_time"] is not None and time <= state["last_time"]:
        state["last_time"] = time
        return state, {
            "yaw": state["previous"]["yaw"],
            "pitch": state["previous"]["pitch"],
            "profile": state["profile"],
        }

    elapsed = 16.0 if state["last_time"] is None else max(0.0, time - state["last_time"])
    state["last_time"] = time
    cue = cue or {}
    target = cue.get("gaze") or {}
    gaze_blend = 1.0 - math.exp(-elapsed / 75.0)
    state["gaze"]["yaw"] += (float(target.get("yaw", 0.0)) - state["gaze"]["yaw"]) * gaze_blend
    state["gaze"]["pitch"] += (float(target.get("pitch", 0.0)) - state["gaze"]["pitch"]) * gaze_blend
    speaking = bool(cue.get("speaking", False))
    state["speech"] += (float(speaking) - state["speech"]) * (1.0 - math.exp(-elapsed / 155.0))

    mood = cue.get("mood") or {}
    sustain = float(mood.get("sustain") or 0.0)
    gesture = gesture_offset(state, time, sustain)
    reduced = bool(cue.get("reduced_motion", False))
    motion_scale = 0.0 if reduced else 1.0
    weights = mood.get("weights") or {}
    yaw = state["gaze"]["yaw"] + gesture["yaw"] * motion_scale
    pitch = state["gaze"]["pitch"] + gesture["pitch"] * motion_scale
    for name, (posture_yaw, posture_pitch) in POSTURES.items():
        weight = float(weights.get(name) or 0.0)
        yaw += posture_yaw * weight
        pitch += posture_pitch * weight
    pitch += state["speech"] * (-1.0 + 3.0 * math.cos(time * 2.0 * math.pi / 1450.0)) * motion_scale

    activity = cue.get("activity")
    targets = {"listening": 0.0, "thinking": 0.0, "speaking": 0.0}
    if not reduced and activity in targets:
        targets[activity] = 1.0
    for name, target_gain in targets.items():
        state["gains"][name] = approach(state["gains"][name], target_gain, elapsed)
    if not reduced:
        extra_yaw, extra_pitch = state_offset(time, state["seed"], state["gains"])
        yaw += extra_yaw
        pitch += extra_pitch
        gain = idle_gain(activity, math.hypot(gesture["yaw"], gesture["pitch"]), speaking, False)
        idle_yaw, idle_pitch = idle_offset(time, state["seed"], gain)
        yaw += idle_yaw
        pitch += idle_pitch

    command = clamp_motion(yaw, pitch, state["profile"], state["previous"], elapsed)
    state["previous"] = {"yaw": command["yaw"], "pitch": command["pitch"]}
    return state, command
