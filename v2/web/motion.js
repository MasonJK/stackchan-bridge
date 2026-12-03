import {PROFILES, frameCommand, initialState, triggerGesture} from './motion-frame.js';

export const HEAD_LIMITS = {yaw: PROFILES.simulator.yawMax, pitch: PROFILES.simulator.pitchMax};

// The simulator head always consumes the simulator profile. Hardware commands
// stay in the trace preview so servo-guidance degrees are not drawn as pose.
export class MotionController {
  #state;

  constructor({profile = 'simulator', seed = 1} = {}) {
    this.#state = initialState(profile, seed);
  }

  trigger(command, time, sustain, selection = null) {
    this.#state = triggerGesture(this.#state, time, command, sustain, selection);
  }

  setSeed(seed) {
    this.#state = {...this.#state, seed: Math.max(0, seed | 0)};
  }

  update(gaze, mood, speaking, time, options = {}) {
    const {state, command} = frameCommand(this.#state, time, {
      gaze, mood, speaking,
      activity: options.activity ?? null,
      reducedMotion: Boolean(options.reducedMotion),
    });
    this.#state = state;
    return {yaw: command.yaw, pitch: command.pitch};
  }
}
