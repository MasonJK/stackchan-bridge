import {mountRobotModel} from './robot-model.js';
import {EmotionController} from './emotion.js';
import {replayFrames, STEP_MS} from './experiment-replay.js';
import {ExpressionRenderer} from './expression.js';
import {MotionController} from './motion.js?v=2.5-motion';

const poses = {
  IDLE: 'idle',
  LISTENING: 'listen',
  TRANSCRIBING: 'transcribe',
  GENERATING: 'generate',
  SPEAKING: 'speak',
  INTERRUPTED: 'listen',
  ERROR: 'error',
};

export class BehaviorRenderer {
  #emotion = new EmotionController();
  #motion = new MotionController();
  #gaze = {yaw: 0, pitch: 0};
  #motionPreference = matchMedia('(prefers-reduced-motion: reduce)');
  #displayedMood = '';
  #displayedPose = '';
  #preview = null;
  #motionPreview = null;

  constructor(robot) {
    this.robot = robot;
    mountRobotModel(robot);
    this.expression = new ExpressionRenderer(robot);
    this.head = robot.querySelector('.gaze-head');
    requestAnimationFrame(this.#render);
  }

  show(state) {
    if (state !== 'IDLE') this.endReplay();
    this.robot.dataset.behavior = poses[state] ?? 'idle';
    this.robot.dataset.turn = state;
  }

  look({yaw, pitch}) {
    this.#gaze = {yaw, pitch};
    this.robot.style.setProperty('--gaze-yaw', `${yaw.toFixed(2)}deg`);
    this.robot.style.setProperty('--gaze-pitch', `${pitch.toFixed(2)}deg`);
  }

  setEmotion(request, gesture = null) {
    this.endReplay();
    const time = performance.now();
    const previous = this.#emotion.read(time);
    const command = this.#emotion.set(request, time);
    this.#motion.trigger(command, time, previous.sustain, gesture);
  }

  stopGesture() {
    const time = performance.now();
    this.#motion.trigger({emotion: 'neutral', intensity: 0}, time, this.#emotion.read(time).sustain);
  }

  previewMotion({activity = 'idle', seed = 1, ms = 8000} = {}) {
    this.#motion.setSeed(seed);
    this.#motionPreview = {activity, until: performance.now() + ms};
  }

  #render = time => {
    if (this.#preview) {
      const clip = this.#preview;
      const index = Math.min(clip.frames.length - 1, Math.max(0, Math.floor((time - clip.started) / STEP_MS)));
      const {emotion, pose, speaking, mouthScale} = clip.frames[index];
      this.robot.dataset.replaySpeaking = String(speaking);
      this.robot.style.setProperty('--replay-mouth', mouthScale);
      this.#paint(emotion, pose, 'idle', index * STEP_MS, true);
      if (index === clip.frames.length - 1 && clip.finish) {
        clip.finish(true);
        clip.finish = null;
      }
    } else {
      const mood = this.#emotion.read(time);
      const behavior = this.robot.dataset.behavior;
      let activity = {
        idle: 'idle', listen: 'listening', transcribe: 'thinking',
        generate: 'thinking', speak: 'speaking', error: 'idle',
      }[behavior] ?? 'idle';
      if (this.#motionPreview && time >= this.#motionPreview.until) this.#motionPreview = null;
      if (this.#motionPreview) activity = this.#motionPreview.activity;
      this.robot.dataset.activity = activity;
      const pose = this.#motion.update(this.#gaze, mood, behavior === 'speak' || activity === 'speaking', time, {
        activity, reducedMotion: this.#motionPreference.matches,
      });
      this.#paint(mood, pose, behavior, time, this.#motionPreference.matches);
    }
    requestAnimationFrame(this.#render);
  };

  get replaying() { return this.#preview !== null; }

  replayDecision(decision) {
    this.endReplay();
    const frames = replayFrames(decision);
    this.robot.dataset.replay = '';
    return new Promise(finish => {
      this.#preview = {frames, finish, started: performance.now()};
    });
  }

  endReplay() {
    if (!this.#preview) return;
    this.#preview.finish?.(false);
    this.#preview = null;
    this.#motionPreview = null;
    this.#emotion = new EmotionController();
    this.#motion = new MotionController();
    delete this.robot.dataset.replay;
    delete this.robot.dataset.replaySpeaking;
    this.robot.style.removeProperty('--replay-mouth');
  }

  #paint(mood, pose, behavior, time, reducedMotion) {
    const angles = [pose.yaw.toFixed(2), pose.pitch.toFixed(2)];
    const poseKey = angles.join('|');
    if (poseKey !== this.#displayedPose) {
      this.head.style.setProperty('--pose-yaw', `${angles[0]}deg`);
      this.head.style.setProperty('--pose-pitch', `${angles[1]}deg`);
      this.#displayedPose = poseKey;
    }
    this.expression.show(mood.weights, behavior, time, reducedMotion);

    const intensity = Number(mood.intensity.toFixed(2));
    const emotion = intensity > 0 ? mood.emotion : 'neutral';
    const moodKey = `${emotion}|${intensity}`;
    if (moodKey !== this.#displayedMood) {
      this.robot.dispatchEvent(new CustomEvent('emotionchange', {detail: {emotion, intensity}}));
      this.#displayedMood = moodKey;
    }
  }
}
