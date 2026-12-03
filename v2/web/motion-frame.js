// Pure per-frame head motion. Keep the numeric constants and formulas aligned
// with v2/motion_frame.py. Hardware limits are software guidance, not measured
// robot travel or speed: pitch uses the stated 5–85° servo window (center 45°),
// and yaw uses a conservative ±20° software cap.

import {ease} from './emotion.js';

export const MAX_HOLD_MS = 6500;
export const EMOTIONS = ['neutral', 'joy', 'curiosity', 'surprise', 'concern', 'calm'];

export const PROFILES = {
  simulator: {
    yawMin: -30, yawMax: 30, pitchMin: -19, pitchMax: 19, pitchCenter: 0,
    yawRate: 120, pitchRate: 120,
  },
  hardware: {
    yawMin: -20, yawMax: 20, pitchMin: 5, pitchMax: 85, pitchCenter: 45,
    yawRate: 50, pitchRate: 50,
  },
};

const postures = {
  neutral: [0, 0],
  joy: [1.8, 1.6],
  curiosity: [-3, 2.8],
  surprise: [0, 2],
  concern: [1.6, -4],
  calm: [0, -.9],
};

const gestures = {
  neutral: [[0, 0, 0]],
  joy: [[0, 0, 0], [180, -2.2, 2.4], [360, 2.4, -3.2], [560, -1.2, 2.8], [820, 1.6, -1.2], [1150, 0, 0]],
  curiosity: [[0, 0, 0], [280, -3.2, 1.2], [620, -4, 2.4], [980, 1.2, 1], [1460, 0, 0]],
  surprise: [[0, 0, 0], [210, 0, 7.4], [440, 0, 6.1], [1040, 0, 0]],
  concern: [[0, 0, 0], [420, 1.4, -1.6], [900, .6, -3.2], [1400, 1, -1.2], [1800, 0, 0]],
  calm: [[0, 0, 0], [500, .4, -.8], [1100, -.3, .6], [1700, .2, -.5], [2200, 0, 0]],
};

const selected = {
  none: [[0, 0, 0]],
  nod: [[0, 0, 0], [240, 0, -7], [530, 0, 2], [820, 0, 0]],
  head_tilt: [[0, 0, 0], [430, 9, 3], [790, 7, 2], [1420, 0, 0]],
  look_at_user: [[0, 0, 0], [400, 0, 3], [1030, 0, 2], [1550, 0, 0]],
  small_reaction: [[0, 0, 0], [180, -2, 8], [440, 1, 4], [860, 0, 0]],
};

const stateLoops = {
  listening: {yaw: 3.2, pitch: 1.5, period: 2400, pitchPhase: .8},
  thinking: {yaw: 4.8, pitch: 1.6, period: 1700, pitchPhase: 1.3},
  speaking: {yaw: .75, pitch: 0, period: 1450, pitchPhase: 0},
};

const gainTauMs = 180;
const activities = new Set(['idle', 'listening', 'thinking', 'speaking']);
const clamp = (value, low, high) => Math.min(high, Math.max(low, value));

export function seedPhase(seed) {
  const x = (seed % 100000) + 1;
  return ((x * 97) % 1000) / 1000 * Math.PI * 2;
}

function normalizeIntensity(value, fallback = 0) {
  return typeof value === 'number' && Number.isFinite(value) ? clamp(value, 0, 1) : fallback;
}

export function normalizeDuration(value) {
  if (value == null || typeof value !== 'number' || !Number.isInteger(value)) return null;
  return Math.min(MAX_HOLD_MS, Math.max(0, value));
}

function normalizeCommand(command = {}) {
  return {
    emotion: Object.hasOwn(gestures, command.emotion) ? command.emotion : 'neutral',
    intensity: normalizeIntensity(command.intensity),
    durationMs: normalizeDuration(command.durationMs),
  };
}

