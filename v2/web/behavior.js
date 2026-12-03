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
  }

  show(state) {
    this.robot.dataset.behavior = poses[state];
  }
}
