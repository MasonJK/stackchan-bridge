import {decisionRequest} from './jev-view.js';
import {blindTrials, humanSummary, POLICIES, prepareMetrics, quantitative, RATINGS, ratingsByCategory, SCOPES} from './experiment-metrics.js';

const LABELS = {strict: 'Strict', soft: 'Soft', raw: 'Raw'};
const number = value => value == null ? '—' : value.toFixed(2);
const rate = value => value == null ? '—' : `${Math.round(value * 100)}%`;

function download(name, contents, type) {
  const url = URL.createObjectURL(new Blob([contents], {type}));
  Object.assign(document.createElement('a'), {href: url, download: name}).click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function csvReport(study, scope, sessions) {
  const columns = ['scenario_id', 'category', 'scope', 'policy', 'prediction', 'confidence', 'score_confidence',
    'probabilities', 'emotion', 'emotion_intensity', 'gesture', 'gesture_intensity', 'duration_ms', 'reasons',
    'peak_degrees', 'gesture_peak_degrees', 'error', 'session_id', 'label', 'planned_order', 'playback_order',
    ...RATINGS, 'preference'];
  const rows = [columns];
  for (const row of study.rows) {
    if (!row.conditions) {
      rows.push(columns.map(key => ({scenario_id: row.scenarioId, category: row.category, scope, error: row.error})[key]));
      continue;
    }
    for (const policy of POLICIES) {
      const {decision, adjustments, motion} = row.conditions[scope][policy];
      const {prediction, confidence, scoreConfidence, probabilities} = row.evidence;
      const base = [row.scenarioId, row.category, scope, policy, prediction, confidence, scoreConfidence, probabilities,
        decision.emotion, decision.emotionIntensity, decision.behavior, decision.behaviorIntensity, decision.durationMs,
        adjustments, motion.peakDegrees, motion.gesturePeakDegrees, ''];
      const trials = sessions.filter(session => session.scope === scope).flatMap(session =>
        session.trials.filter(trial => trial.scenarioId === row.scenarioId).map(trial => ({id: session.id, trial})));
      if (!trials.length) rows.push(base);
      for (const {id, trial} of trials) {
        const label = Object.keys(trial.mapping).find(key => trial.mapping[key] === policy);
        rows.push([...base, id, label, trial.order.join(' '), trial.playbackOrder.join(' '),
          ...RATINGS.map(item => trial.ratings[label]?.[item]), trial.mapping[trial.preference] ?? trial.preference]);
      }
    }
  }
  return rows.map(row => columns.map((_, index) => {
    const value = row[index];
    const text = value == null ? '' : typeof value === 'object' ? JSON.stringify(value) : String(value);
    return `"${text.replaceAll('"', '""')}"`;
  }).join(',')).join('\r\n');
}

export function attachExperiment(panel, renderer, {scenarioId, scenarios, samples, isBusy, beforeExperimentReplay}) {
  const get = id => panel.querySelector(`#exp-${id}`);
  const playground = panel.closest('#emotion-playground');
  const scope = get('scope');
  const status = get('status');
  const blind = get('blind');
  const trialChoice = get('trial');
  const form = get('rating-form');
  const preference = get('preference');
  const ratingInputs = [...form.querySelectorAll('[data-rating]')];
  for (const input of ratingInputs) input.append(new Option('선택', ''),
    ...[1, 2, 3, 4, 5].map(value => new Option(value, value)));
  const policyButtons = [...panel.querySelectorAll('[data-policy]')];
  const blindButtons = [...panel.querySelectorAll('[data-condition]')];
  let capture = null;
  let studying = false;
  let playing = false;
  let session = null;
  let activeLabel = null;

  const pickedRow = () => capture?.study.rows.find(row => row.scenarioId === (session ? trialChoice.value : scenarioId()));
  const trial = () => session?.trials.find(item => item.scenarioId === trialChoice.value);
  const scopeValue = () => session?.scope ?? scope.value;

  function updateSummary() {
    if (!capture || session) return;
    const selected = capture.metrics[scopeValue()];
    const row = group => POLICIES.map(policy => {
      const values = group.policies[policy];
      return `${LABELS[policy]} · 감정 억제 ${rate(values.emotionSuppression)}, 동작 억제 ${rate(values.gestureSuppression)}, `
        + `평균 강도 ${number(values.meanEmotionIntensity)} / ${number(values.meanGestureIntensity)}, `
        + `가시 동작 ${rate(values.visibleGestures)}, 표정 전환 ${number(values.expressionChanges)}, 최대 이동 평균 ${number(values.meanPeakDegrees)}°`;
    }).join('\n');
    const {overall, categories, lowConfidence, failures} = selected;
    const human = humanSummary(capture.sessions, scopeValue());
    const humanCategories = ratingsByCategory(capture.study, capture.sessions, scopeValue());
    const gpt = capture.gpt;
    get('summary').textContent = [
      `유효 ${overall.samples} / ${capture.study.rows.length}건 · 미수집·실패 ${overall.unavailable}건`,
      row(overall),
      ...POLICIES.slice(1).map(policy => `${LABELS[policy]} − Strict 가시 동작 비율 차이 ${overall.samples
        ? number(100 * (overall.policies[policy].visibleGestures - overall.policies.strict.visibleGestures)) + '%p' : '—'}`),
      `동작 분포 ${POLICIES.map(policy => `${LABELS[policy]} ${JSON.stringify(overall.policies[policy].gestureDistribution)}`).join(' · ')}`,
      `낮은 신뢰도 표본 ${lowConfidence.samples}건\n${row(lowConfidence)}`,
      ...Object.entries(categories).map(([category, values]) => `${category} · ${values.samples}건\n${row(values)}`),
      `대표 동작 억제 예시 ${capture.study.rows.filter(item => item.conditions?.joint.strict.adjustments.includes('gesture_suppressed'))
        .map(item => item.scenarioId).slice(0, 4).join(', ') || '—'}`,
      `미수집·실패 ${failures.map(item => `${item.scenarioId} (${item.error})`).join(', ') || '0건'}`,
      `별도 GPT 비교 · 유효 쌍 ${gpt.pairs}건 · GPT 실패 ${gpt.failures.length}건\n${gpt.failures.join(', ')}`,
      `평가 세션 ${human.sessions}건 · 짝지은 비교 ${human.paired}건 · 미완료 ${human.incomplete}건`,
      `선호 ${JSON.stringify(human.preferences)}`,
      ...(human.paired ? [
        `평균 평가 ${JSON.stringify(human.scores)}`,
        `Strict 대비 짝지은 차이 ${JSON.stringify(human.deltas, (_, value) => typeof value === 'number' ? Number(value.toFixed(3)) : value)}`,
        ...Object.entries(humanCategories).filter(([, values]) => values.paired).map(([category, values]) =>
          `${category} · 짝지은 평가 ${values.paired}건 · 자연스러움 `
          + POLICIES.map(policy => `${LABELS[policy]} ${number(values.scores[policy].naturalness)}`).join(' / ')),
      ] : []),
      '이동량은 자연스러움과 별도로 해석해요. 구간은 기술적 비교용이며 소규모 평가로 우열을 판단할 수 없어요.',
    ].join('\n');
  }

  function update() {
    const row = pickedRow();
    const current = trial();
    const next = current?.order.find(label => !current.playbackOrder.includes(label));
    get('prepare').disabled = studying || Boolean(session) || !scenarios().length;
    get('start').disabled = !capture?.study.pilot.length || studying || playing;
    get('json').disabled = get('csv').disabled = !capture;
    scope.disabled = Boolean(session) || playing;
    get('developer').hidden = Boolean(session);
    blind.hidden = !session;
    policyButtons.forEach(button => { button.disabled = !row?.conditions || playing; });
    blindButtons.forEach(button => {
      const label = button.dataset.condition;
      button.disabled = playing || (label !== next && !current?.playbackOrder.includes(label));
    });
    trialChoice.disabled = playing;
    const evaluated = activeLabel && current?.playbackOrder.includes(activeLabel);
    form.hidden = !evaluated;
    preference.disabled = !current || Object.keys(current.ratings).length !== 3 || playing;
    if (session) {
      const scenario = scenarios().find(item => item.id === trialChoice.value);
      get('dialogue').textContent = scenario ? [...(scenario.history ?? []).map(item =>
        `${item.role === 'user' ? '사용자' : '스택찬'} · ${item.content}`),
        `사용자 · ${scenario.user}`, `스택찬 · ${scenario.reply}`].join('\n') : '';
      get('next').textContent = next ? `다음 재생 ${next}` : '세 조건 재생 완료';
      get('ratings').textContent = `${Object.keys(current?.ratings ?? {}).length} / 3건 평가 · 작성 중 ${activeLabel ?? '—'}`;
    } else {
      get('decisions').textContent = row?.conditions
        ? [`JEV 원본 ${JSON.stringify(row.evidence.prediction)}`,
            `신뢰도 ${JSON.stringify(row.evidence.confidence)} · 선택 확률 ${JSON.stringify(row.evidence.probabilities)}`,
            ...POLICIES.map(policy => {
              const {decision, adjustments} = row.conditions[scopeValue()][policy];
              return `${LABELS[policy]} · ${decision.emotion} ${number(decision.emotionIntensity)} · `
                + `${decision.behavior} ${number(decision.behaviorIntensity)} · ${adjustments.join(', ') || '조정 없음'}`;
            })].join('\n')
        : row?.error ? `예측을 사용할 수 없어요 (${row.error}).` : '예측을 수집하거나 불러온 뒤 조건을 준비하세요.';
      updateSummary();
    }
  }

  async function prepare() {
    if (studying || session) return;
    studying = true;
    update();
    status.textContent = '저장된 예측으로 조건을 계산 중';
    const source = samples();
    try {
      const response = await decisionRequest('/api/jev/experiment', {
        samples: source.map(({scenarioId, jev}) => ({scenarioId, jev})),
      });
      if (!response.rows) throw new Error(response.error);
      const study = prepareMetrics(response);
      const gpt = {
        pairs: source.filter(item => item.llm?.emotion && item.jev?.prediction).length,
        failures: source.filter(item => item.llm?.error).map(item => `${item.scenarioId} (${item.llm.category ?? '분류 정보 없음'}${item.llm.upstreamStatus ? ` HTTP ${item.llm.upstreamStatus}` : ''})`),
      };
      capture = {study, metrics: Object.fromEntries(SCOPES.map(key => [key, quantitative(study, key)])), sessions: [], gpt};
      status.textContent = `예측 준비 ${capture.metrics.joint.overall.samples}건 · 고정 평가 표본 ${study.pilot.length}건`;
    } catch {
      status.textContent = '실험 조건을 준비하지 못했어요. 불러온 데이터와 Soft 설정을 확인해 주세요.';
    } finally {
      studying = false;
      update();
    }
  }

  function startBlind() {
    if (!capture?.study.pilot.length || isBusy()) return;
    session = {id: crypto.randomUUID(), scope: scope.value, trials: blindTrials(capture.study.pilot)};
    capture.sessions.push(session);
    trialChoice.replaceChildren(...session.trials.map(item => new Option(item.scenarioId, item.scenarioId)));
    playground.classList.add('blind-experiment');
    changeTrial();
  }

  function changeTrial() {
    renderer.endReplay();
    activeLabel = null;
    preference.value = trial()?.preference ?? '';
    update();
  }

  function leaveBlind() {
    renderer.endReplay();
    session = null;
    activeLabel = null;
    playground.classList.remove('blind-experiment');
    update();
  }

  async function play(policy, label = null) {
    if (playing || isBusy()) return;
    const selected = pickedRow()?.conditions?.[scopeValue()]?.[policy];
    if (!selected) return;
    const current = trial();
    playing = true;
    activeLabel = label;
    update();
    beforeExperimentReplay();
    const completed = await renderer.replayDecision(selected.decision);
    playing = false;
    if (completed && current && current === trial() && label) {
      current.playbackOrder.push(label);
      for (const input of ratingInputs) input.value = current.ratings[label]?.[input.dataset.rating] ?? '';
    }
    update();
  }

  form.addEventListener('submit', event => {
    event.preventDefault();
    if (!activeLabel || !trial() || playing) return;
    trial().ratings[activeLabel] = Object.fromEntries(ratingInputs.map(input => [input.dataset.rating, Number(input.value)]));
    update();
  });
  preference.addEventListener('change', () => { if (trial()) trial().preference = preference.value || null; });
  trialChoice.addEventListener('change', changeTrial);
  get('prepare').addEventListener('click', () => void prepare());
  get('start').addEventListener('click', startBlind);
  get('exit').addEventListener('click', leaveBlind);
  scope.addEventListener('change', () => { renderer.endReplay(); update(); });
  policyButtons.forEach(button => button.addEventListener('click', () => void play(button.dataset.policy)));
  blindButtons.forEach(button => button.addEventListener('click', () => {
    const label = button.dataset.condition;
    void play(trial()?.mapping[label], label);
  }));
  get('json').addEventListener('click', () => {
    const ratings = Object.fromEntries(SCOPES.map(key => [key, humanSummary(capture.sessions, key)]));
    const byCategory = Object.fromEntries(SCOPES.map(key => [key, ratingsByCategory(capture.study, capture.sessions, key)]));
    download('stackchan-uncertainty.json', JSON.stringify({...capture, ratings, ratingsByCategory: byCategory}, null, 2), 'application/json');
  });
  get('csv').addEventListener('click', () => {
    const blocks = SCOPES.map(key => csvReport(capture.study, key, capture.sessions));
    const rows = blocks.map((block, index) => index ? block.slice(block.indexOf('\r\n') + 2) : block);
    download('stackchan-uncertainty.csv', '\ufeff' + rows.join('\r\n'), 'text/csv;charset=utf-8');
  });
  return {update, prepare};
}
