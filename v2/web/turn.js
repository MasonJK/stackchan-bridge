// Pure spoken turn-taking. No DOM and no audio. Keep this aligned with v2/turn.py.
//
// Barge-in keeps a heard prefix (or "(끊김)" when the heard span is unknown) and
// leaves the unspoken tail out of the transcript, so the 16-turn window and the
// older summary never treat it as something the user heard. Stop does not do this.
// While speaking, recognition is ignored unless it is an explicit user turn or
// the level reaches ECHO_LEVEL. That is not acoustic echo cancellation.

export const PHASES = ['idle', 'listening', 'thinking', 'speaking', 'interrupted', 'error'];
export const LISTEN_TIMEOUT_MS = 45_000;
export const TRANSCRIBE_TIMEOUT_MS = 8_000;
export const THINK_TIMEOUT_MS = 45_000;
export const TTS_START_TIMEOUT_MS = 7_000;
export const ECHO_LEVEL = 0.72;
export const ECHO_TAIL_MS = 400;
export const MAX_RETRIES = 1;
export const MAX_DRAFT = 4000;
export const UNHEARD = '(끊김)';
export const CUT_MARK = '…(끊김)';
const RETRYABLE = new Set(['no-speech', 'network']);
const HEARD_EVENTS = new Set(['partial', 'final', 'speech_end', 'listen', 'barge', 'voice']);
const DEADLINE_FIRST = new Set([
  'final', 'reply', 'tts_start', 'tts_end', 'recognition_error', 'reply_error', 'tts_error',
]);

export const MESSAGES = {
  'not-allowed': '브라우저에서 마이크 권한을 허용해 주세요.',
  'service-not-allowed': '브라우저 음성 인식 서비스를 사용할 수 없어요.',
  'audio-capture': '마이크를 찾을 수 없어요. Windows 입력 장치를 확인해 주세요.',
  'no-speech': '음성이 감지되지 않았어요. 버튼을 누른 채 다시 말해 주세요.',
  network: '음성 인식에 연결하지 못했어요. 네트워크를 확인해 주세요.',
  'language-not-supported': '이 음성 언어를 브라우저에서 사용할 수 없어요.',
  'listen-timeout': '마이크 사용 시간이 초과됐어요. 버튼을 누른 채 다시 말해 주세요.',
  'transcribe-timeout': '음성 인식 결과가 도착하지 않았어요. 마이크 입력을 확인하고 다시 시도해 주세요.',
  'think-timeout': '응답 시간이 초과됐어요. 다시 보내 주세요.',
  'tts-start-timeout': '음성 재생이 시작되지 않았어요. 브라우저의 음성 설정을 확인해 주세요.',
  'tts-timeout': '음성 재생 시간이 초과됐어요.',
  'tts-error': '음성 재생에 실패했어요. Windows의 음성 설정을 확인해 주세요.',
  recognition: '음성을 인식하지 못했어요. 다시 시도해 주세요.',
  empty: '빈 답변이 도착했어요.',
  reply: '대화를 계속할 수 없어요. 다시 시도해 주세요.',
};

export function initialTurn(time = 0) {
  return {
    phase: 'idle', ui: 'IDLE', activity: 'idle', since: Math.trunc(time), deadline: null,
    turn: 0, retries: 0, echoUntil: 0, tts: 'off', started: false, spokenChars: 0,
    planned: '', committed: false, draft: '', baseDraft: '', pendingText: '',
    autoSend: false, voice: true, error: '', note: '',
  };
}

export function heardReply(planned, spokenChars, started) {
  const text = planned || '';
  let spoken = Number(spokenChars);
  if (!Number.isFinite(spoken)) spoken = 0;
  spoken = Math.trunc(spoken);
  if (spoken < 0) spoken = 0;
  if (!started || spoken <= 0 || !text) return {content: UNHEARD, interrupted: true, heard: ''};
  if (spoken >= text.length) return {content: text, interrupted: false, heard: text};
  const prefix = text.slice(0, spoken).trim();
  if (!prefix) return {content: UNHEARD, interrupted: true, heard: ''};
  return {content: `${prefix}${CUT_MARK}`, interrupted: true, heard: prefix};
}