function normalizeSelection(selection) {
  if (!selection || !Object.hasOwn(selected, selection.behavior)) return null;
  return {behavior: selection.behavior, behaviorIntensity: normalizeIntensity(selection.behaviorIntensity)};
}

function sample(keyframes, time) {
  const next = keyframes.findIndex(([at]) => at > time);
  if (next < 1) return {yaw: 0, pitch: 0};
  const [start, yaw, pitch] = keyframes[next - 1];
  const [end, nextYaw, nextPitch] = keyframes[next];
  const span = end - start;
  const weight = span ? ease((time - start) / span) : 1;
  return {yaw: yaw + (nextYaw - yaw) * weight, pitch: pitch + (nextPitch - pitch) * weight};
}

function gestureOffset(state, time, sustain) {
  const {emotion, intensity} = state.command;
  const elapsed = Math.max(0, time - state.startedAt);
  const speed = emotion === 'joy' || emotion === 'surprise' ? .86 + intensity * .21 : 1;
  const selection = state.selection;
  const gesture = selection ? sample(selected[selection.behavior], elapsed)
    : sample(gestures[emotion], elapsed * speed);
  const strength = selection ? selection.behaviorIntensity : intensity;
  const gestureSustain = selection ? 1 : sustain;
  const tail = 1 - ease(elapsed / 420);
  return {
    yaw: state.residual.yaw * tail + gesture.yaw * strength * gestureSustain,
    pitch: state.residual.pitch * tail + gesture.pitch * strength * gestureSustain,
  };
}

export function restCommand(profile) {
  return {yaw: 0, pitch: PROFILES[profile].pitchCenter};
}

export function initialState(profile = 'simulator', seed = 1) {
  const name = Object.hasOwn(PROFILES, profile) ? profile : 'simulator';
  return {
    profile: name,
    seed: Math.max(0, seed | 0),
    startedAt: 0,
    command: {emotion: 'neutral', intensity: 0, durationMs: null},
    selection: null,
    residual: {yaw: 0, pitch: 0},
    gaze: {yaw: 0, pitch: 0},
    speech: 0,
    lastTime: null,
    previous: restCommand(name),
    gains: {listening: 0, thinking: 0, speaking: 0},
  };
}

function cloneState(state) {
  return {
    profile: state.profile,
    seed: state.seed,
    startedAt: state.startedAt,
    command: {...state.command},
    selection: state.selection ? {...state.selection} : null,
    residual: {...state.residual},
    gaze: {...state.gaze},
    speech: state.speech,
    lastTime: state.lastTime,
    previous: state.previous ? {...state.previous} : null,
    gains: {...state.gains},
  };
}

export function triggerGesture(state, time, command, sustain, selection = null) {
  const next = cloneState(state);
  next.residual = gestureOffset(next, time, Number(sustain) || 0);
  next.startedAt = time;
  next.command = normalizeCommand(command);
  next.selection = normalizeSelection(selection);
  return next;
}

function approach(current, target, elapsed) {
  if (elapsed <= 0) return current;
  return current + (target - current) * (1 - Math.exp(-elapsed / gainTauMs));
}

function idleGain(activity, gestureSize, speaking, reduced) {
  if (reduced || !activities.has(activity)) return 0;
  if (speaking || activity === 'speaking') return .08;
  const base = activity === 'listening' ? .35 : activity === 'thinking' ? .22 : 1;
  return gestureSize > .4 ? base * .15 : base;
}

function idleOffset(time, seed, gain) {
  if (gain === 0) return [0, 0];
  const phase = seedPhase(seed);
  const turn = Math.PI * 2;
  const breath = Math.sin(time / 3200 * turn + phase);
  const yaw = Math.sin(time / 5400 * turn + phase * 1.7);
  const drift = Math.sin(time / 7100 * turn + phase * .4);
  return [yaw * .85 * gain, breath * .48 * gain + drift * .26 * gain];
}

