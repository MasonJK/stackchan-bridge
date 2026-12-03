"""Offline checks for the shared head-motion clamp. No browser and no robot."""

import math

from v2.motion_frame import (
    ACTIVITIES,
    EMOTIONS,
    MAX_HOLD_MS,
    PROFILES,
    frame_command,
    idle_gain,
    initial_state,
    trigger,
)

REST = {"yaw": 0.0, "pitch": 0.0}
SLAM = {"yaw": 100.0, "pitch": 100.0}
MOOD = {"sustain": 1.0, "weights": {name: 0.0 for name in EMOTIONS}}


def cue(gaze=REST, activity=None, speaking=False, reduced=False):
    return {
        "gaze": gaze, "mood": MOOD, "speaking": speaking,
        "activity": activity, "reduced_motion": reduced,
    }


def step(state, time, **options):
    return frame_command(state, time, cue(**options))


def test_profiles_document_software_limits_not_a_measurement():
    assert PROFILES["simulator"] == {
        "yaw_min": -30.0, "yaw_max": 30.0, "pitch_min": -19.0, "pitch_max": 19.0,
        "pitch_center": 0.0, "yaw_rate": 120.0, "pitch_rate": 120.0,
    }
    assert PROFILES["hardware"]["pitch_min"] == 5.0
    assert PROFILES["hardware"]["pitch_max"] == 85.0
    assert PROFILES["hardware"]["pitch_center"] == 45.0
    assert PROFILES["hardware"]["yaw_min"] == -20.0
    assert PROFILES["hardware"]["yaw_max"] == 20.0
    assert PROFILES["hardware"]["yaw_rate"] == PROFILES["hardware"]["pitch_rate"] == 50.0
    assert MAX_HOLD_MS == 6500


def test_rate_limit_starts_at_rest_and_both_profiles_reach_their_caps():
    expectations = {
        "simulator": {"rest_pitch": 0.0, "step_yaw": 12.0, "step_pitch": 12.0, "cap_yaw": 30.0, "cap_pitch": 19.0},
        "hardware": {"rest_pitch": 45.0, "step_yaw": 5.0, "step_pitch": 50.0, "cap_yaw": 20.0, "cap_pitch": 85.0},
    }
    for name, expected in expectations.items():
        state = initial_state(name, 1)
        state, origin = step(state, 0)
        assert origin["yaw"] == 0.0
        assert origin["pitch"] == expected["rest_pitch"]
        state, limited = step(state, 100, gaze=SLAM)
        assert limited["yaw"] == expected["step_yaw"]
        assert limited["pitch"] == expected["step_pitch"]
        state, capped = step(state, 5100, gaze=SLAM)
        assert capped["yaw"] == expected["cap_yaw"]
        assert capped["pitch"] == expected["cap_pitch"]
        _, low = step(state, 12100, gaze={"yaw": -100.0, "pitch": -100.0})
        profile = PROFILES[name]
        assert low["yaw"] == profile["yaw_min"]
        assert low["pitch"] == profile["pitch_min"]


def test_same_timestamp_does_not_jump_and_hold_is_capped():
    state = initial_state("simulator", 1)
    state, first = step(state, 500, gaze=SLAM)
    state = trigger(state, 500, {"emotion": "joy", "intensity": 2, "durationMs": 9000}, 1)
    assert state["command"]["intensity"] == 1.0
    assert state["command"]["durationMs"] == 6500
    state, second = step(state, 500, gaze=SLAM)
    assert second == first
    held = trigger(initial_state(), 0, {"emotion": "calm", "intensity": 0.4, "durationMs": None}, 1)
    assert held["command"]["durationMs"] is None
    assert trigger(initial_state(), 0, {"emotion": "calm", "intensity": -1, "durationMs": -4}, 1)["command"] == {
        "emotion": "calm", "intensity": 0.0, "durationMs": 0,
    }


def _script(profile, seed, activity="listening"):
    state = initial_state(profile, seed)
    frames = []
    for time in range(0, 3201, 20):
        if time == 400:
            state = trigger(state, time, {"emotion": "surprise", "intensity": 1, "durationMs": 1100}, 1)
        gaze = {"yaw": 80.0, "pitch": -70.0} if 1000 <= time < 1800 else REST
        speaking = activity == "speaking"
        state, command = step(state, time, gaze=gaze, activity=activity, speaking=speaking)
        frames.append(command)
    return frames


def test_sweep_stays_inside_bounds_and_rate_and_is_deterministic():
    for profile in PROFILES:
        limits = PROFILES[profile]
        first = _script(profile, 4)
        assert first == _script(profile, 4)
        assert first != _script(profile, 9, activity="idle")
        previous = None
        for command in first:
            assert limits["yaw_min"] <= command["yaw"] <= limits["yaw_max"]
            assert limits["pitch_min"] <= command["pitch"] <= limits["pitch_max"]
            if previous is not None:
                assert abs(command["yaw"] - previous["yaw"]) <= limits["yaw_rate"] * 0.02 + 1e-6
                assert abs(command["pitch"] - previous["pitch"]) <= limits["pitch_rate"] * 0.02 + 1e-6
            previous = command


def test_gesture_leaves_rest_and_returns_for_every_emotion_and_state():
    for profile in PROFILES:
        rest_pitch = PROFILES[profile]["pitch_center"]
        for emotion in EMOTIONS:
            state = trigger(initial_state(profile, 1), 0, {"emotion": emotion, "intensity": 1, "durationMs": 2000}, 1)
            peak = 0.0
            command = None
            for time in range(0, 4001, 20):
                state, command = step(state, time)
                peak = max(peak, math.hypot(command["yaw"], command["pitch"] - rest_pitch))
            assert abs(command["yaw"]) < 1e-6
            assert abs(command["pitch"] - rest_pitch) < 1e-6
            if emotion == "neutral":
                assert peak < 1e-6
            elif emotion == "surprise":
                assert peak > 6
            else:
                assert peak > 0.5
        for activity in ACTIVITIES:
            state = initial_state(profile, 2)
            moved = 0.0
            for time in range(0, 2401, 20):
                state, command = step(state, time, activity=activity, speaking=activity == "speaking")
                moved = max(moved, math.hypot(command["yaw"], command["pitch"] - rest_pitch))
            for time in range(2420, 5201, 20):
                state, command = step(state, time, activity=None)
            assert moved > (0.2 if activity == "idle" else 0.5)
            assert abs(command["yaw"]) < 1e-4
            assert abs(command["pitch"] - rest_pitch) < 1e-4


def test_idle_shrinks_while_speaking_or_gesturing_and_stops_for_reduced_motion():
    assert idle_gain("idle", 0, False, False) == 1
    assert idle_gain("listening", 0, False, False) == 0.35
    assert idle_gain("thinking", 0, False, False) == 0.22
    assert idle_gain("speaking", 0, True, False) == 0.08
    assert idle_gain("idle", 1, False, False) == 0.15
    assert idle_gain(None, 0, False, False) == 0
    assert idle_gain("listening", 0, False, True) == 0
    state = initial_state("hardware", 3)
    for time in range(0, 1001, 20):
        state, command = step(state, time, activity="listening", reduced=True)
    assert command["yaw"] == 0.0
    assert command["pitch"] == 45.0
