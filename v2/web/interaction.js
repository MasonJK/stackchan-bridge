const transitions = {
  IDLE: ['LISTENING', 'GENERATING', 'SPEAKING', 'ERROR'],
  LISTENING: ['TRANSCRIBING', 'IDLE', 'ERROR'],
  TRANSCRIBING: ['GENERATING', 'IDLE', 'ERROR'],
  GENERATING: ['SPEAKING', 'IDLE', 'ERROR'],
  SPEAKING: ['IDLE', 'ERROR'],
  ERROR: ['IDLE', 'LISTENING', 'GENERATING'],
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

  #change(state, error = '') {
    if (state !== this.state && !transitions[this.state].includes(state)) {
      throw new Error(`Invalid interaction transition ${this.state} → ${state}`);
    }
    this.state = state;
    this.onChange(state, error);
  }
}
