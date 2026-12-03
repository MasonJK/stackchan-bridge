// Scripted voice activity for STACKCHAN_MOCK. Events are text only: no microphone,
// no audio buffer, and nothing is written to storage.

const LABELS = {
  idle: '대기',
  listening: '듣기',
  thinking: '생각',
  speaking: '말하기',
  interrupted: '끼어들기',
  error: '오류',
};

function wait(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

export async function playInterruption(session, text) {
  session.simulate = true;
  const say = event => session.dispatch({voice: true, ...event, mock: true});
  say({type: 'clear'});
  say({
    type: 'listen', userTurn: true, level: 0.9, baseDraft: '', autoSend: true, voice: true,
  });
  await wait(450);
  say({type: 'partial', text: text.slice(0, Math.min(4, text.length)), userTurn: true, level: 0.9});
  await wait(450);
  say({type: 'final', text, userTurn: true, level: 0.9, autoSend: true, voice: true});
  const deadline = performance.now() + 8000;
  while (performance.now() < deadline) {
    const now = session.state;
    if (now.phase === 'speaking' && now.spokenChars > 0) break;
    if (now.phase === 'error') throw new Error(now.error || 'mock reply failed');
    await wait(30);
  }
  if (session.state.phase !== 'speaking') throw new Error('mock speech did not start');
  await wait(800);
  say({type: 'barge', userTurn: true, level: 0.95, text: '잠깐만'});
  await wait(700);
  say({type: 'silence'});
  await wait(450);
  say({type: 'listen', userTurn: true, level: 0.84, baseDraft: '', autoSend: false, voice: true});
  await wait(350);
  say({type: 'recognition_error', code: 'network'});
  await wait(350);
  say({type: 'recognition_error', code: 'network'});
  session.simulate = false;
}

export function attachVoiceMock(root, session, enabled) {
  root.hidden = !enabled;
  if (!enabled) return;
  const text = root.querySelector('#voice-mock-text');
  const phase = root.querySelector('#voice-mock-phase');
  const log = root.querySelector('#voice-mock-log');
  const lines = [];

  function paint(label) {
    const current = session.state;
    phase.textContent = `${LABELS[current.phase] || current.phase} · ${current.ui}`;
    if (label) {
      lines.push(label);
      log.textContent = lines.slice(-8).join(' · ');
    }
  }

  function send(event, label) {
    session.dispatch({voice: true, ...event, mock: true});
    paint(label);
  }

  root.querySelector('#voice-mock-start').addEventListener('click', () => {
    send({
      type: 'listen', userTurn: true, level: 0.86, baseDraft: '', autoSend: true, voice: true,
    }, '사용자 말 시작');
  });
  root.querySelector('#voice-mock-partial').addEventListener('click', () => {
    send({type: 'partial', text: text.value, userTurn: true, level: 0.84}, '부분 인식');
  });
  root.querySelector('#voice-mock-final').addEventListener('click', () => {
    send({
      type: 'final', text: text.value, userTurn: true, level: 0.9, autoSend: true, voice: true,
    }, '말이 끝남');
  });
  root.querySelector('#voice-mock-barge').addEventListener('click', () => {
    send({type: 'barge', userTurn: true, level: 0.95, text: '잠깐만'}, '끼어들기');
  });
  root.querySelector('#voice-mock-echo').addEventListener('click', () => {
    send({type: 'partial', text: text.value, userTurn: false, level: 0.2}, '에코 무시');
  });
  root.querySelector('#voice-mock-silence').addEventListener('click', () => {
    send({type: 'silence'}, '침묵');
  });
  root.querySelector('#voice-mock-error').addEventListener('click', () => {
    send({type: 'recognition_error', code: 'network'}, '인식 오류');
  });
  root.querySelector('#voice-mock-scenario').addEventListener('click', async event => {
    const button = event.currentTarget;
    button.disabled = true;
    const timer = setInterval(() => paint('시나리오'), 120);
    try {
      await playInterruption(session, text.value.trim() || '스택찬, 오늘 날씨 어때?');
      paint('시나리오 끝');
    } catch (error) {
      paint(error.message || '시나리오를 끝내지 못했어요');
    } finally {
      clearInterval(timer);
      button.disabled = false;
    }
  });
  paint('');
}
