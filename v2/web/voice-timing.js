// In-memory timings for one spoken turn. No audio, and nothing is written to storage.

export const TIMING_KEEP = 5;

export function emptyTiming() {
  return {open: null, done: []};
}

function clip(text) {
  return String(text || '').replace(/\s+/g, ' ').trim().slice(0, 32);
}

function push(next) {
  next.done.unshift(next.open);
  next.open = null;
  if (next.done.length > TIMING_KEEP) next.done.length = TIMING_KEEP;
}

export function reduceTiming(state, event) {
  const next = {
    open: state.open ? {...state.open} : null,
    done: state.done.map(item => ({...item})),
  };
  const at = Number(event.at);
  switch (event.type) {
    case 'listen':
      next.open = {speechEndAt: null, transcriptAt: null, preview: ''};
      break;
    case 'speech_end':
      if (!next.open) next.open = {speechEndAt: at, transcriptAt: null, preview: ''};
      else if (next.open.speechEndAt == null) next.open.speechEndAt = at;
      break;
    case 'transcript': {
      if (!next.open) next.open = {speechEndAt: null, transcriptAt: null, preview: ''};
      if (next.open.speechEndAt == null) {
        next.open.speechEndAt = at;
        next.open.simultaneous = true;
      }
      next.open.transcriptAt = at;
      next.open.sttMs = Math.max(0, Math.round(at - next.open.speechEndAt));
      next.open.preview = clip(event.text);
      if (Number.isFinite(Number(event.inferenceMs))) next.open.inferenceMs = Math.round(Number(event.inferenceMs));
      break;
    }
    case 'reply_start':
      if (next.open && next.open.transcriptAt != null && next.open.replyStartAt == null) {
        next.open.replyStartAt = at;
        next.open.waitMs = Math.max(0, Math.round(at - next.open.transcriptAt));
      }
      break;
    case 'reply_end':
      if (next.open && next.open.replyStartAt != null && next.open.replyEndAt == null) {
        next.open.replyEndAt = at;
        next.open.replyMs = Math.max(0, Math.round(at - next.open.replyStartAt));
      }
      break;
    case 'speech_start': {
      const open = next.open;
      if (!open || open.transcriptAt == null || open.speechEndAt == null) break;
      open.speechStartAt = at;
      open.outputMs = open.replyEndAt == null ? null : Math.max(0, Math.round(at - open.replyEndAt));
      open.totalMs = Math.max(0, Math.round(at - open.speechEndAt));
      push(next);
      break;
    }
    case 'speech_skipped':
      if (!next.open || next.open.transcriptAt == null) break;
      next.open.outputNote = '음성 재생이 꺼져 있어요';
      push(next);
      break;
    case 'fail':
      if (!next.open || next.open.transcriptAt == null) {
        next.open = null;
        break;
      }
      if (!next.open.outputNote && next.open.speechStartAt == null) {
        next.open.outputNote = '음성 재생이 시작되지 않았어요';
      }
      push(next);
      break;
    case 'drop':
      next.open = null;
      break;
    default:
      break;
  }
  return next;
}

function formatMs(value) {
  return Number.isFinite(value) ? `${value}ms` : '—';
}

function rowLines(sample) {
  const lines = [
    ['말 끝 → 받아쓰기', formatMs(sample.sttMs)],
    ['/api/reply', formatMs(sample.replyMs)],
    ['답 수신 → 음성 시작', sample.outputNote || formatMs(sample.outputMs)],
    ['합계 · 말 끝 → 음성 시작', formatMs(sample.totalMs)],
  ];
  if (Number.isFinite(sample.waitMs) && sample.waitMs >= 50) {
    lines.splice(1, 0, ['입력 대기', `${sample.waitMs}ms · 합계에 포함`]);
  }
  if (Number.isFinite(sample.inferenceMs)) {
    lines.splice(1, 0, ['서버 처리', `${sample.inferenceMs}ms · 받아쓰기에 포함`]);
  }
  return lines;
}

function renderSample(sample, live) {
  const item = document.createElement('li');
  item.className = live ? 'timing-row timing-live' : 'timing-row';
  if (!live) {
    item.dataset.stt = String(sample.sttMs ?? '');
    item.dataset.reply = String(sample.replyMs ?? '');
    item.dataset.output = String(sample.outputMs ?? '');
    item.dataset.total = String(sample.totalMs ?? '');
  }
  const title = document.createElement('strong');
  title.textContent = sample.preview || (live ? '이번 말' : '말');
  item.append(title);
  if (sample.simultaneous) {
    const note = document.createElement('span');
    note.className = 'timing-note';
    note.textContent = '모의 입력은 말 끝과 문장이 같은 시각이라 받아쓰기가 0ms예요.';
    item.append(note);
  }
  for (const [label, value] of rowLines(sample)) {
    const name = document.createElement('span');
    name.textContent = label;
    const number = document.createElement('span');
    number.textContent = value;
    item.append(name, number);
  }
  return item;
}

export function attachVoiceTiming(root) {
  let state = emptyTiming();
  const list = root.querySelector('#voice-timing-list');

  function paint() {
    list.replaceChildren();
    if (state.open && state.open.transcriptAt != null) list.append(renderSample(state.open, true));
    else if (!state.done.length) {
      const empty = document.createElement('li');
      empty.className = 'timing-empty';
      empty.textContent = '아직 말한 차례가 없어요.';
      list.append(empty);
    }
    for (const sample of state.done) list.append(renderSample(sample, false));
  }

  paint();
  return {
    apply(event) {
      state = reduceTiming(state, event);
      paint();
    },
    get state() {
      return state;
    },
  };
}
