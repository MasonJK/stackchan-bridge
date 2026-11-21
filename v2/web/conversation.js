const HISTORY_WINDOW = 32;

export class Conversation {
  #messages = [];
  #pending = null;

  constructor(onChange) {
    this.onChange = onChange;
  }

  recentHistory() {
    return this.#messages.slice(-4).map(({role, content}) => ({role, content: content.slice(0, 1200)}));
  }

  async send(content, signal, image) {
    const user = {role: 'user', content};
    this.#pending = user;
    this.#notify('pending');
    try {
      const payload = {messages: [...this.#messages.slice(-HISTORY_WINDOW), user]};
      if (image) payload.image = image;
      const response = await fetch('/api/reply', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(payload),
        signal,
      });
      const data = await response.json();
      if (!response.ok) {
        const error = new Error(data.detail || '답변을 불러오지 못했어요.');
        error.diagnostic = data.diagnostic;
        throw error;
      }
      signal.throwIfAborted();
      if (this.#pending !== user) throw new DOMException('Superseded reply', 'AbortError');
      if (typeof data.text !== 'string' || !data.text.trim()) throw new Error('빈 답변이 도착했어요.');
      const assistant = {role: 'assistant', content: data.text};
      this.#messages.push(user, assistant);
      this.#pending = null;
      this.#notify('reply');
      return data;
    } finally {
      if (this.#pending === user) {
        this.#pending = null;
        this.#notify('discard');
      }
    }
  }

  clear() {
    this.#messages = [];
    this.#pending = null;
    this.#notify('clear');
  }

  #notify(change) {
    const messages = this.#pending ? [...this.#messages, this.#pending] : this.#messages;
    this.onChange(messages, change);
  }
}
