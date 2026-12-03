const neutral = {
  distance: 43, eyeY: 122, eyeWidth: 13, eyeTop: 26, eyeBottom: 26,
  eyeTilt: 0, eyeAsymmetry: 0, browOpacity: 0, browLift: 0, browTilt: 0,
  mouthY: 155, mouthWidth: 17, mouthBend: 13, mouthOpening: 4.5,
  blush: .44, warmth: 0, blinkMs: 5700,
};

const expressions = {
  neutral: {eyeTop: 24, eyeBottom: 22, mouthWidth: 16, mouthBend: 11, blush: .49},
  joy: {
    eyeY: 126, eyeWidth: 16, eyeTop: 21, eyeBottom: -8,
    mouthWidth: 21, mouthBend: 18, mouthOpening: 9, blush: .84, warmth: 1, blinkMs: 3900,
  },
  curiosity: {
    distance: 41, eyeY: 119, eyeWidth: 13, eyeTop: 28, eyeBottom: 25,
    eyeTilt: 2, eyeAsymmetry: 8, browOpacity: .84, browLift: 6, browTilt: 4,
    mouthWidth: 12, mouthBend: 8, mouthOpening: 5, blush: .53, blinkMs: 5200,
  },
  surprise: {
    distance: 40, eyeY: 116, eyeWidth: 15, eyeTop: 30, eyeBottom: 30,
    browOpacity: .75, browLift: 11, mouthY: 160, mouthWidth: 9,
    mouthBend: 1, mouthOpening: 17, blush: .3, blinkMs: 7000,
  },
  concern: {
    eyeY: 124, eyeWidth: 13, eyeTop: 14, eyeBottom: 19, eyeTilt: 3,
    browOpacity: .9, browLift: 1, browTilt: 8, mouthY: 160, mouthWidth: 13,
    mouthBend: -7, mouthOpening: 4.5, blush: .49, warmth: .35, blinkMs: 4800,
  },
  calm: {
    eyeY: 125, eyeWidth: 14, eyeTop: 9, eyeBottom: 10, eyeTilt: .6,
    mouthWidth: 14, mouthBend: 8, mouthOpening: 3.5, blush: .43, blinkMs: 6400,
  },
};

const blinkSpacing = [1, .83, 1.17, .94];
const rounded = value => Number(value.toFixed(2));

function shape(x, y, width, top, bottom, tilt = 0) {
  const left = x - width;
  const right = x + width;
  const curve = width * .86;
  return `M${rounded(left)} ${rounded(y - tilt)}`
    + ` C${rounded(x - curve)} ${rounded(y - top - tilt / 2)} ${rounded(x + curve)} ${rounded(y - top + tilt / 2)} ${rounded(right)} ${rounded(y + tilt)}`
    + ` C${rounded(x + curve)} ${rounded(y + bottom + tilt / 2)} ${rounded(x - curve)} ${rounded(y + bottom - tilt / 2)} ${rounded(left)} ${rounded(y - tilt)}Z`;
}

function facialPose(weights, behavior) {
  const mood = {...neutral};
  const strengths = Object.entries(expressions).map(([name, overrides]) =>
    [Math.sqrt(weights[name]), overrides],
  );
  const total = strengths.reduce((sum, [strength]) => sum + strength, 0);
  for (const [strength, overrides] of strengths) {
    for (const [property, value] of Object.entries(overrides)) {
      mood[property] += (value - neutral[property]) * strength / Math.max(1, total);
    }
  }

  // Focus and error cues affect the neutral part of the face, leaving an active expression legible.
  const neutralWeight = Math.max(0, 1 - total + Math.sqrt(weights.neutral));
  if (behavior === 'generate' || behavior === 'transcribe') {
    mood.mouthBend -= 12 * neutralWeight;
    mood.mouthWidth -= 6 * neutralWeight;
  } else if (behavior === 'error') {
    mood.mouthBend -= 19 * neutralWeight;
    mood.mouthWidth -= 4 * neutralWeight;
  }
  return mood;
}

export class ExpressionRenderer {
  #nextBlink = null;
  #blinkIndex = 0;
  #styleKey = '';
  #pose;
  #closed = 0;

  constructor(robot) {
    this.eyes = [...robot.querySelectorAll('.eye')];
    this.brows = [...robot.querySelectorAll('.brow')];
    this.cheeks = [...robot.querySelectorAll('.cheek')];
    this.mouth = robot.querySelector('.mouth');
    this.talk = robot.querySelector('.talk');
  }

  #closure(time, period, reducedMotion) {
    if (reducedMotion) {
      this.#nextBlink = null;
      return 0;
    }
    this.#nextBlink ??= time + period * .64;
    const elapsed = time - this.#nextBlink;
    if (elapsed < 0) return 0;
    if (elapsed < 188) return Math.sin(Math.PI * elapsed / 188) ** 1.2;
    this.#blinkIndex = (this.#blinkIndex + 1) % blinkSpacing.length;
    this.#nextBlink = time + period * blinkSpacing[this.#blinkIndex];
    return 0;
  }

  show(weights, behavior, time, reducedMotion) {
    const weightsByName = Object.entries(weights).map(([name, weight]) => [name, Number(weight.toFixed(4))]);
    const key = [behavior, ...weightsByName.map(([, weight]) => weight)].join(':');
    const changed = key !== this.#styleKey;
    if (changed) {
      this.#pose = facialPose(Object.fromEntries(weightsByName), behavior);
      this.#styleKey = key;
    }
    const pose = this.#pose;
    const closure = this.#closure(time, pose.blinkMs, reducedMotion);
    if (changed || closure !== this.#closed) {
      const lid = 1 - .91 * closure;
      this.eyes.forEach((eye, index) => {
        const side = index * 2 - 1;
        const x = 160 + side * pose.distance;
        const y = pose.eyeY + closure * 4;
        const height = side * pose.eyeAsymmetry;
        eye.setAttribute('d', shape(x, y, pose.eyeWidth, (pose.eyeTop + height) * lid,
          (pose.eyeBottom + height / 2) * lid, side * pose.eyeTilt * lid));
      });
      this.#closed = closure;
    }
    if (!changed) return;
    this.brows.forEach((brow, index) => {
      const side = index * 2 - 1;
      const x = 160 + side * pose.distance;
      const y = pose.eyeY - 29 - pose.browLift - side * pose.eyeAsymmetry / 2;
      const tilt = side * pose.browTilt;
      brow.setAttribute('d', `M${x - 10} ${y - tilt} Q${x} ${y - 5} ${x + 10} ${y + tilt}`);
      brow.setAttribute('opacity', pose.browOpacity);
    });
    for (const cheek of this.cheeks) {
      const {warmth} = pose;
      cheek.setAttribute('fill', `rgb(${104 + warmth * 116} ${185 - warmth * 36} ${187 - warmth * 30})`);
      cheek.setAttribute('opacity', pose.blush);
    }
    this.mouth.setAttribute('d', shape(160, pose.mouthY, pose.mouthWidth,
      pose.mouthOpening - pose.mouthBend, pose.mouthOpening + pose.mouthBend));
    this.talk.setAttribute('rx', 11 + .18 * pose.mouthWidth);
    this.talk.setAttribute('ry', 9.5 + .17 * pose.mouthOpening);
    this.talk.setAttribute('cy', pose.mouthY + 3);
  }
}
