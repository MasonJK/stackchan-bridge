import {mountRobotModel} from './robot-model.js';

const poses = {
  IDLE: 'idle',
  LISTENING: 'listen',
  TRANSCRIBING: 'transcribe',
  GENERATING: 'generate',
  SPEAKING: 'speak',
  ERROR: 'error',
};

export class BehaviorRenderer {
  constructor(robot) {
    this.robot = robot;
    mountRobotModel(robot);
  }

  show(state) {
    this.robot.dataset.behavior = poses[state];
  }

  look({yaw, pitch}) {
    this.robot.style.setProperty('--gaze-yaw', `${yaw.toFixed(2)}deg`);
    this.robot.style.setProperty('--gaze-pitch', `${pitch.toFixed(2)}deg`);
  }
}
