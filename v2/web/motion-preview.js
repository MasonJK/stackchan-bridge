import {EmotionController} from './emotion.js';
import {PROFILES, frameCommand, initialState, triggerGesture} from './motion-frame.js';

const TRACE_MS = 8000;
const STEP_MS = 20;
const LEAD_MS = 400;

export function traceMotion({profile, seed, activity, emotion, intensity, durationMs}) {
  const mood = new EmotionController();
  let state = initialState(profile, seed);
  const frames = [];
  const gaze = {yaw: 0, pitch: 0};
  for (let time = 0; time <= TRACE_MS; time += STEP_MS) {
    if (time === LEAD_MS) {
      const previous = mood.read(time).sustain;
      const command = mood.set({emotion, intensity, durationMs}, time);
      state = triggerGesture(state, time, {...command, durationMs}, previous);
    }
    const result = frameCommand(state, time, {
      gaze, mood: mood.read(time), speaking: activity === 'speaking', activity, reducedMotion: false,
    });
    state = result.state;
    frames.push({time, yaw: result.command.yaw, pitch: result.command.pitch});
  }
  return frames;
}

function bounds(values) {
  return [Math.min(...values), Math.max(...values)];
}

function polyline(values, top, height) {
  const [min, max] = bounds(values);
  const span = max - min || 1;
  return values.map((value, index) => {
    const x = 36 + (600 * index) / (values.length - 1);
    const y = top + height - ((value - min) / span) * height;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(' ');
}

function readout(profile, frames) {
  const limits = PROFILES[profile];
  const [minYaw, maxYaw] = bounds(frames.map(frame => frame.yaw));
  const [minPitch, maxPitch] = bounds(frames.map(frame => frame.pitch));
  const numbers = `요 ${minYaw.toFixed(2)}°…${maxYaw.toFixed(2)}° · 피치 ${minPitch.toFixed(2)}°…${maxPitch.toFixed(2)}° · 각속도 한계 요 ${limits.yawRate}°/s, 피치 ${limits.pitchRate}°/s`;
  if (profile === 'hardware') {
    return `하드웨어 안내 · ${numbers} · 요 한계 ±20° · 피치 서보 안내 5–85°, 가운데 45° · 측정된 실기 값이 아니에요`;
  }
  return `시뮬레이터 · ${numbers} · 요 한계 ±30° · 피치 한계 ±19°`;
}

function draw(plot, profile, frames) {
  const yaw = frames.map(frame => frame.yaw);
  const pitch = frames.map(frame => frame.pitch);
  plot.replaceChildren();
  plot.setAttribute('data-profile', profile);
  const background = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
  background.setAttribute('width', '640');
  background.setAttribute('height', '180');
  background.setAttribute('fill', '#102134');
  const yawLine = document.createElementNS('http://www.w3.org/2000/svg', 'polyline');
  yawLine.setAttribute('points', polyline(yaw, 16, 64));
  yawLine.setAttribute('fill', 'none');
  yawLine.setAttribute('stroke', '#9ad7ff');
  yawLine.setAttribute('stroke-width', '2');
  const pitchLine = document.createElementNS('http://www.w3.org/2000/svg', 'polyline');
  pitchLine.setAttribute('points', polyline(pitch, 100, 64));
  pitchLine.setAttribute('fill', 'none');
  pitchLine.setAttribute('stroke', '#f3c98a');
  pitchLine.setAttribute('stroke-width', '2');
  plot.append(background, yawLine, pitchLine);
  for (const [label, y, fill] of [['요', 28, '#9ad7ff'], ['피치', 112, '#f3c98a']]) {
    const text = document.createElementNS('http://www.w3.org/2000/svg', 'text');
    text.setAttribute('x', '8');
    text.setAttribute('y', String(y));
    text.setAttribute('fill', fill);
    text.setAttribute('font-size', '11');
    text.textContent = label;
    plot.append(text);
  }
}

export function attachMotionPreview(section, renderer) {
  const profile = section.querySelector('#motion-profile');
  const activity = section.querySelector('#motion-activity');
  const seed = section.querySelector('#motion-seed');
  const readoutNode = section.querySelector('#motion-readout');
  const plot = section.querySelector('#motion-plot');
  section.querySelector('#motion-trace').addEventListener('click', () => {
    const choice = document.querySelector('#emotion-choice');
    const intensity = document.querySelector('#emotion-intensity');
    const duration = document.querySelector('#emotion-duration');
    const durationMs = duration.value === 'hold' ? null : Number(duration.value || NaN);
    const frames = traceMotion({
      profile: profile.value,
      seed: Number(seed.value || 0),
      activity: activity.value,
      emotion: choice.value,
      intensity: Number(intensity.value),
      durationMs,
    });
    draw(plot, profile.value, frames);
    readoutNode.textContent = readout(profile.value, frames);
    renderer.setEmotion({emotion: choice.value, intensity: Number(intensity.value), durationMs});
    renderer.previewMotion({activity: activity.value, seed: Number(seed.value || 0), ms: TRACE_MS});
  });
}