function stateOffset(time, seed, gains) {
  const phase = seedPhase(seed);
  let yaw = 0;
  let pitch = 0;
  for (const [name, loop] of Object.entries(stateLoops)) {
    const gain = gains[name];
    if (!gain) continue;
    const angle = time / loop.period * Math.PI * 2 + phase;
    yaw += loop.yaw * Math.sin(angle) * gain;
    pitch += loop.pitch * Math.sin(angle + loop.pitchPhase) * gain;
  }
  return [yaw, pitch];
}

function rateLimit(value, previous, elapsed, rate) {
  const step = rate * elapsed / 1000;
  return clamp(value, previous - step, previous + step);
}

export function clampMotion(visualYaw, visualPitch, profileName, previous, elapsed) {
  const profile = PROFILES[profileName];
  let yaw = clamp(visualYaw, profile.yawMin, profile.yawMax);
  let pitch = clamp(profile.pitchCenter + visualPitch, profile.pitchMin, profile.pitchMax);
  if (previous && elapsed > 0) {
    yaw = clamp(rateLimit(yaw, previous.yaw, elapsed, profile.yawRate), profile.yawMin, profile.yawMax);
    pitch = clamp(rateLimit(pitch, previous.pitch, elapsed, profile.pitchRate), profile.pitchMin, profile.pitchMax);
  }
  return {yaw, pitch, profile: profileName};
}

export function frameCommand(state, time, cue = {}) {
  const next = cloneState(state);
  if (next.lastTime !== null && time <= next.lastTime) {
    next.lastTime = time;
    return {state: next, command: {...next.previous, profile: next.profile}};
  }

  const elapsed = next.lastTime === null ? 16 : Math.max(0, time - next.lastTime);
  next.lastTime = time;
  const target = cue.gaze ?? {};
  const gazeBlend = 1 - Math.exp(-elapsed / 75);
  next.gaze.yaw += ((target.yaw ?? 0) - next.gaze.yaw) * gazeBlend;
  next.gaze.pitch += ((target.pitch ?? 0) - next.gaze.pitch) * gazeBlend;
  const speaking = Boolean(cue.speaking);
  next.speech += (Number(speaking) - next.speech) * (1 - Math.exp(-elapsed / 155));

  const mood = cue.mood ?? {};
  const gesture = gestureOffset(next, time, Number(mood.sustain) || 0);
  const reduced = Boolean(cue.reducedMotion);
  const motionScale = reduced ? 0 : 1;
  const weights = mood.weights ?? {};
  let yaw = next.gaze.yaw + gesture.yaw * motionScale;
  let pitch = next.gaze.pitch + gesture.pitch * motionScale;
  for (const [name, posture] of Object.entries(postures)) {
    const weight = Number(weights[name]) || 0;
    yaw += posture[0] * weight;
    pitch += posture[1] * weight;
  }
  pitch += next.speech * (-1 + 3 * Math.cos(time * 2 * Math.PI / 1450)) * motionScale;

  const activity = cue.activity ?? null;
  const targets = {listening: 0, thinking: 0, speaking: 0};
  if (!reduced && Object.hasOwn(targets, activity)) targets[activity] = 1;
  for (const name of Object.keys(targets)) {
    next.gains[name] = approach(next.gains[name], targets[name], elapsed);
  }
  if (!reduced) {
    const [extraYaw, extraPitch] = stateOffset(time, next.seed, next.gains);
    yaw += extraYaw;
    pitch += extraPitch;
    const gain = idleGain(activity, Math.hypot(gesture.yaw, gesture.pitch), speaking, false);
    const [idleYaw, idlePitch] = idleOffset(time, next.seed, gain);
    yaw += idleYaw;
    pitch += idlePitch;
  }

  const command = clampMotion(yaw, pitch, next.profile, next.previous, elapsed);
  next.previous = {yaw: command.yaw, pitch: command.pitch};
  return {state: next, command};
}
