"""Browser checks for the same motion clamp the simulator runs."""

import math

from playwright.sync_api import expect

from v2.tests.browser_character import open_simulator, page, v2_server
from v2.tests.browser_emotion import open_playground


def test_browser_motion_matches_the_clamp_contract(page):
    open_simulator(page)
    result = page.evaluate("""async () => {
      const {PROFILES, frameCommand, initialState, triggerGesture} = await import('/assets/motion-frame.js');
      const {EmotionController} = await import('/assets/emotion.js');
      const mood = {sustain: 1, weights: {neutral: 0, joy: 0, curiosity: 0, surprise: 0, concern: 0, calm: 0}};
      const rest = {yaw: 0, pitch: 0};
      const slam = {yaw: 100, pitch: 100};
      const run = (profile, seed) => {
        let state = initialState(profile, seed);
        const frames = [];
        for (let time = 0; time <= 4800; time += 20) {
          if (time === 400) state = triggerGesture(state, time, {emotion: 'surprise', intensity: 1, durationMs: 9000}, 1);
          const gaze = time >= 1000 && time < 1800 ? {yaw: 80, pitch: -70} : rest;
          const activity = time < 1800 ? 'listening' : null;
          const result = frameCommand(state, time, {gaze, mood, speaking: false, activity, reducedMotion: false});
          state = result.state;
          frames.push(result.command);
        }
        return {frames, durationMs: state.command.durationMs, intensity: state.command.intensity};
      };
      const limits = profile => {
        let state = initialState(profile, 1);
        const at = (time, gaze) => {
          const result = frameCommand(state, time, {gaze, mood, speaking: false, activity: null, reducedMotion: false});
          state = result.state;
          return result.command;
        };
        return {origin: at(0, rest), step: at(100, slam), cap: at(5100, slam), low: at(12100, {yaw: -100, pitch: -100})};
      };
      const emotion = new EmotionController();
      emotion.set({emotion: 'calm', intensity: 1, durationMs: 8000}, 0);
      const simulator = run('simulator', 4);
      return {
        profiles: PROFILES,
        simulator, hardware: run('hardware', 4),
        again: run('simulator', 4).frames,
        otherSeed: run('simulator', 9).frames,
        simulatorLimits: limits('simulator'),
        hardwareLimits: limits('hardware'),
        held: emotion.read(7000).intensity,
        released: emotion.read(7860).intensity,
      };
    }""")
    assert result["profiles"]["simulator"]["yawMax"] == 30
    assert result["profiles"]["simulator"]["pitchMax"] == 19
    assert result["profiles"]["hardware"]["pitchMin"] == 5
    assert result["profiles"]["hardware"]["pitchMax"] == 85
    assert result["profiles"]["hardware"]["pitchCenter"] == 45
    assert result["profiles"]["hardware"]["yawMax"] == 20
    assert result["simulatorLimits"]["origin"] == {"yaw": 0, "pitch": 0, "profile": "simulator"}
    assert result["simulatorLimits"]["step"]["yaw"] == 12
    assert result["simulatorLimits"]["step"]["pitch"] == 12
    assert result["simulatorLimits"]["cap"] == {"yaw": 30, "pitch": 19, "profile": "simulator"}
    assert result["simulatorLimits"]["low"] == {"yaw": -30, "pitch": -19, "profile": "simulator"}
    assert result["hardwareLimits"]["origin"] == {"yaw": 0, "pitch": 45, "profile": "hardware"}
    assert result["hardwareLimits"]["step"] == {"yaw": 5, "pitch": 50, "profile": "hardware"}
    assert result["hardwareLimits"]["cap"] == {"yaw": 20, "pitch": 85, "profile": "hardware"}
    assert result["hardwareLimits"]["low"] == {"yaw": -20, "pitch": 5, "profile": "hardware"}
    assert result["held"] == 1
    assert result["released"] == 0
    assert result["simulator"]["durationMs"] == 6500
    assert result["simulator"]["intensity"] == 1
    assert result["simulator"]["frames"] == result["again"]
    assert result["simulator"]["frames"] != result["otherSeed"]

    for name, report in (("simulator", result["simulator"]), ("hardware", result["hardware"])):
        limits = result["profiles"][name]
        previous = None
        for command in report["frames"]:
            assert limits["yawMin"] <= command["yaw"] <= limits["yawMax"]
            assert limits["pitchMin"] <= command["pitch"] <= limits["pitchMax"]
            if previous is not None:
                assert abs(command["yaw"] - previous["yaw"]) <= limits["yawRate"] * 0.02 + 1e-6
                assert abs(command["pitch"] - previous["pitch"]) <= limits["pitchRate"] * 0.02 + 1e-6
            previous = command
        rest = limits["pitchCenter"]
        assert abs(report["frames"][-1]["yaw"]) < 1e-4
        assert abs(report["frames"][-1]["pitch"] - rest) < 1e-4
        assert max(math.hypot(frame["yaw"], frame["pitch"] - rest) for frame in report["frames"]) > 6


def test_motion_preview_draws_each_profile(page):
    open_simulator(page)
    open_playground(page)
    page.locator("#motion-trace").click()
    expect(page.locator("#motion-plot polyline")).to_have_count(2)
    expect(page.locator("#motion-plot")).to_have_attribute("data-profile", "simulator")
    expect(page.locator("#motion-readout")).to_contain_text("시뮬레이터")
    page.locator("#motion-profile").select_option("hardware")
    page.locator("#motion-activity").select_option("listening")
    page.locator("#motion-seed").fill("3")
    page.locator("#motion-trace").click()
    expect(page.locator("#motion-plot")).to_have_attribute("data-profile", "hardware")
    expect(page.locator("#motion-readout")).to_contain_text("측정된 실기 값이 아니에요")
    readout = page.locator("#motion-readout").inner_text()
    assert "5" in readout and "85" in readout
