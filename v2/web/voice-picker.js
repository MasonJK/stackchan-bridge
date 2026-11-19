const preferenceKey = 'stackchan-v2-voice';
const samples = {
  ko: '안녕, 나는 스택찬이야. 만나서 반가워!',
  en: 'Hello, I’m StackChan. Nice to meet you!',
  ja: 'こんにちは、スタックチャンです。よろしくね！',
  zh: '你好，我是 StackChan。很高兴认识你！',
};

function voiceLabel(voice) {
  return voice ? `${voice.name} (${voice.lang})` : '브라우저 기본 음성 (이름을 확인할 수 없어요)';
}

export class VoicePicker {
  constructor(speech, select, language, status) {
    this.speech = speech;
    this.select = select;
    this.language = language;
    this.status = status;
    this.preferredVoice = '';
    this.hasPlayed = false;
    try {
      this.preferredVoice = localStorage.getItem(preferenceKey) || '';
    } catch {
      // The selection still works for the current tab when storage is blocked.
    }
    select.addEventListener('change', () => {
      this.preferredVoice = select.value;
      try {
        localStorage.setItem(preferenceKey, this.preferredVoice);
      } catch {
        // Keep the current selection in memory.
      }
      this.showSelection();
    });
    language.addEventListener('change', () => this.showSelection());
    speech.onVoicesChanged(() => this.refresh());
    this.refresh();
  }

  resolve(text) {
    return this.speech.voiceFor(text, this.language.value, this.preferredVoice);
  }

  sample() {
    const {language} = this.resolve('');
    return samples[language.toLowerCase().split('-')[0]] ?? samples.en;
  }

  refresh() {
    this.select.replaceChildren(new Option('자동 선택', ''), ...this.speech.voices.map(
      voice => new Option(voiceLabel(voice), voice.voiceURI),
    ));
    this.select.value = this.preferredVoice;
    if (this.select.selectedIndex < 0) this.select.value = '';
    if (!this.hasPlayed) this.showSelection();
  }

  showSelection() {
    this.hasPlayed = false;
    const label = this.select.value ? '선택한 음성' : '자동 선택';
    this.status.textContent = `${label} · ${voiceLabel(this.resolve('').voice)}`;
  }

  showPlayback(voice) {
    this.hasPlayed = true;
    this.status.textContent = `재생 음성 · ${voiceLabel(voice)}`;
  }
}
