import {createFaceDetector} from './perception.js';

const INTERVAL_MS = 125;
const STALE_FRAME_MS = 300;
const cameraErrors = {
  NotAllowedError: 'Chrome에서 이 페이지의 카메라 권한을 허용해 주세요.',
  NotFoundError: '카메라를 찾을 수 없어요. 연결 상태를 확인해 주세요.',
  NotReadableError: '카메라를 열 수 없어요. 다른 앱에서 사용 중인지 확인해 주세요.',
  OverconstrainedError: '사용 가능한 카메라 영상 형식을 찾을 수 없어요.',
};

function release(stream) {
  stream?.getTracks().forEach(track => track.stop());
}

export class Camera {
  #session = null;

  constructor(video, {onState, onFaces, onClear}) {
    this.video = video;
    this.onState = onState;
    this.onFaces = onFaces;
    this.onClear = onClear;
  }

  get supported() {
    return Boolean(navigator.mediaDevices?.getUserMedia);
  }

  async start() {
    if (this.#session || !this.supported) return;
    const session = {lifecycle: new AbortController(), videoTime: -1, frameAt: -Infinity};
    this.#session = session;
    this.onState('starting', '얼굴 감지 모델을 불러오는 중');
    let failure = '얼굴 감지 모델을 열 수 없어요. 설치 문서의 python -m v2.gaze_assets 명령을 확인해 주세요.';

    try {
      const detector = await createFaceDetector();
      if (this.#session !== session) {
        detector.close();
        return;
      }
      session.detector = detector;
      this.onState('starting', '카메라 권한을 확인하는 중');
      failure = '카메라를 열 수 없어요. 다시 시작해 주세요.';

      const stream = await navigator.mediaDevices.getUserMedia({
        audio: false,
        video: {
          facingMode: 'user', width: {ideal: 320}, height: {ideal: 240},
          frameRate: {ideal: 15, max: 24},
        },
      });
      if (this.#session !== session) {
        release(stream);
        return;
      }

      session.stream = stream;
      for (const track of stream.getVideoTracks()) {
        track.addEventListener('ended', () => {
          if (this.#session === session) this.stop('카메라 연결이 끊겼어요. 다시 시작해 주세요.');
        }, {signal: session.lifecycle.signal});
      }
      this.video.srcObject = stream;
      await this.video.play();
      if (this.#session !== session) return;
      this.onState('active', '카메라 켜짐 · 얼굴을 찾는 중');
      this.#tick(session);
    } catch (error) {
      if (this.#session === session) this.stop(cameraErrors[error.name] ?? failure);
    }
  }

  stop(error) {
    const session = this.#session;
    this.#session = null;
    if (session) {
      clearTimeout(session.timer);
      session.lifecycle.abort();
      this.video.pause();
      this.video.srcObject = null;
      release(session.stream);
      try {
        session.detector?.close();
      } catch {
        // A failed MediaPipe graph may already have released its resources.
      }
    }
    this.onClear();
    this.onState(error ? 'error' : 'off', error ?? (this.supported ? '카메라 꺼짐' : '이 브라우저에서는 카메라에 접근할 수 없어요.'));
  }

  #tick(session) {
    if (this.#session !== session) return;
    const time = performance.now();
    try {
      if (!document.hidden && this.video.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA &&
          this.video.currentTime !== session.videoTime) {
        session.videoTime = this.video.currentTime;
        session.frameAt = time;
        this.onFaces(session.detector.detect(this.video, time), time);
      } else if (time - session.frameAt >= STALE_FRAME_MS) {
        this.onFaces([], time);
      }
    } catch {
      this.stop('얼굴 감지가 중단됐어요. 카메라를 다시 시작해 주세요.');
      return;
    }
    session.timer = setTimeout(() => this.#tick(session), Math.max(0, INTERVAL_MS - (performance.now() - time)));
  }
}
