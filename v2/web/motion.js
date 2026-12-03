import {ease} from './emotion.js';

export const HEAD_LIMITS = {yaw: 30, pitch: 19};

const center = {yaw: 0, pitch: 0};

// Each gesture settles into its weighted posture. Keyframes use ms, yaw, and pitch.
const movements = {
  neutral: {posture: [0, 0], gesture: [[0, 0, 0]]},
  joy: {posture: [1.8, 1.6], gesture: [
    [0, 0, 0], [230, -1.2, 3.5], [470, 1.5, -4.5], [720, .7, 2.2], [1150, 0, 0],
  ]},
  curiosity: {posture: [-3, 2.8], gesture: [
    [0, 0, 0], [400, -2.6, 1.8], [840, 1.5, .9], [1460, 0, 0],
  ]},
  surprise: {posture: [0, 2], gesture: [
    [0, 0, 0], [210, 0, 7.4], [440, 0, 6.1], [1040, 0, 0],
  ]},
  concern: {posture: [1.6, -4], gesture: [
    [0, 0, 0], [530, 1.1, -2.4], [1660, 0, 0],
  ]},
  calm: {posture: [0, -.9], gesture: [
    [0, 0, 0], [690, 0, -1.4], [1810, 0, 0],
  ]},
};

const selectedGestures = {
  none: [[0, 0, 0]],
  nod: [[0, 0, 0], [240, 0, -7], [530, 0, 2], [820, 0, 0]],
  head_tilt: [[0, 0, 0], [430, 9, 3], [790, 7, 2], [1420, 0, 0]],
  look_at_user: [[0, 0, 0], [400, 0, 3], [1030, 0, 2], [1550, 0, 0]],
  small_reaction: [[0, 0, 0], [180, -2, 8], [440, 1, 4], [860, 0, 0]],
};

function sample(keyframes, time) {
  const next = keyframes.findIndex(([at]) => at > time);
  if (next < 1) return center;
  const [start, yaw, pitch] = keyframes[next - 1];
  const [end, nextYaw, nextPitch] = keyframes[next];
  const weight = ease((time - start) / (end - start));
  return {yaw: yaw + (nextYaw - yaw) * weight, pitch: pitch + (nextPitch - pitch) * weight};
}

function limit(value, max) {
  return Math.max(-max, Math.min(max, value));
}

export class MotionController {
  #command = {emotion: 'neutral', intensity: 0};
  #selection = null;
  #startedAt = 0;
  #residual = center;
  #gaze = {...center};
  #lastFrame = null;
  #speechBlend = 0;

  trigger(command, time, sustain, selection = null) {
    this.#residual = this.#gestureAt(time, sustain);
    this.#startedAt = time;
    this.#command = command;
    this.#selection = selection;
  }

  #gestureAt(time, sustain) {
    const {emotion, intensity} = this.#command;
    const elapsed = Math.max(0, time - this.#startedAt);
    const speed = emotion === 'joy' || emotion === 'surprise' ? .86 + intensity * .21 : 1;
    const selection = this.#selection;
    const gesture = selection ? sample(selectedGestures[selection.behavior], elapsed)
      : sample(movements[emotion].gesture, elapsed * speed);
    const strength = selection?.behaviorIntensity ?? intensity;
    const gestureSustain = selection ? 1 : sustain;
    const tail = 1 - ease(elapsed / 420);
    return {
      yaw: this.#residual.yaw * tail + gesture.yaw * strength * gestureSustain,
      pitch: this.#residual.pitch * tail + gesture.pitch * strength * gestureSustain,
    };
  }

  update(gaze, mood, speaking, time) {
    const elapsed = this.#lastFrame === null ? 16 : Math.max(0, time - this.#lastFrame);
    this.#lastFrame = time;
    const gazeBlend = 1 - Math.exp(-elapsed / 75);
    this.#gaze.yaw += (gaze.yaw - this.#gaze.yaw) * gazeBlend;
    this.#gaze.pitch += (gaze.pitch - this.#gaze.pitch) * gazeBlend;
    this.#speechBlend += (Number(speaking) - this.#speechBlend) * (1 - Math.exp(-elapsed / 155));

    const gesture = this.#gestureAt(time, mood.sustain);
    let yaw = this.#gaze.yaw + gesture.yaw;
    let pitch = this.#gaze.pitch + gesture.pitch;
    for (const [emotion, weight] of Object.entries(mood.weights)) {
      const [yawOffset, pitchOffset] = movements[emotion].posture;
      yaw += yawOffset * weight;
      pitch += pitchOffset * weight;
    }
    pitch += this.#speechBlend * (-1 + 3 * Math.cos(time * 2 * Math.PI / 1450));
    return {yaw: limit(yaw, HEAD_LIMITS.yaw), pitch: limit(pitch, HEAD_LIMITS.pitch)};
  }
}
