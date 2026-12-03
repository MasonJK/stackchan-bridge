export const EMOTIONS = ['neutral', 'joy', 'curiosity', 'surprise', 'concern', 'calm'];
export const MAX_HOLD_MS = 6500;

const defaultHolds = {neutral: 3000, joy: 3000, curiosity: 4000, surprise: 850, concern: 4200, calm: 5000};
const emptyWeights = () => Object.fromEntries(EMOTIONS.map(emotion => [emotion, 0]));
const clamp = (value, min, max) => Math.min(max, Math.max(min, value));

// Smootherstep: the blend leaves and arrives with no instantaneous speed change.
export function ease(progress) {
  const t = clamp(progress, 0, 1);
  return t * t * t * (t * (t * 6 - 15) + 10);
}

export class EmotionController {
  #from = emptyWeights();
  #startedAt = 0;
  #attackMs = 0;
  #holdUntil = Infinity;
  #command = {emotion: 'neutral', intensity: 0};

  constructor({transitionMs = 500, releaseMs = 860} = {}) {
    this.transitionMs = transitionMs;
    this.releaseMs = releaseMs;
  }

  set({emotion, intensity = emotion === 'neutral' ? 0 : 1, durationMs} = {}, time = performance.now()) {
    const supported = EMOTIONS.includes(emotion);
    const strength = supported && Number.isFinite(intensity) ? clamp(intensity, 0, 1) : 0;
    const name = strength > 0 ? emotion : 'neutral';
    const hold = durationMs === null ? Infinity
      : Number.isFinite(durationMs) ? Math.min(MAX_HOLD_MS, Math.max(0, durationMs))
      : defaultHolds[name];
    this.#from = this.read(time).weights;
    this.#startedAt = time;
    this.#attackMs = name === 'neutral' ? this.releaseMs
      : name === 'surprise' ? this.transitionMs * .66 : this.transitionMs;
    this.#holdUntil = strength > 0 ? time + this.#attackMs + hold : Infinity;
    this.#command = {emotion: name, intensity: strength};
    return {...this.#command};
  }

  read(time = performance.now()) {
    const attack = this.#attackMs > 0 ? ease((time - this.#startedAt) / this.#attackMs) : 1;
    const sustain = time <= this.#holdUntil ? 1
      : this.releaseMs > 0 ? 1 - ease((time - this.#holdUntil) / this.releaseMs) : 0;
    const weights = emptyWeights();
    let emotion = 'neutral';
    let intensity = 0;
    for (const name of EMOTIONS) {
      const target = name === this.#command.emotion ? this.#command.intensity : 0;
      const weight = (this.#from[name] * (1 - attack) + target * attack) * sustain;
      weights[name] = weight;
      if (weight > intensity) {
        emotion = name;
        intensity = weight;
      }
    }
    return {emotion, intensity, weights, sustain};
  }
}
