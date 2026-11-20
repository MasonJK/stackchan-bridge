import {EmotionController} from './emotion.js';
import {MotionController} from './motion.js';

export const STEP_MS = 20;
export const REPLAY_MS = 5600;
const LEAD_MS = 300;
const SPEECH_END_MS = 2220;
const gaze = {yaw: 0, pitch: 0};

export function replayFrames(decision, speech = true) {
  const mood = new EmotionController();
  const motion = new MotionController();
  const frames = [];
  for (let time = 0; time <= REPLAY_MS; time += STEP_MS) {
    if (time === LEAD_MS) {
      const command = mood.set({
        emotion: decision.emotion, intensity: decision.emotionIntensity, durationMs: decision.durationMs,
      }, time);
      motion.trigger(command, time, 1, decision);
    }
    const emotion = mood.read(time);
    const speaking = speech && time >= LEAD_MS && time < SPEECH_END_MS;
    const mouthScale = speaking ? .55 + .35 * (1 + Math.sin(time * Math.PI / 130)) / 2 : 1;
    frames.push({emotion, pose: motion.update(gaze, emotion, speaking, time), speaking, mouthScale});
  }
  return frames;
}

export function motionMetrics(decision) {
  const frames = replayFrames(decision, false);
  const gestures = replayFrames({...decision, emotion: 'neutral', emotionIntensity: 0}, false);
  const peak = source => Math.max(...source.map(({pose}) => Math.hypot(pose.yaw, pose.pitch)));
  let changes = 0;
  let previous = 'neutral';
  for (const {emotion} of frames) {
    const current = emotion.intensity >= .05 ? emotion.emotion : 'neutral';
    if (current !== previous) changes++;
    previous = current;
  }
  return {peakDegrees: peak(frames), gesturePeakDegrees: peak(gestures), expressionChanges: changes};
}
