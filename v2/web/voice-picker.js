import {baseLanguage, responseLanguage} from './speech.js';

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
    this.preferences = new Map();
    this.hasPlayed = false;
    select.addEventListener('change', () => {
      const code = baseLanguage(language.value);
      this.preferences.set(code, select.value);
      try {
        localStorage.setItem(`${preferenceKey}:${code}`, select.value);
      } catch {
        // Keep the current selection in memory.
      }
      this.showSelection();
    });
    language.addEventListener('change', () => {
      this.hasPlayed = false;
      this.refresh();
    });
    speech.onVoicesChanged(() => this.refresh());
    this.refresh();
  }

  preferredVoice(locale) {
    const code = baseLanguage(locale);
    if (!this.preferences.has(code)) {
      let stored = '';
      try {
        // A choice saved by V2 before per-language settings is still eligible for its own language.
        stored = localStorage.getItem(`${preferenceKey}:${code}`) ?? localStorage.getItem(preferenceKey) ?? '';
      } catch {
        // Use automatic selection when storage is blocked.
      }
      this.preferences.set(code, stored);
    }
    return this.preferences.get(code);
  }

  forLocale(locale) {
    return this.speech.voiceFor(locale, this.preferredVoice(locale));
  }

  forReply(text) {
    return this.forLocale(responseLanguage(text, this.language.value));
  }

  sample() {
    return samples[baseLanguage(this.language.value)] ?? 'StackChan';
  }

  refresh() {
    const voices = this.speech.voices;
    const knownLanguages = new Set([...this.language.options].map(option => baseLanguage(option.value)));
    const languageNames = new Intl.DisplayNames(['ko'], {type: 'language'});
    for (const voice of voices) {
      const code = baseLanguage(voice.lang);
      if (knownLanguages.has(code)) continue;
      this.language.add(new Option(languageNames.of(code), voice.lang));
      knownLanguages.add(code);
    }
    const locale = this.language.value;
    const matching = voices.filter(voice => baseLanguage(voice.lang) === baseLanguage(locale));
    this.select.replaceChildren(new Option('자동 선택', ''), ...matching.map(
      voice => new Option(voiceLabel(voice), voice.voiceURI),
    ));
    this.select.value = this.preferredVoice(locale);
    if (this.select.selectedIndex < 0) this.select.value = '';
    if (!this.hasPlayed) this.showSelection();
  }

  showSelection() {
    this.hasPlayed = false;
    const label = this.select.value ? '선택한 음성' : '자동 선택';
    this.status.textContent = `${label} · ${voiceLabel(this.forLocale(this.language.value).voice)}`;
  }

  showPlayback(voice) {
    this.hasPlayed = true;
    this.status.textContent = `재생 음성 · ${voiceLabel(voice)}`;
  }
}
