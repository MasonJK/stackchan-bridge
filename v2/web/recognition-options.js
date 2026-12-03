const deviceStatus = {
  checking: '기기 내 음성 인식 지원을 확인하는 중이에요.',
  downloadable: '언어 팩을 설치하면 기기에서 음성을 인식할 수 있어요.',
  downloading: 'Chrome에서 언어 팩을 다운로드하고 있어요.',
  installing: 'Chrome에 언어 팩을 설치하는 중이에요.',
  installFailed: '언어 팩을 설치하지 못했어요. Chrome에서 다운로드를 다시 시도할 수 있어요.',
  unavailable: '이 Chrome에서 선택한 언어의 기기 내 인식을 사용할 수 없어요.',
};

const buttonLabels = {
  downloadable: '인식 팩 설치',
  downloading: '설치 상태 확인',
  installFailed: '설치 다시 시도',
};

export class RecognitionOptions {
  #statusByLanguage = new Map();
  #useDefault = new Set();

  constructor(speech, language, panel, status, button) {
    this.speech = speech;
    this.language = language;
    this.status = status;
    this.button = button;
    panel.hidden = !speech.canListen;
    if (!speech.canListen) return;

    language.addEventListener('change', () => void this.check());
    button.addEventListener('click', () => void this.act());
    void this.check();
  }

  get processLocally() {
    const locale = this.language.value;
    return this.#statusByLanguage.get(locale) === 'available' && !this.#useDefault.has(locale);
  }

  async check() {
    const locale = this.language.value;
    const previous = this.#statusByLanguage.get(locale);
    if (previous === 'checking' || previous === 'installing') {
      this.render();
      return;
    }
    if (!this.speech.canCheckOnDevice) {
      this.setStatus(locale, 'unavailable');
      return;
    }
    this.setStatus(locale, 'checking');
    try {
      const status = await this.speech.checkOnDevice(locale);
      this.setStatus(locale, status);
    } catch {
      this.setStatus(locale, 'unavailable');
    }
  }

  async act() {
    const locale = this.language.value;
    switch (this.#statusByLanguage.get(locale)) {
      case 'available':
        if (this.processLocally) this.#useDefault.add(locale);
        else this.#useDefault.delete(locale);
        this.render();
        break;
      case 'downloading':
        await this.check();
        break;
      case 'downloadable':
      case 'installFailed':
        this.setStatus(locale, 'installing');
        try {
          const installed = await this.speech.installOnDevice(locale);
          this.setStatus(locale, installed ? 'available' : 'installFailed');
        } catch {
          this.setStatus(locale, 'installFailed');
        }
    }
  }

  setStatus(locale, status) {
    this.#statusByLanguage.set(locale, status);
    if (locale === this.language.value) this.render();
  }

  render() {
    const status = this.#statusByLanguage.get(this.language.value);
    let message = deviceStatus[status] ?? deviceStatus.unavailable;
    let action = buttonLabels[status];
    if (status === 'available') {
      message = this.processLocally ? '기기 내 음성 인식 사용 중' : 'Chrome 기본 음성 인식 사용 중';
      action = this.processLocally ? '기본 인식으로 전환' : '기기 내 인식으로 전환';
    }
    this.status.textContent = message;
    this.button.hidden = !action;
    this.button.textContent = action ?? '';
  }
}
