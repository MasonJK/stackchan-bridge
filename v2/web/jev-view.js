import {EMOTIONS} from './emotion.js';

const EVENT_COOLDOWN = 15_000;
const EXTENDED_IDLE = 60_000;
const MAX_WAIT_MS = 4200;
const names = {
  neutral: '중립', joy: '기쁨', curiosity: '호기심', surprise: '놀람', concern: '걱정', calm: '차분함',
  none: '동작 없음', nod: '끄덕이기', head_tilt: '고개 기울이기', look_at_user: '시선 유지', small_reaction: '짧은 반응',
};
const errors = {
  quota: 'OpenAI API 크레딧과 사용 한도를 확인해 주세요.',
  rate_limit: '일시적 API 요청 제한에 걸렸어요. 잠시 후 이어서 실행해 주세요.',
  unknown_429: 'OpenAI가 요청을 제한했어요. 진단에서 응답을 확인해 주세요.',
  missing_key: 'OpenRouter API 키가 필요해요.', authentication: 'OpenRouter API 키를 확인해 주세요.',
  timeout: '응답 시간이 초과됐어요.', invalid_response: '결정 형식을 읽을 수 없어요.',
  credits: 'OpenRouter 잔액을 확인해 주세요.',
  network: '연결할 수 없어요.', provider_error: '결정 API에서 오류가 발생했어요.',
  baseline_error: 'GPT 비교 응답을 받지 못했어요.', busy: '다른 비교가 진행 중이에요.',
};
const label = key => names[key] ?? '—';
const strength = value => Number.isFinite(value) ? value.toFixed(2) : '—';
const pair = (first, second) => `${strength(first)} / ${strength(second)}`;

export async function decisionRequest(path, body, signal) {
  const response = await fetch(path, {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body), signal,
  });
  const result = await response.json();
  return response.ok || result.error ? result : {error: 'provider_error'};
}

export function problem(code) {
  return errors[code] ?? '결정을 완료하지 못했어요.';
}

export function canReplay(decision, jev = false) {
  const isUnit = value => Number.isFinite(value) && value >= 0 && value <= 1;
  if (!decision || !EMOTIONS.includes(decision.emotion) || !Number.isInteger(decision.durationMs)
      || decision.durationMs < 0 || decision.durationMs > 6500) return false;
  if (!jev) return isUnit(decision.intensity);
  return ['none', 'nod', 'head_tilt', 'look_at_user', 'small_reaction'].includes(decision.behavior)
    && isUnit(decision.emotionIntensity) && isUnit(decision.behaviorIntensity);
}

export function applyDecision(renderer, decision) {
  if (!canReplay(decision, true)) return false;
  renderer.setEmotion({
    emotion: decision.emotion, intensity: decision.emotionIntensity, durationMs: decision.durationMs,
  }, {behavior: decision.behavior, behaviorIntensity: decision.behaviorIntensity});
  return true;
}

function showComparison(panel, {llm, jev, endToEndMs, source}, prefix = '') {
  const cell = (field, value) => { panel.querySelector(`[data-jev-field="${field}"]`).textContent = value; };
  const prediction = jev?.prediction;
  cell('llm-emotion', label(llm?.emotion));
  cell('llm-intensity', strength(llm?.intensity));
  cell('llm-behavior', llm?.emotion ? '기본 동작' : '—');
  cell('jev-emotion', label(prediction?.emotion));
  cell('jev-intensity', pair(prediction?.emotionIntensity, prediction?.behaviorIntensity));
  cell('jev-behavior', label(prediction?.behavior));
  cell('jev-confidence', pair(jev?.confidence?.emotion, jev?.confidence?.behavior));
  cell('jev-probability', pair(
    jev?.probabilities?.emotion?.[prediction?.emotion], jev?.probabilities?.behavior?.[prediction?.behavior],
  ));
  const info = [];
  if (prefix) info.push(prefix);
  if (Number.isFinite(jev?.latencyMs)) info.push(`JEV ${jev.latencyMs}ms`);
  if (Number.isFinite(endToEndMs)) info.push(`전체 ${endToEndMs}ms`);
  if (Number.isFinite(jev?.reactionProbability)) info.push(`반응 확률 ${strength(jev.reactionProbability)}`);
  if (jev?.error) info.push(problem(jev.error));
  if (llm?.error) {
    info.push(llm.diagnostic?.message ?? problem(llm.error));
    if (llm.category) info.push(llm.category);
    if (llm.upstreamStatus) info.push(`HTTP ${llm.upstreamStatus}`);
  }
  if (source === 'llm_fallback') info.push('GPT로 대체');
  if (jev?.adjustments?.length) info.push('실행 제약 적용');
  panel.querySelector('#jev-result').textContent = info.join(' · ');
}

