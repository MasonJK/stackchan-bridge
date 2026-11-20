import {Camera} from './camera.js';
import {Gaze} from './gaze.js';
import {FaceTracker} from './perception.js';

export function attachCameraControls(renderer, onCameraActive, onFaceChange = () => {}) {
  const start = document.getElementById('camera-start');
  const stop = document.getElementById('camera-stop');
  const preview = document.getElementById('camera-preview');
  const video = document.getElementById('camera-video');
  const status = document.getElementById('camera-status');
  const faces = new FaceTracker();
  const gaze = new Gaze();
  let active = false;
  let visible = false;

  const camera = new Camera(video, {
    onState(state, message) {
      active = state === 'active';
      start.disabled = !camera.supported || active || state === 'starting';
      stop.disabled = !active && state !== 'starting';
      preview.disabled = !active;
      video.hidden = !active || !preview.checked;
      status.textContent = message;
      onCameraActive(active);
    },
    onFaces(result, time) {
      const observation = faces.update(result, time);
      renderer.look(gaze.update(observation.face, time));
      if (visible !== observation.visible) {
        visible = observation.visible;
        status.textContent = visible ? '카메라 켜짐 · 얼굴 추적 중' : '카메라 켜짐 · 얼굴을 찾는 중';
        onFaceChange(visible);
      }
    },
    onClear() {
      faces.clear();
      if (visible) onFaceChange(false);
      visible = false;
      renderer.look(gaze.clear());
    },
  });

  start.addEventListener('click', () => void camera.start());
  stop.addEventListener('click', () => camera.stop());
  preview.addEventListener('change', () => { video.hidden = !active || !preview.checked; });
  window.addEventListener('pagehide', () => camera.stop());
  camera.stop();
}