export function mergeDraft(base, transcript) {
  return [String(base || '').trimEnd(), String(transcript || '').trim()].filter(Boolean).join(' ').slice(0, MAX_DRAFT);
}

function copy(state) {
  return {...state};
}

function accepted(event) {
  if (event.userTurn === true) return true;
  return typeof event.level === 'number' && event.level >= ECHO_LEVEL;
}

function guarded(state, time) {
  if (state.phase === 'speaking') return true;
  return Boolean(state.echoUntil) && time < state.echoUntil;
}

function echoRejected(state, event, time) {
  const kind = event.type;
  if (kind === 'release' || kind === 'barge') return false;
  if (!HEARD_EVENTS.has(kind)) return false;
  if (!guarded(state, time)) return false;
  return !accepted(event);
}

function isBarge(state, event) {
  if (state.phase !== 'speaking' && state.phase !== 'thinking') return false;
  return (event.type === 'listen' || event.type === 'voice' || event.type === 'partial') && accepted(event);
}

function deadlineHit(state, time) {
  return typeof state.deadline === 'number' && time >= state.deadline;
}

function idle(state, time) {
  const turn = state.turn;
  const next = initialTurn(time);
  next.turn = turn;
  return next;
}

function fail(state, time, message, code) {
  const effects = [];
  let visible = message;
  if ((state.phase === 'listening' || state.phase === 'interrupted') && (state.draft || state.baseDraft)) {
    const text = mergeDraft(state.baseDraft, state.draft);
    if (text) {
      effects.push({type: 'fill_draft', text});
      if (state.draft) visible = `${message} 입력창에 남은 문장을 수정해서 보낼 수 있어요.`;
    }
  }
  if (state.phase === 'thinking' && !state.committed && state.pendingText) {
    effects.push({type: 'restore_draft', text: state.pendingText});
  }
  effects.push({type: 'fail', message: visible, code});
  const next = initialTurn(time);
  next.phase = 'error';
  next.ui = 'ERROR';
  next.turn = state.turn + 1;
  next.error = visible;
  return {state: next, effects};
}

function timeout(state, time) {
  if (state.ui === 'TRANSCRIBING') return fail(state, time, MESSAGES['transcribe-timeout'], 'transcribe-timeout');
  if (state.phase === 'thinking' && state.tts === 'queued') {
    return fail(state, time, MESSAGES['tts-start-timeout'], 'tts-start-timeout');
  }
  if (state.phase === 'thinking') return fail(state, time, MESSAGES['think-timeout'], 'think-timeout');
  if (state.phase === 'speaking') return fail(state, time, MESSAGES['tts-timeout'], 'tts-timeout');
  if (state.phase === 'listening' || state.phase === 'interrupted') {
    return fail(state, time, MESSAGES['listen-timeout'], 'listen-timeout');
  }
  return {state, effects: [{type: 'ignore', reason: 'timeout'}]};
}

function beginListen(state, event, time) {
  return {
    state: {
      ...state,
      phase: 'listening', ui: 'LISTENING', activity: 'listening', since: time,
      deadline: time + LISTEN_TIMEOUT_MS, retries: 0, error: '', note: '',
      baseDraft: String(event.baseDraft || ''), draft: '', autoSend: Boolean(event.autoSend),
      voice: event.voice === undefined ? true : Boolean(event.voice), echoUntil: 0,
    },
    effects: [{type: 'activity', value: 'listening'}, {type: 'listen'}],
  };
}

function beginThinking(state, time, text, voice, effects) {
  const next = {
    ...state,
    turn: state.turn + 1, phase: 'thinking', ui: 'GENERATING', activity: 'thinking', since: time,
    deadline: time + THINK_TIMEOUT_MS, pendingText: text, planned: '', spokenChars: 0, started: false,
    committed: false, tts: 'off', error: '', note: '', draft: '', echoUntil: 0, voice: Boolean(voice),
  };
  effects.push({type: 'stop_listen'});
  effects.push({type: 'activity', value: 'thinking'});
  effects.push({type: 'submit', text, turn: next.turn, voice: Boolean(voice)});
  return next;
}

