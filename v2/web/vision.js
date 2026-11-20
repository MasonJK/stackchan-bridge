const MAX_EDGE = 768;
const MAX_IMAGE_BYTES = 384 * 1024;
const visualQuestions = [
  /^(?:이거|이게)\s*(?:뭐야|뭐예요|뭔가요)$/u,
  /^(?:지금\s*)?(?:뭐가|무엇이)\s*보(?:여|여요|이나요)$/u,
  /^(?:내가\s*)?(?:지금\s*)?(?:뭘|뭐를|무엇을)\s*들고\s*있(?:어|니|나요|습니까)$/u,
  /^(?:내가\s*)?(?:지금\s*)?들고\s*있는\s*(?:게|것이)\s*(?:뭐야|뭐예요|뭔가요|무엇인가요)$/u,
  /^what am i (?:currently )?holding(?: right now)?$/,
  /^can you see this$/,
  /^what (?:do|can) you see(?: right now)?$/,
];

export function isVisualQuestion(text) {
  const question = text.normalize('NFKC').toLowerCase().trim()
    .replace(/^(?:hey\s+)?(?:stack[\s-]*chan|스택찬(?:아)?)(?:\s*[,!:]\s*|\s+)/u, '')
    .replace(/[?.!。？！]+$/u, '').trim().replace(/\s+/g, ' ');
  return visualQuestions.some(pattern => pattern.test(question));
}

function frameIsReady(video) {
  return !video.paused && video.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA &&
    video.videoWidth > 0 && video.videoHeight > 0 &&
    video.srcObject?.getVideoTracks().some(track => track.readyState === 'live' && track.enabled && !track.muted);
}

async function jpegFrame(video, signal) {
  if (!frameIsReady(video)) throw new Error('카메라 영상이 아직 준비되지 않았어요. 잠시 뒤 다시 시도해 주세요.');
  const canvas = document.createElement('canvas');
  const factor = Math.min(1, MAX_EDGE / Math.max(video.videoWidth, video.videoHeight));
  canvas.width = Math.max(1, Math.round(video.videoWidth * factor));
  canvas.height = Math.max(1, Math.round(video.videoHeight * factor));
  const context = canvas.getContext('2d');
  if (!context) throw new Error('카메라 사진을 캡처할 수 없어요.');
  // The preview is mirrored by CSS. The image retains the camera's actual orientation.
  context.drawImage(video, 0, 0, canvas.width, canvas.height);
  const jpeg = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.72));
  signal.throwIfAborted();
  if (!jpeg || jpeg.type !== 'image/jpeg' || jpeg.size > MAX_IMAGE_BYTES) {
    throw new Error('카메라 사진을 압축할 수 없어요. 다시 시도해 주세요.');
  }
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(new Error('카메라 사진을 읽을 수 없어요.'));
    reader.readAsDataURL(jpeg);
  });
}

export class VisionInput {
  #armed = false;
  #cameraActive = false;
  #busy = false;
  #mode = null;
  #draft = '';

  constructor(video, arm, automatic, status, send) {
    this.video = video;
    this.arm = arm;
    this.automatic = automatic;
    this.status = status;
    this.send = send;
    automatic.checked = false;
    arm.addEventListener('click', () => {
      this.#armed = !this.#armed;
      this.render();
    });
    automatic.addEventListener('change', () => this.render());
    this.render();
  }

  setCameraActive(active) {
    this.#cameraActive = active;
    this.render();
  }

  setMode(mode) {
    this.#mode = mode;
    this.render();
  }

  update(busy, draft) {
    this.#busy = busy;
    this.#draft = draft;
    this.render();
  }

  disarm() {
    this.#armed = false;
    this.render();
  }

  wantsFrame(text) {
    return this.#armed || (this.automatic.checked && isVisualQuestion(text));
  }

  render() {
    this.arm.disabled = this.#busy || (!this.#cameraActive && !this.#armed);
    this.arm.setAttribute('aria-pressed', String(this.#armed));
    this.automatic.disabled = this.#busy;
    const label = this.wantsFrame(this.#draft) ? '사진과 보내기' : '보내기';
    if (this.send.textContent !== label) this.send.textContent = label;

    const destination = this.#mode === 'mock' ? '모의 모드로 전달돼요.' : 'OpenAI 모드에서는 OpenAI로 전송돼요.';
    let message;
    if (this.#armed) {
      message = this.#cameraActive
        ? '다음 질문에 카메라 사진 한 장을 붙여요. ' + destination
        : '카메라를 다시 켜거나 카메라 질문 선택을 해제해 주세요.';
    } else if (this.automatic.checked) {
      message = '시각 질문을 보내면 카메라 사진 한 장을 붙여요. ' + destination;
    } else {
      message = this.#cameraActive ? '' : '카메라를 켜면 사진과 함께 질문할 수 있어요.';
    }
    if (this.status.textContent !== message) this.status.textContent = message;
    this.status.hidden = !message;
  }

  async takeFrame(signal) {
    this.disarm();
    signal.throwIfAborted();
    if (!this.#cameraActive) throw new Error('카메라 질문을 보내려면 카메라를 먼저 켜 주세요.');
    const stream = this.video.srcObject;
    const image = await jpegFrame(this.video, signal);
    signal.throwIfAborted();
    if (!this.#cameraActive || this.video.srcObject !== stream || !frameIsReady(this.video)) {
      throw new Error('사진을 보내기 전에 카메라 연결이 끊겼어요. 다시 시도해 주세요.');
    }
    return image;
  }
}
