const shells = [
  ['.head-shell', {width: 224, height: 156, depth: 96, radius: 40, bevel: 9, vents: true}],
  ['.neck-shell', {width: 48, height: 45, depth: 42, radius: 16, bevel: 5}],
  ['.base-shell', {width: 146, height: 37, depth: 112, radius: 17, bevel: 7}],
];

const units = value => `calc(${value.toFixed(3)} * var(--u))`;

function roundedRing({width, height, radius}, inset, z) {
  const x = width / 2 - radius;
  const y = height / 2 - radius;
  const corners = [[x, -y], [x, y], [-x, y], [-x, -y]];
  const steps = 5;
  const points = corners.flatMap(([cx, cy], corner) =>
    Array.from({length: steps + 1}, (_, step) => {
      const angle = (corner - 1 + step / steps) * Math.PI / 2;
      return {
        x: cx + (radius - inset) * Math.cos(angle),
        y: cy + (radius - inset) * Math.sin(angle),
      };
    }),
  );
  return {inset, z, points};
}

function addCap(shell, shape, ring, front) {
  const cap = (front && shell.querySelector('.shell-front')) || document.createElement('div');
  cap.classList.add('shell-cap', front ? 'shell-front' : 'shell-back');
  Object.assign(cap.style, {
    width: units(shape.width - 2 * ring.inset),
    height: units(shape.height - 2 * ring.inset),
    borderRadius: units(shape.radius - ring.inset),
    transform: `translate3d(-50%, -50%, ${units(ring.z)}) rotateY(${front ? 0 : 180}deg)`,
  });
  shell.append(cap);
}

function ringEdge({points}, index) {
  const a = points[index];
  const b = points[(index + 1) % points.length];
  return {
    x: (a.x + b.x) / 2,
    y: (a.y + b.y) / 2,
    width: Math.hypot(b.x - a.x, b.y - a.y),
    angle: Math.atan2(b.y - a.y, b.x - a.x),
  };
}

function panel(frontRing, backRing, index, vents) {
  const front = ringEdge(frontRing, index);
  const back = ringEdge(backRing, index);
  const {angle} = front;
  const sin = Math.sin(angle);
  const cos = Math.cos(angle);
  // The panel's x axis runs along the edge and its y axis joins the two rings.
  const inset = (front.y - back.y) * cos - (front.x - back.x) * sin;
  const depth = frontRing.z - backRing.z;
  const tilt = Math.atan2(depth, inset);
  const width = Math.max(front.width, back.width);
  const frontGap = 50 * (width - front.width) / width;
  const backGap = 50 * (width - back.width) / width;
  const light = Math.sin(tilt) * (-.32 * sin + .64 * cos) + .6 * Math.cos(tilt);
  const side = document.createElement('div');
  side.className = 'shell-side';
  if (vents && !frontRing.inset && !backRing.inset && width > 40 && Math.abs(sin) > .99) {
    side.classList.add('shell-vents');
  }
  Object.assign(side.style, {
    // A small overlap covers the antialiasing seams between neighboring panels.
    width: units(width + .65),
    height: units(Math.hypot(depth, inset) + .5),
    transform: `translate3d(${units((front.x + back.x) / 2)}, ${units((front.y + back.y) / 2)}, ${units((frontRing.z + backRing.z) / 2)})
      translate(-50%, -50%) rotateZ(${angle}rad) rotateX(${tilt}rad)`,
    clipPath: `polygon(${backGap}% 0, ${100 - backGap}% 0, ${100 - frontGap}% 100%, ${frontGap}% 100%)`,
  });
  side.style.setProperty('--tone-offset', `${Math.round(27 * light - 5)}%`);
  return side;
}

export function mountRobotModel(robot) {
  for (const [selector, shape] of shells) {
    const shell = robot.querySelector(selector);
    const half = shape.depth / 2;
    const rings = [
      roundedRing(shape, shape.bevel, half),
      roundedRing(shape, 0, half - shape.bevel),
      roundedRing(shape, 0, -half + shape.bevel),
      roundedRing(shape, shape.bevel, -half),
    ];
    const sides = document.createDocumentFragment();
    for (let band = 0; band < rings.length - 1; band++) {
      rings[band].points.forEach((_, index) => {
        sides.append(panel(rings[band], rings[band + 1], index, shape.vents));
      });
    }
    shell.prepend(sides);
    addCap(shell, shape, rings[0], true);
    addCap(shell, shape, rings.at(-1), false);
  }
}