function barge(state, event, time, listen) {
  const effects = [{type: 'cut', ui: 'INTERRUPTED'}];
  if (state.committed) {
    const marked = heardReply(state.planned, state.spokenChars, state.started);
    effects.push({type: 'mark_partial', ...marked, turn: state.turn});
  } else {
    effects.push({type: 'drop_unheard', turn: state.turn});
  }
  const incoming = typeof event.text === 'string' ? event.text : '';
  const next = {
    ...state,
    turn: state.turn + 1, phase: 'interrupted', ui: 'INTERRUPTED', activity: 'listening', since: time,
    deadline: time + LISTEN_TIMEOUT_MS, echoUntil: time + ECHO_TAIL_MS, tts: 'off', started: false,
    spokenChars: 0, planned: '', committed: false, pendingText: '', retries: 0, error: '', note: '',
    baseDraft: '', draft: incoming.trim(),
    autoSend: Object.hasOwn(event, 'autoSend') ? Boolean(event.autoSend) : false,
    voice: Boolean(event.voice ?? state.voice),
  };
  effects.push({type: 'activity', value: 'listening'});
  if (listen) effects.push({type: 'listen'});
  if (next.draft) effects.push({type: 'fill_draft', text: next.draft});
  return {state: next, effects};
}

function armTranscribe(state, time) {
  if (state.ui === 'TRANSCRIBING') return {state, effects: []};
  return {
    state: {...state, ui: 'TRANSCRIBING', activity: 'thinking', since: time, deadline: time + TRANSCRIBE_TIMEOUT_MS, note: ''},
    effects: [{type: 'await_transcript'}, {type: 'activity', value: 'thinking'}],
  };
}

function onListen(state, event, time) {
  if (state.phase === 'listening' || state.phase === 'interrupted') {
    return {state, effects: [{type: 'ignore', reason: 'listening'}]};
  }
  if (state.phase !== 'idle' && state.phase !== 'error') return {state, effects: [{type: 'ignore', reason: 'listen'}]};
  return beginListen(state, event, time);
}

function onPartial(state, event) {
  if (state.phase !== 'listening' && state.phase !== 'interrupted') {
    return {state, effects: [{type: 'ignore', reason: 'partial'}]};
  }
  const text = typeof event.text === 'string' ? event.text.trim() : '';
  const next = {...state, draft: text, note: ''};
  return {state: next, effects: [{type: 'fill_draft', text: mergeDraft(next.baseDraft, next.draft)}]};
}

function onSpeechEnd(state, time) {
  if (state.phase !== 'listening' && state.phase !== 'interrupted') {
    return {state, effects: [{type: 'ignore', reason: 'speech_end'}]};
  }
  return armTranscribe(state, time);
}

function onRelease(state, time) {
  if (state.phase !== 'listening' && state.phase !== 'interrupted') {
    return {state, effects: [{type: 'ignore', reason: 'release'}]};
  }
  return armTranscribe(state, time);
}

function onFinal(state, event, time) {
  if ((state.phase === 'speaking' || state.phase === 'thinking') && accepted(event)) {
    const cut = barge(state, event, time, false);
    const text = mergeDraft('', event.text || cut.state.draft);
    const auto = Object.hasOwn(event, 'autoSend') ? Boolean(event.autoSend) : false;
    if (auto && text.trim()) {
      const effects = cut.effects;
      return {state: beginThinking(cut.state, time, text.trim(), cut.state.voice, effects), effects};
    }
    const effects = cut.effects;
    if (text) effects.push({type: 'fill_draft', text});
    effects.push({type: 'halt'});
    const next = idle(cut.state, time);
    next.turn += 1;
    return {state: next, effects};
  }
  if (state.phase !== 'listening' && state.phase !== 'interrupted') {
    return {state, effects: [{type: 'ignore', reason: 'final'}]};
  }
  const supplied = event.text !== undefined && event.text !== null ? event.text : state.draft;
  const text = mergeDraft(state.baseDraft, supplied);
  const effects = [];
  if (text) effects.push({type: 'fill_draft', text});
  const auto = Object.hasOwn(event, 'autoSend') ? Boolean(event.autoSend) : state.autoSend;
  const voice = Object.hasOwn(event, 'voice') ? Boolean(event.voice) : state.voice;
  if (auto && !String(state.baseDraft).trim() && text.trim()) {
    return {state: beginThinking(state, time, text.trim(), voice, effects), effects};
  }
  effects.push({type: 'stop_listen'}, {type: 'end_listen'});
  return {state: idle(state, time), effects};
}