export function attachJevControls(panel, renderer, emotions, isBusy, record) {
  const enable = panel.querySelector('#jev-enable');
  const select = panel.querySelector('#jev-mode');
  const events = panel.querySelector('#jev-events');
  const controller = panel.querySelector('#jev-controller');
  let pending = null;
  let eventPending = false;
  let interactionState = 'IDLE';
  let idleTimer = null;
  let lastEvent = -Infinity;
  let faceDetected = false;
  let previousEmotion = 'neutral';
  let previousBehavior = 'none';
  let activeGesture = false;
  let finishedWhilePending = false;
  const mode = () => enable.checked && !enable.disabled ? select.value : 'llm';
  const auto = () => emotions?.automatic ?? false;
  const context = () => ({faceDetected, previousEmotion, previousBehavior});
  renderer.robot.addEventListener('emotionchange', ({detail}) => { previousEmotion = detail.emotion; });

  function cancel() {
    pending?.abort();
    pending = null;
    eventPending = false;
    finishedWhilePending = false;
  }

  function stopGesture() {
    if (activeGesture) renderer.stopGesture();
    activeGesture = false;
    previousBehavior = 'none';
  }

  function refreshIdle() {
    clearTimeout(idleTimer);
    if (mode() === 'shadow' && events.checked && interactionState === 'IDLE' && !isBusy()) {
      idleTimer = setTimeout(() => void trial('extended_idle'), EXTENDED_IDLE);
    }
  }

  function updateMode() {
    cancel();
    stopGesture();
    select.disabled = !enable.checked || enable.disabled;
    events.disabled = mode() !== 'shadow';
    controller.textContent = mode() === 'active' ? 'JEV Active 대기' : auto() ? 'GPT' : '수동';
    refreshIdle();
  }

  async function ask(payload, signal) {
    const operation = new AbortController();
    pending = operation;
    eventPending = Boolean(payload.event);
    const abort = () => operation.abort();
    signal?.addEventListener('abort', abort, {once: true});
    const timeout = setTimeout(() => operation.abort('timeout'), MAX_WAIT_MS);
    try {
      if (signal?.aborted) return null;
      const result = await decisionRequest('/api/jev/decision', payload, operation.signal);
      return pending === operation && !operation.signal.aborted ? result : null;
    } catch {
      if (pending !== operation || signal?.aborted) return null;
      return {error: operation.signal.reason === 'timeout' ? 'timeout' : 'network'};
    } finally {
      clearTimeout(timeout);
      signal?.removeEventListener('abort', abort);
      if (pending === operation) {
        pending = null;
        eventPending = false;
      }
    }
  }

  async function trial(event) {
    if (mode() !== 'shadow' || !events.checked || interactionState !== 'IDLE'
        || isBusy() || pending || performance.now() - lastEvent < EVENT_COOLDOWN) return;
    const started = lastEvent = performance.now();
    const result = await ask({...context(), mode: 'shadow', interaction: 'IDLE', event});
    if (!result) return;
    const comparison = {event, mode: 'shadow', source: 'no_execution', jev: result, endToEndMs: Math.round(performance.now() - started)};
    showComparison(panel, comparison, event);
    record(comparison);
  }

  function baseline(reply, fallback = false) {
    activeGesture = false;
    previousBehavior = 'none';
    emotions?.applyReply(reply);
    controller.textContent = auto() ? (fallback ? 'GPT 대체' : 'GPT') : '수동';
    return auto() ? (fallback ? 'llm_fallback' : 'llm') : 'manual';
  }

  async function handleReply(reply, turn, signal, started) {
    if (signal.aborted) return;
    const selectedMode = mode();
    const prior = context();
    const llm = {emotion: reply.emotion, intensity: reply.intensity, durationMs: reply.durationMs,
      usage: reply.usage, latencyMs: Math.round(performance.now() - started)};
    const comparison = {event: 'reply', mode: selectedMode, llm, endToEndMs: llm.latencyMs};
    if (selectedMode !== 'active') comparison.source = baseline(reply);
    if (selectedMode === 'llm') {
      showComparison(panel, comparison);
      record(comparison);
      return;
    }
    showComparison(panel, comparison, 'JEV 결정 중');
    const jev = await ask({...prior, ...turn, mode: selectedMode, interaction: 'GENERATING'}, signal);
    if (!jev || signal.aborted || mode() !== selectedMode) return;
    if (selectedMode === 'active') {
      if (auto() && applyDecision(renderer, jev.decision)) {
        previousBehavior = jev.decision.behavior;
        activeGesture = previousBehavior !== 'none';
        controller.textContent = `JEV Active · ${label(previousBehavior)}`;
        comparison.source = 'jev';
      } else {
        comparison.source = baseline(reply, Boolean(jev.error));
      }
    }
    Object.assign(comparison, {jev, endToEndMs: Math.round(performance.now() - started)});
    showComparison(panel, comparison);
    record(comparison);
    if (finishedWhilePending) {
      finishedWhilePending = false;
      void trial('conversation_finished');
    }
  }

  enable.addEventListener('change', updateMode);
  select.addEventListener('change', updateMode);
  events.addEventListener('change', () => {
    if (!events.checked && eventPending) cancel();
    refreshIdle();
  });
  document.getElementById('emotion-auto').addEventListener('change', () => {
    if (!auto()) { stopGesture(); controller.textContent = '수동'; }
    else controller.textContent = mode() === 'active' ? 'JEV Active 대기' : 'GPT';
  });

  return {
    setAvailability(availability) {
      enable.disabled = !['mock', 'available'].includes(availability);
      panel.querySelector('#jev-availability').textContent = availability === 'mock' ? '모의 JEV'
        : availability === 'available' ? 'JEV 사용 가능' : 'OpenRouter API 키 필요';
      updateMode();
    },
    reply(reply, turn, signal, started) {
      if (mode() === 'active') return handleReply(reply, turn, signal, started);
      void handleReply(reply, turn, signal, started);
    },
    showBenchmark(result) { showComparison(panel, result, result.scenarioId); },
    replayed(kind, behavior) {
      cancel();
      stopGesture();
      previousBehavior = kind === 'jev' ? (behavior ?? 'none') : 'none';
      activeGesture = previousBehavior !== 'none';
      controller.textContent = kind === 'jev' ? '평가 재생 · JEV' : '평가 재생 · GPT';
    },
    face(visible) {
      faceDetected = visible;
      void trial(visible ? 'person_detected' : 'person_left');
    },
    state(state) {
      interactionState = state;
      if (state === 'LISTENING' || state === 'GENERATING' || state === 'INTERRUPTED') cancel();
      refreshIdle();
    },
    finished() {
      if (pending) finishedWhilePending = true;
      else void trial('conversation_finished');
    },
    manual() { cancel(); stopGesture(); controller.textContent = '수동'; },
    stop() { cancel(); stopGesture(); },
    close() { cancel(); clearTimeout(idleTimer); },
  };
}
