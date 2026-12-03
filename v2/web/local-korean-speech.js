const formats = ['audio/webm;codecs=opus', 'audio/ogg;codecs=opus', 'audio/mp4'];
const MAX_RECORDING_MS = 20_000;
const TRANSCRIPTION_TIMEOUT_MS = 30_000;

export class LocalKoreanSpeech {
  ready = false;
  lastInferenceMs = null;

  async check() {
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) return;
    this.mimeType = formats.find(format => MediaRecorder.isTypeSupported(format));
    if (!this.mimeType) return;
    try {
      const response = await fetch('/api/speech/status', {signal: AbortSignal.timeout(3000)});
      this.ready = response.ok && (await response.json()).korean_ready === true;
    } catch {
      // Chrome's recognizer remains available when the optional server engine is missing.
    }
  }

  listen({signal, onListening, onTranscribing}) {
    const mimeType = this.mimeType;
    const upload = new AbortController();
    let finish;
    const result = new Promise((resolve, reject) => {
      let recorder;
      let stream;
      let timer;
      let settled = false;
      let processing = false;
      const chunks = [];

      function releaseMicrophone() {
        stream?.getTracks().forEach(track => track.stop());
      }

      function settle(error, text) {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        signal.removeEventListener('abort', abort);
        upload.abort();
        if (recorder) {
          recorder.ondataavailable = recorder.onerror = recorder.onstop = null;
        }
        releaseMicrophone();
        if (error) reject(error);
        else resolve(text);
      }

      function abort() {
        settle(signal.reason);
      }

      function beginTranscription() {
        if (processing) return;
        processing = true;
        clearTimeout(timer);
        timer = setTimeout(() => settle(new Error('PC의 한국어 인식 시간이 초과됐어요.')), TRANSCRIPTION_TIMEOUT_MS);
        onTranscribing();
      }

      const transcribe = async () => {
        beginTranscription();
        releaseMicrophone();
        try {
          const audio = new Blob(chunks, {type: mimeType});
          if (!audio.size) throw new Error('녹음된 음성이 없어요. 버튼을 누른 채 다시 말해 주세요.');
          const response = await fetch('/api/speech/transcribe', {
            method: 'POST', body: audio, signal: upload.signal,
          });
          const data = await response.json();
          if (!response.ok) throw new Error(data.detail || '한국어 인식에 실패했어요.');
          if (typeof data.text !== 'string' || !data.text.trim()) {
            throw new Error('한국어 문장을 인식하지 못했어요. 다시 말해 주세요.');
          }
          this.lastInferenceMs = Number.isFinite(data.inferenceMs) ? data.inferenceMs : null;
          settle(null, data.text);
        } catch (error) {
          settle(error);
        }
      };

      finish = () => {
        if (settled) return;
        if (!recorder) {
          settle(new Error('마이크가 열리는 동안 버튼을 누른 채 기다려 주세요.'));
          return;
        }
        if (recorder.state !== 'recording') return;
        beginTranscription();
        try {
          recorder.stop();
        } catch (error) {
          settle(error);
        }
      };

      signal.addEventListener('abort', abort, {once: true});
      if (signal.aborted) {
        abort();
        return;
      }
      timer = setTimeout(() => settle(new Error('마이크가 열리지 않았어요. Windows의 입력 장치를 확인해 주세요.')), 15_000);
      navigator.mediaDevices.getUserMedia({audio: {channelCount: 1}}).then(media => {
        stream = media;
        if (settled) {
          releaseMicrophone();
          return;
        }
        recorder = new MediaRecorder(stream, {mimeType, audioBitsPerSecond: 32_000});
        recorder.ondataavailable = event => {
          if (event.data.size) chunks.push(event.data);
        };
        recorder.onerror = () => settle(new Error('마이크 녹음이 중단됐어요. 다시 시도해 주세요.'));
        recorder.onstop = () => void transcribe();
        recorder.start();
        clearTimeout(timer);
        timer = setTimeout(finish, MAX_RECORDING_MS);
        onListening();
      }).catch(error => settle(new Error(error.name === 'NotAllowedError'
        ? '브라우저에서 마이크 권한을 허용해 주세요.'
        : '마이크를 열 수 없어요. Windows의 입력 장치를 확인해 주세요.')));
    });
    return {finish, result};
  }
}