function onRecognitionError(state, event, time) {
  if (state.phase !== 'listening' && state.phase !== 'interrupted') {
    return {state, effects: [{type: 'ignore', reason: 'recognition'}]};
  }
  const code = String(event.code || 'recognition');
  const message = event.message || MESSAGES[code] || MESSAGES.recognition;
  if (RETRYABLE.has(code) && state.retries < MAX_RETRIES) {
    return {
      state: {
        ...state, retries: state.retries + 1, since: time, deadline: time + LISTEN_TIMEOUT_MS,
        ui: state.phase === 'listening' ? 'LISTENING' : 'INTERRUPTED', note: '다시 듣는 중', error: '',
      },
      effects: [{type: 'retry_listen'}, {type: 'status', text: '다시 듣는 중'}],
    };
  }
  return fail(state, time, message, code);
}

function onSubmit(state, event, time) {
  if (state.phase !== 'idle' && state.phase !== 'error') return {state, effects: [{type: 'ignore', reason: 'busy'}]};
  const text = typeof event.text === 'string' ? event.text : '';
  if (!text.trim()) return {state, effects: [{type: 'ignore', reason: 'empty'}]};
  const effects = [];
  return {state: beginThinking(state, time, text.trim(), event.voice !== undefined ? Boolean(event.voice) : true, effects), effects};
}

function onReply(state, event, time) {
  if (event.turn !== state.turn || state.phase !== 'thinking' || state.tts !== 'off') {
    return {state, effects: [{type: 'discard_reply', turn: event.turn}]};
  }
  if (typeof event.text !== 'string' || !event.text.trim()) return fail(state, time, MESSAGES.empty, 'empty');
  const text = event.text.trim();
  const voice = Object.hasOwn(event, 'voice') ? Boolean(event.voice) : state.voice;
  const next = {...state, planned: text, committed: true, spokenChars: 0, started: false, pendingText: ''};
  const effects = [{type: 'commit_reply', text, turn: state.turn}];
  if (voice) {
    next.tts = 'queued';
    next.deadline = time + TTS_START_TIMEOUT_MS;
    effects.push({type: 'speak', text, turn: state.turn});
    return {state: next, effects};
  }
  effects.push({type: 'finish'});
  const done = idle(next, time);
  done.turn += 1;
  return {state: done, effects};
}

function onReplyError(state, event, time) {
  if (event.turn !== state.turn || state.phase !== 'thinking') {
    return {state, effects: [{type: 'ignore', reason: 'stale_reply'}]};
  }
  return fail(state, time, event.message || MESSAGES.reply, 'reply');
}

function onTtsStart(state, event, time) {
  if (event.turn !== state.turn || state.tts !== 'queued') return {state, effects: [{type: 'ignore', reason: 'stale_tts'}]};
  const span = Math.max(45_000, Math.min(240_000, state.planned.length * 250));
  return {
    state: {
      ...state, phase: 'speaking', ui: 'SPEAKING', activity: 'speaking', tts: 'active', started: true,
      since: time, note: '', deadline: time + span,
    },
    effects: [{type: 'activity', value: 'speaking'}],
  };
}

function onBoundary(state, event) {
  if (state.phase !== 'speaking' || event.turn !== state.turn || state.tts !== 'active') {
    return {state, effects: [{type: 'ignore', reason: 'stale_tts'}]};
  }
  if (typeof event.charIndex !== 'number') return {state, effects: []};
  let index = Math.trunc(event.charIndex);
  if (index < 0) index = 0;
  if (index > state.planned.length) index = state.planned.length;
  if (index <= state.spokenChars) return {state, effects: []};
  return {state: {...state, spokenChars: index}, effects: []};
}

