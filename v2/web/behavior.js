import {mountRobotModel} from './robot-model.js';
import {EmotionController} from './emotion.js';
import {ExpressionRenderer} from './expression.js';
import {MotionController} from './motion.js?v=2.4-b2';

const poses = {
  IDLE: 'idle',
  LISTENING: 'listen',
  TRANSCRIBING: 'transcribe',
  GENERATING: 'generate',
  SPEAKING: 'speak',
  ERROR: 'error',
};

export class BehaviorRenderer {
  #emotion = new EmotionController();
  #motion = new MotionController();
  #gaze = {yaw: 0, pitch: 0};
  #motionPreference = matchMedia('(prefers-reduced-motion: reduce)');
  #displayedMood = '';
  #displayedPose = '';

  constructor(robot) {
    this.robot = robot;
    mountRobotModel(robot);
    this.expression = new ExpressionRenderer(robot);
    this.head = robot.querySelector('.gaze-head');
    requestAnimationFrame(this.#render);
  }

  show(state) {
    this.robot.dataset.behavior = poses[state];
  }

  look({yaw, pitch}) {
    this.#gaze = {yaw, pitch};
    this.robot.style.setProperty('--gaze-yaw', `${yaw.toFixed(2)}deg`);
    this.robot.style.setProperty('--gaze-pitch', `${pitch.toFixed(2)}deg`);
  }

  setEmotion(request, gesture = null) {
    const time = performance.now();
    const previous = this.#emotion.read(time);
    const command = this.#emotion.set(request, time);
    this.#motion.trigger(command, time, previous.sustain, gesture);
  }

  stopGesture() {
    const time = performance.now();
    this.#motion.trigger({emotion: 'neutral', intensity: 0}, time, this.#emotion.read(time).sustain);
  }

  #render = time => {
    const mood = this.#emotion.read(time);
    const behavior = this.robot.dataset.behavior;
    const pose = this.#motion.update(this.#gaze, mood, behavior === 'speak', time);
    const angles = [pose.yaw.toFixed(2), pose.pitch.toFixed(2)];
    const poseKey = angles.join('|');
    if (poseKey !== this.#displayedPose) {
      this.head.style.setProperty('--pose-yaw', `${angles[0]}deg`);
      this.head.style.setProperty('--pose-pitch', `${angles[1]}deg`);
      this.#displayedPose = poseKey;
    }
    this.expression.show(mood.weights, behavior, time, this.#motionPreference.matches);

    const intensity = Number(mood.intensity.toFixed(2));
    const emotion = intensity > 0 ? mood.emotion : 'neutral';
    const moodKey = `${emotion}|${intensity}`;
    if (moodKey !== this.#displayedMood) {
      this.robot.dispatchEvent(new CustomEvent('emotionchange', {detail: {emotion, intensity}}));
      this.#displayedMood = moodKey;
    }
    requestAnimationFrame(this.#render);
  };
}
