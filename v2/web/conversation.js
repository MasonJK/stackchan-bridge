const HISTORY_WINDOW = 32;
const LINE_CHARS = 80;
const SUMMARY_LIMIT = 900;

function clip(text, limit = LINE_CHARS) {
  const flat = text.replace(/\s+/g, ' ').trim();
  if (flat.length <= limit) return flat;
  return flat.slice(0, limit - 1) + '…';
}

// Keep this reduction aligned with v2/memory.py. The transcript stays in this tab;
// only the request carries the summary, and nothing is written to storage.
export function summarizeOlder(messages, limit = SUMMARY_LIMIT) {
  const lines = [];
  for (let index = 0; index < messages.length; index += 2) {
    const user = clip(messages[index].content);
    if (index + 1 < messages.length) lines.push(`사용자: ${user} / 스택찬: ${clip(messages[index + 1].content)}`);
    else lines.push(`사용자: ${user}`);
  }
  while (lines.length > 1 && lines.join('\n').length > limit) lines.shift();
  const text = lines.join('\n');
  return text.length > limit ? text.slice(0, limit) : text;
}

export function windowedTurn(history, userText) {
  const older = history.length > HISTORY_WINDOW ? history.slice(0, -HISTORY_WINDOW) : [];
  const recent = history.slice(-HISTORY_WINDOW);
  return {messages: [...recent, {role: 'user', content: userText}], summary: summarizeOlder(older)};
}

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
      const turn = windowedTurn(this.#messages, content);
      const payload = {messages: turn.messages};
      if (turn.summary) payload.summary = turn.summary;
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