function onTtsEnd(state, event, time) {
  // Some engines report the end without a start. The reply is already on screen.
  const ended = state.tts === 'active' && state.phase === 'speaking';
  const missedStart = state.tts === 'queued' && state.phase === 'thinking';
  if (event.turn !== state.turn || !(ended || missedStart)) {
    return {state, effects: [{type: 'ignore', reason: 'stale_tts'}]};
  }
  const next = idle(state, time);
  next.turn += 1;
  return {state: next, effects: [{type: 'finish'}]};
}

function onTtsError(state, event, time) {
  if (event.turn !== state.turn || (state.phase !== 'speaking' && state.phase !== 'thinking')) {
    return {state, effects: [{type: 'ignore', reason: 'stale_tts'}]};
  }
  return fail(state, time, event.message || MESSAGES['tts-error'], 'tts-error');
}

function onClear(state, time) {
  const effects = [];
  if (state.phase !== 'idle' || state.tts !== 'off') effects.push({type: 'halt'});
  const fresh = initialTurn(time);
  fresh.turn = state.turn + 1;
  effects.push({type: 'clear'}, {type: 'restore_draft', text: ''});
  return {state: fresh, effects};
}

function onStop(state, time, keepDraft) {
  if (state.phase === 'idle' && state.tts === 'off') return {state, effects: []};
  const effects = [];
  if (keepDraft && (state.phase === 'listening' || state.phase === 'interrupted')) {
    effects.push({type: 'restore_draft', text: state.baseDraft});
  } else if (keepDraft && state.phase === 'thinking' && !state.committed) {
    effects.push({type: 'restore_draft', text: state.pendingText});
  }
  effects.push({type: 'halt'});
  const next = idle(state, time);
  next.turn += 1;
  return {state: next, effects};
}

export function step(state, event, time) {
  if (!event || typeof event.type !== 'string') return {state: copy(state), effects: [{type: 'ignore', reason: 'bad_event'}]};
  const current = copy(state);
  time = Math.trunc(Number(time) || 0);
  const kind = event.type;
  if (kind === 'clear') return onClear(current, time);
  if (kind === 'stop') return onStop(current, time, event.keepDraft !== false);
  if (echoRejected(current, event, time)) return {state: current, effects: [{type: 'ignore', reason: 'echo'}]};
  if (kind === 'barge' || isBarge(current, event)) {
    if (current.phase === 'speaking' || current.phase === 'thinking') return barge(current, event, time, true);
    return {state: current, effects: [{type: 'ignore', reason: 'barge'}]};
  }
  if (deadlineHit(current, time) && !DEADLINE_FIRST.has(kind)) return timeout(current, time);
  if (kind === 'silence') {
    if (current.phase === 'listening' || current.phase === 'interrupted') {
      return fail(current, time, MESSAGES['no-speech'], 'no-speech');
    }
    return {state: current, effects: [{type: 'ignore', reason: 'silence'}]};
  }
  const handlers = {
    listen: () => onListen(current, event, time),
    partial: () => onPartial(current, event),
    speech_end: () => onSpeechEnd(current, time),
    release: () => onRelease(current, time),
    final: () => onFinal(current, event, time),
    recognition_error: () => onRecognitionError(current, event, time),
    submit: () => onSubmit(current, event, time),
    reply: () => onReply(current, event, time),
    reply_error: () => onReplyError(current, event, time),
    tts_start: () => onTtsStart(current, event, time),
    tts_boundary: () => onBoundary(current, event),
    tts_end: () => onTtsEnd(current, event, time),
    tts_error: () => onTtsError(current, event, time),
    voice: () => ({state: current, effects: [{type: 'ignore', reason: 'voice'}]}),
    tick: () => (deadlineHit(current, time) ? timeout(current, time) : {state: current, effects: [{type: 'ignore', reason: 'tick'}]}),
  };
  const handler = handlers[kind];
  if (!handler) return {state: current, effects: [{type: 'ignore', reason: 'unknown'}]};
  return handler();
}
