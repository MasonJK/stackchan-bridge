const transitions = {
  IDLE: ['LISTENING', 'GENERATING', 'SPEAKING', 'ERROR', 'INTERRUPTED'],
  LISTENING: ['TRANSCRIBING', 'IDLE', 'ERROR', 'INTERRUPTED', 'GENERATING'],
  TRANSCRIBING: ['GENERATING', 'IDLE', 'ERROR', 'LISTENING', 'INTERRUPTED'],
  GENERATING: ['SPEAKING', 'IDLE', 'ERROR', 'INTERRUPTED', 'LISTENING'],
  SPEAKING: ['IDLE', 'ERROR', 'INTERRUPTED', 'LISTENING', 'GENERATING'],
  INTERRUPTED: ['LISTENING', 'TRANSCRIBING', 'GENERATING', 'IDLE', 'ERROR', 'SPEAKING'],
  ERROR: ['IDLE', 'LISTENING', 'GENERATING', 'INTERRUPTED'],
};

export class Interaction {
  #operation = null;
  state = 'IDLE';

  constructor(onChange) {
    this.onChange = onChange;
  }

  get busy() {
    return this.#operation !== null;
  }

  isCurrent(operation) {
    return operation !== null && this.#operation === operation;
  }

  begin(state) {
    if (this.busy) return null;
    this.#operation = new AbortController();
    this.#change(state);
    return this.#operation;
  }

  move(operation, state) {
    if (this.isCurrent(operation) && this.state !== state) this.#change(state);
  }

  finish(operation) {
    if (!this.isCurrent(operation)) return;
    this.#operation = null;
    this.#change('IDLE');
  }

  fail(operation, error) {
    if (!this.isCurrent(operation)) return;
    this.#operation = null;
    this.#change('ERROR', error);
  }

  interrupt() {
    const operation = this.#operation;
    this.#operation = null;
    this.#change('IDLE');
    operation?.abort();
  }

  // Abort the current turn and keep a new operation in `state` (barge-in).
  cut(state) {
    const previous = this.#operation;
    this.#operation = new AbortController();
    this.#change(state);
    previous?.abort();
    return this.#operation;
  }

  show(state, error = '') {
    if (state !== this.state && !transitions[this.state].includes(state)) {
      throw new Error(`Invalid interaction transition ${this.state} → ${state}`);
    }
    this.state = state;
    this.onChange(state, error);
  }

  #change(state, error = '') {
    if (state !== this.state && !transitions[this.state].includes(state)) {
      throw new Error(`Invalid interaction transition ${this.state} → ${state}`);
    }
    this.state = state;
    this.onChange(state, error);
  }
}
