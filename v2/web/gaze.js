const MAX_YAW = 24;
const MAX_PITCH = 13;
const CENTER_DEAD_ZONE = 0.10;
const MOVEMENT_DEAD_ZONE = 0.025;
const SMOOTH_MS = 220;

function axisOffset(value) {
  const centered = Math.max(-1, Math.min(1, 2 * value - 1));
  return Math.sign(centered) * Math.max(0, (Math.abs(centered) - CENTER_DEAD_ZONE) / (1 - CENTER_DEAD_ZONE));
}

export function gazeFor(face, mirrored = true) {
  return {
    yaw: MAX_YAW * axisOffset(mirrored ? 1 - face.x : face.x),
    pitch: MAX_PITCH * axisOffset(1 - face.y),
  };
}

export class Gaze {
  #aim = null;
  #time = null;
  #yaw = 0;
  #pitch = 0;

  update(face, time) {
    if (!face || !this.#aim ||
        Math.max(Math.abs(face.x - this.#aim.x), Math.abs(face.y - this.#aim.y)) >= MOVEMENT_DEAD_ZONE) {
      this.#aim = face;
    }
    const target = this.#aim ? gazeFor(this.#aim) : {yaw: 0, pitch: 0};
    const elapsed = this.#time === null ? 125 : Math.max(0, Math.min(175, time - this.#time));
    this.#time = time;
    const weight = 1 - Math.exp(-elapsed / SMOOTH_MS);
    this.#yaw += (target.yaw - this.#yaw) * weight;
    this.#pitch += (target.pitch - this.#pitch) * weight;
    if (Math.abs(this.#yaw) < 0.05 && !target.yaw) this.#yaw = 0;
    if (Math.abs(this.#pitch) < 0.05 && !target.pitch) this.#pitch = 0;
    return {yaw: this.#yaw, pitch: this.#pitch};
  }

  clear() {
    this.#aim = this.#time = null;
    this.#yaw = this.#pitch = 0;
    return {yaw: 0, pitch: 0};
  }
}
