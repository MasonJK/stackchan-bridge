const assets = new URL('./vendor/mediapipe/', import.meta.url);
const HOLD_MS = 650;
const clamp01 = value => Math.max(0, Math.min(1, value));
let pendingSetup = Promise.resolve();

export function normalizeFace(detection, width, height) {
  const box = detection.boundingBox;
  if (!box || !(width > 0 && height > 0)) return null;
  const left = clamp01(box.originX / width);
  const top = clamp01(box.originY / height);
  const right = clamp01((box.originX + box.width) / width);
  const bottom = clamp01((box.originY + box.height) / height);
  if (!(right > left && bottom > top)) return null;
  return {
    x: (left + right) / 2,
    y: (top + bottom) / 2,
    bounds: {left, top, width: right - left, height: bottom - top},
    confidence: detection.categories?.[0]?.score ?? null,
  };
}

export function createFaceDetector() {
  // MediaPipe's WASM loader shares runtime setup state across starts.
  const setup = pendingSetup.then(loadFaceDetector);
  pendingSetup = setup.catch(() => {});
  return setup;
}

async function loadFaceDetector() {
  const bundle = new URL('vision_bundle.mjs', assets);
  const model = new URL('blaze_face_short_range.tflite', assets);
  // Report an actionable setup error before opening the camera.
  const installed = await fetch(model, {method: 'HEAD'});
  if (!installed.ok) throw new Error('Face detector model is unavailable');
  const {FaceDetector, FilesetResolver} = await import(bundle.href);
  const fileset = await FilesetResolver.forVisionTasks(new URL('wasm', assets).href);
  const detector = await FaceDetector.createFromOptions(fileset, {
    baseOptions: {modelAssetPath: model.href, delegate: 'CPU'},
    runningMode: 'VIDEO',
    minDetectionConfidence: 0.55,
  });
  return {
    detect(video, time) {
      const {detections} = detector.detectForVideo(video, time);
      return detections.map(face => normalizeFace(face, video.videoWidth, video.videoHeight)).filter(Boolean);
    },
    close() { detector.close(); },
  };
}

function nearestFace(faces, anchor) {
  if (!anchor) return null;
  let nearest = null;
  let distance = Math.min(0.32, Math.max(0.22, Math.max(anchor.bounds.width, anchor.bounds.height) * 0.7));
  for (const face of faces) {
    const delta = Math.hypot(face.x - anchor.x, face.y - anchor.y);
    if (delta < distance) {
      nearest = face;
      distance = delta;
    }
  }
  return nearest;
}

const score = face => face.bounds.width * face.bounds.height * (face.confidence ?? 1);

export class FaceTracker {
  #target = null;
  #candidate = null;
  #lastSeen = -Infinity;

  update(faces, time) {
    if (time - this.#lastSeen > HOLD_MS) this.#target = null;
    const nearby = nearestFace(faces, this.#target ?? this.#candidate);
    if (this.#target && !nearby) return this.observation;
    const next = nearby ?? faces.reduce((best, current) => (
      !best || score(current) > score(best) ? current : best
    ), null);
    if (!this.#target && !nearby) {
      this.#candidate = next;
      return this.observation;
    }
    this.#candidate = null;
    this.#target = next;
    this.#lastSeen = time;
    return this.observation;
  }

  get observation() {
    return {visible: this.#target !== null, face: this.#target};
  }

  clear() {
    this.#target = null;
    this.#candidate = null;
    this.#lastSeen = -Infinity;
  }
}
