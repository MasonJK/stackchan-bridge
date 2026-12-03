const speechErrors = {
  'not-allowed': '브라우저에서 마이크 권한을 허용해 주세요.',
  'service-not-allowed': '브라우저 음성 인식 서비스를 사용할 수 없어요.',
  'audio-capture': '마이크를 찾을 수 없어요. Windows 입력 장치를 확인해 주세요.',
  'no-speech': '음성이 감지되지 않았어요. 버튼을 누른 채 다시 말해 주세요.',
  network: '음성 인식에 연결하지 못했어요. 네트워크를 확인해 주세요.',
  'language-not-supported': '이 음성 언어를 브라우저에서 사용할 수 없어요.',
};

const LISTEN_TIMEOUT_MS = 45_000;
const TRANSCRIBE_TIMEOUT_MS = 8_000;

export function baseLanguage(locale) {
  return locale.toLowerCase().split('-')[0];
}

export function responseLanguage(text, fallback) {
  const prose = text.replace(/https?:\/\/\S+/g, '');
  const hangul = prose.match(/\p{Script=Hangul}/gu)?.length ?? 0;
  const latin = prose.match(/\p{Script=Latin}/gu)?.length ?? 0;
  if (hangul && hangul >= latin) return 'ko-KR';
  if (/[\p{Script=Hiragana}\p{Script=Katakana}]/u.test(prose)) return 'ja-JP';
  if (/\p{Script=Han}/u.test(prose)) return baseLanguage(fallback) === 'ja' ? 'ja-JP' : 'zh-CN';
  if (latin && ['ko', 'ja', 'zh'].includes(baseLanguage(fallback))) return 'en-US';
  return fallback;
}

export class BrowserSpeech {
  get recognitionType() {
    return window.SpeechRecognition || window.webkitSpeechRecognition;
  }

  get canListen() {
    return Boolean(this.recognitionType);
  }

  get canCheckOnDevice() {
    const recognition = this.recognitionType;
    return Boolean(recognition && 'processLocally' in recognition.prototype &&
      typeof recognition.available === 'function' && typeof recognition.install === 'function');
  }

  checkOnDevice(language) {
    return this.recognitionType.available({langs: [language], processLocally: true});
  }

  installOnDevice(language) {
    return this.recognitionType.install({langs: [language], processLocally: true});
  }

  get canSpeak() {
    return Boolean(window.speechSynthesis && window.SpeechSynthesisUtterance);
  }

  get voices() {
    return this.canSpeak ? window.speechSynthesis.getVoices() : [];
  }

  onVoicesChanged(listener) {
    if (this.canSpeak) window.speechSynthesis.addEventListener('voiceschanged', listener);
  }

  voiceFor(locale, preferredVoice) {
    const prefix = baseLanguage(locale);
    const voices = this.voices.filter(candidate => baseLanguage(candidate.lang) === prefix);
    const voice = voices.find(candidate => candidate.voiceURI === preferredVoice) ??
      voices.find(candidate => candidate.lang.toLowerCase() === locale.toLowerCase()) ??
      voices[0];
    return {voice, language: voice?.lang ?? locale};
  }

  listen({language, processLocally, signal, onTranscript, onTranscribing}) {
    const Recognition = this.recognitionType;
    const recognition = new Recognition();
    recognition.lang = language;
    recognition.continuous = false;
    recognition.interimResults = true;
    if (processLocally) recognition.processLocally = true;

    function stopRecognition(method) {
      try {
        recognition[method]();
      } catch {
        // The browser may already have stopped the microphone.
      }
    }

    let finish;
    const result = new Promise((resolve, reject) => {
      let started = false;
      let stopRequested = false;
      let awaitingResult = false;
      let settled = false;
      let timer;

      function settle(error, text) {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        signal.removeEventListener('abort', abort);
        recognition.onstart = recognition.onresult = recognition.onspeechend =
          recognition.onaudioend = recognition.onerror = recognition.onend = null;
        if (error) reject(error);
        else resolve(text);
      }

      function abort() {
        settle(signal.reason);
        stopRecognition('abort');
      }

      function deadline(message, delay) {
        clearTimeout(timer);
        timer = setTimeout(() => {
          const error = new Error(message);
          error.code = message.startsWith('음성 인식 결과가') ? 'transcribe-timeout' : 'listen-timeout';
          settle(error);
          stopRecognition('abort');
        }, delay);
      }

      function awaitTranscript() {
        if (settled || awaitingResult) return;
        awaitingResult = true;
        onTranscribing();
        deadline('음성 인식 결과가 도착하지 않았어요. 마이크 입력을 확인하고 다시 시도해 주세요.', TRANSCRIBE_TIMEOUT_MS);
      }

      finish = () => {
        if (settled || stopRequested) return;
        stopRequested = true;
        awaitTranscript();
        if (started) stopRecognition('stop');
      };

      signal.addEventListener('abort', abort, {once: true});
      recognition.onstart = () => {
        started = true;
        if (stopRequested) stopRecognition('stop');
      };
      recognition.onspeechend = awaitTranscript;
      recognition.onaudioend = awaitTranscript;
      recognition.onresult = event => {
        const segments = Array.from(event.results);
        const finalText = segments.filter(segment => segment.isFinal)
          .map(segment => segment[0].transcript).join(' ').trim();
        if (finalText) {
          // Push-to-talk uses one utterance. Its final result is enough to finish.
          settle(null, finalText);
          stopRecognition('abort');
        } else {
          onTranscript(segments.map(segment => segment[0].transcript).join(' ').trim());
        }
      };
      recognition.onerror = event => {
        const error = new Error(speechErrors[event.error] ?? '음성을 인식하지 못했어요. 다시 시도해 주세요.');
        error.code = event.error || 'recognition';
        settle(error);
      };
      recognition.onend = () => {
        const error = new Error(speechErrors['no-speech']);
        error.code = 'no-speech';
        settle(error);
      };
      deadline('마이크 사용 시간이 초과됐어요. 버튼을 누른 채 다시 말해 주세요.', LISTEN_TIMEOUT_MS);
      try {
        signal.throwIfAborted();
        recognition.start();
      } catch (error) {
        settle(error);
      }
    });

    return {finish, result};
  }

  speak(text, {voice, language, signal, onStart, onBoundary}) {
    const synthesis = window.speechSynthesis;
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = language;
    if (voice) utterance.voice = voice;
    utterance.rate = 1;

    return new Promise((resolve, reject) => {
      let timer;
      let settled = false;

      function settle(error) {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        signal.removeEventListener('abort', abort);
        utterance.onstart = utterance.onend = utterance.onerror = utterance.onboundary = null;
        if (error) reject(error);
        else resolve();
      }

      function abort() {
        settle(signal.reason);
        synthesis.cancel();
      }

      function timeout(message, ms) {
        return setTimeout(() => {
          settle(new Error(message));
          synthesis.cancel();
        }, ms);
      }

      signal.addEventListener('abort', abort, {once: true});
      utterance.onstart = () => {
        if (settled) return;
        clearTimeout(timer);
        timer = timeout('음성 재생 시간이 초과됐어요.', Math.max(45_000, Math.min(240_000, text.length * 250)));
        onStart();
      };
      utterance.onboundary = event => {
        if (settled || !onBoundary) return;
        onBoundary((event.charIndex || 0) + (event.charLength || 0));
      };
      utterance.onend = () => settle();
      utterance.onerror = () => settle(new Error('음성 재생에 실패했어요. Windows의 음성 설정을 확인해 주세요.'));
      timer = timeout('음성 재생이 시작되지 않았어요. 브라우저의 음성 설정을 확인해 주세요.', 7000);
      try {
        signal.throwIfAborted();
        synthesis.speak(utterance);
      } catch (error) {
        settle(error);
      }
    });
  }
}
