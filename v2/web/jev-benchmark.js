import {applyDecision, canReplay, decisionRequest, problem} from './jev-view.js';
import {attachExperiment} from './experiment-view.js';

const PAUSE_ERRORS = new Set(['quota', 'rate_limit', 'unknown_429']);

function safeUsage(usage) {
  return Object.fromEntries(['input_tokens', 'output_tokens', 'cost']
    .filter(key => Number.isFinite(usage?.[key])).map(key => [key, usage[key]]));
}

function cue(value) {
  if (!value) return undefined;
  const {emotion, intensity, emotionIntensity, behavior, behaviorIntensity, durationMs} = value;
  return {emotion, intensity, emotionIntensity, behavior, behaviorIntensity, durationMs};
}

function baselineFailure(value) {
  if (value?.error !== 'baseline_error') return undefined;
  const categories = ['missing_key', 'authentication', 'rate_limit', 'timeout', 'network', 'unavailable',
    'unsupported', 'parsing', 'provider_error', 'quota', 'unknown_429', 'project_access'];
  return {
    error: 'baseline_error',
    category: categories.includes(value.category) ? value.category : undefined,
    upstreamStatus: Number.isInteger(value.upstreamStatus) && value.upstreamStatus >= 100 && value.upstreamStatus <= 599
      ? value.upstreamStatus : undefined,
    attempts: Number.isInteger(value.attempts) && value.attempts >= 0 && value.attempts <= 3 ? value.attempts : undefined,
  };
}

function savedJev(value) {
  if (!value) return undefined;
  const evidence = {
    prediction: canReplay(value.prediction, true) ? cue(value.prediction) : undefined,
    decision: canReplay(value.decision, true) ? cue(value.decision) : undefined,
    confidence: value.confidence, probabilities: value.probabilities, scoreConfidence: value.scoreConfidence,
    faceDetected: value.faceDetected, adjustments: value.adjustments, error: value.error,
  };
  if (!evidence.prediction && !evidence.decision && !evidence.error) return undefined;
  return evidence;
}

export function attachBenchmark(panel, renderer, isBusy, replayed, showComparison, beforeExperimentReplay) {
  const enable = document.getElementById('jev-enable');
  const open = panel.querySelector('#jev-benchmark');
  const recording = panel.querySelector('#jev-record');
  const download = panel.querySelector('#jev-export');
  const choice = panel.querySelector('#jev-scenario');
  const upload = panel.querySelector('#jev-import');
  const single = panel.querySelector('#jev-bench-one');
  const all = panel.querySelector('#jev-bench-all');
  const capture = panel.querySelector('#exp-capture');
  const stop = panel.querySelector('#jev-bench-stop');
  const replayLlm = panel.querySelector('#jev-replay-llm');
  const replayJev = panel.querySelector('#jev-replay-jev');
  const preview = panel.querySelector('#jev-scenario-preview');
  const status = panel.querySelector('#jev-benchmark-status');
  const logStatus = panel.querySelector('#jev-log-status');
  const lastResults = new Map();
  const records = [];
  let scenarios = [];
  let batch = null;
  const experiment = attachExperiment(panel.querySelector('#jev-experiment'), renderer, {
    scenarioId: () => choice.value, scenarios: () => scenarios,
    samples: () => [...lastResults.values()], isBusy: () => Boolean(batch) || isBusy(), beforeExperimentReplay,
  });

  const hasJev = result => canReplay(result?.jev?.decision ?? result?.jev?.prediction, true);
  const hasGpt = result => canReplay(result?.llm);
  const unfinished = () => scenarios.filter(({id}) => {
    const entry = lastResults.get(id);
    return !hasGpt(entry) || !hasJev(entry);
  }).map(({id}) => id);

  function update() {
    const selected = lastResults.get(choice.value);
    const enabled = enable.checked && !enable.disabled && scenarios.length > 0 && !batch;
    single.disabled = capture.disabled = !enabled;
    const remaining = unfinished().length;
    all.disabled = !enabled || !remaining;
    all.textContent = remaining === scenarios.length ? '56건 비교' : `미완료 ${remaining}건 이어서`;
    stop.disabled = !batch;
    choice.disabled = Boolean(batch);
    replayLlm.disabled = !canReplay(selected?.llm) || Boolean(batch);
    replayJev.disabled = !canReplay(selected?.jev?.decision, true) || Boolean(batch);
    download.disabled = records.length === 0;
    experiment.update();
  }

  function record({scenarioId, event, mode, source, llm, jev, endToEndMs}) {
    if (!recording.checked) return;
    const eventRecord = {
      at: new Date().toISOString(), scenarioId, event, mode, source, endToEndMs,
      llm: llm && {...cue(llm), ...baselineFailure(llm), latencyMs: llm.latencyMs, usage: safeUsage(llm.usage),
        attempts: llm.attempts, diagnostic: llm.diagnostic},
      jev: jev && {prediction: cue(jev.prediction), decision: cue(jev.decision), error: jev.error,
        latencyMs: jev.latencyMs, usage: safeUsage(jev.usage), confidence: jev.confidence,
        probabilities: jev.probabilities, scoreConfidence: jev.scoreConfidence, faceDetected: jev.faceDetected,
        adjustments: jev.adjustments, reactionProbability: jev.reactionProbability},
    };
    if (records.length >= 500) records.shift();
    records.push(eventRecord);
    logStatus.textContent = `${records.length}건`;
    update();
  }

  function showScenario() {
    const scenario = scenarios.find(candidate => candidate.id === choice.value);
    const history = (scenario?.history ?? []).map(message => `${message.role === 'user' ? '사용자' : '스택찬'} · ${message.content}`);
    preview.textContent = scenario ? [...history, `사용자 · ${scenario.user}`, `스택찬 · ${scenario.reply}`].join('\n') : '';
    const selected = lastResults.get(choice.value);
    if (selected) showComparison(selected);
    update();
  }

  async function loadScenarios() {
    if (!open.open || scenarios.length) return;
    try {
      const response = await fetch('/api/jev/scenarios');
      if (!response.ok) throw new Error('Scenarios unavailable');
      scenarios = await response.json();
      choice.replaceChildren(...scenarios.map(item => new Option(`${item.id} · ${item.user}`, item.id)));
      showScenario();
    } catch {
      status.textContent = '비교 예시를 불러올 수 없어요.';
    }
  }

  async function run(ids, jevOnly = false, resume = false) {
    if (batch || !enable.checked || enable.disabled || isBusy()) return;
    const current = new AbortController();
    batch = current;
    update();
    let completed = 0;
    let failed = 0;
    let paused;
    try {
      for (const id of ids) {
        current.signal.throwIfAborted();
        if (isBusy()) break;
        status.textContent = `비교 중 ${completed + 1} / ${ids.length}`;
        const previous = lastResults.get(id);
        const payload = {scenarioId: id};
        if (jevOnly || (resume && hasGpt(previous))) payload.jevOnly = true;
        else if (resume && hasJev(previous)) payload.gptOnly = true;
        const result = await decisionRequest('/api/jev/benchmark', payload, current.signal);
        current.signal.throwIfAborted();
        choice.value = id;
        if (result.error) {
          failed++;
          const comparison = {scenarioId: id, source: 'benchmark', jev: {error: result.error}};
          if (!previous) lastResults.set(id, comparison);
          record(comparison);
          showComparison(comparison);
          break;
        }
        const comparison = {
          ...result, source: 'benchmark',
          llm: payload.jevOnly ? previous?.llm : result.llm,
          jev: payload.gptOnly ? previous?.jev : result.jev,
        };
        lastResults.set(id, comparison);
        record(comparison);
        showScenario();
        failed += Number(Boolean(result.jev?.error || result.llm?.error));
        completed++;
        if (PAUSE_ERRORS.has(result.llm?.category)) {
          paused = result.llm.diagnostic?.message ?? problem(result.llm.category);
          break;
        }
      }
      status.textContent = paused
        ? `GPT 비교 중지 · ${paused} · 미완료 ${unfinished().length}건`
        : `${completed}건 비교 완료 · 실패 ${failed}건`;
    } catch {
      status.textContent = current.signal.aborted ? `비교 중지 · ${completed}건 완료` : problem('network');
    } finally {
      if (batch === current) batch = null;
      update();
      if (jevOnly) await experiment.prepare();
    }
  }

  function replay(kind) {
    if (isBusy()) return;
    const comparison = lastResults.get(choice.value);
    if (!comparison) return;
    replayed(kind, comparison.jev?.decision?.behavior);
    if (kind === 'jev') applyDecision(renderer, comparison.jev?.decision);
    if (kind === 'llm' && canReplay(comparison.llm)) renderer.setEmotion(cue(comparison.llm));
    showComparison(comparison);
  }

  async function loadResults() {
    const file = upload.files?.[0];
    if (!file) return;
    upload.value = '';
    try {
      if (file.size > 1_000_000) throw new Error('File too large');
      const document = JSON.parse(await file.text());
      const results = Array.isArray(document) ? document : document?.study?.rows?.map(row => ({
        scenarioId: row.scenarioId, jev: row.evidence
          ? {...row.evidence, decision: row.conditions?.joint?.strict?.decision}
          : row.error !== 'missing' ? {error: row.error} : undefined,
      }));
      if (!Array.isArray(results)) throw new Error('Expected exported comparisons');
      const known = new Set(scenarios.map(item => item.id));
      let loaded = 0;
      for (const item of results) {
        if (!known.has(item?.scenarioId)) continue;
        const llm = canReplay(item.llm) ? cue(item.llm) : baselineFailure(item.llm);
        const jev = savedJev(item.jev);
        if (!llm && !jev) continue;
        lastResults.set(item.scenarioId, {scenarioId: item.scenarioId, llm, jev});
        loaded++;
      }
      showScenario();
      status.textContent = `재생할 비교 결과 ${loaded}건을 불러왔어요.`;
    } catch {
      status.textContent = '비교 결과 JSON을 읽을 수 없어요.';
    }
  }

  enable.addEventListener('change', () => { if (!enable.checked) batch?.abort(); update(); });
  open.addEventListener('toggle', () => void loadScenarios());
  choice.addEventListener('change', () => { renderer.endReplay(); showScenario(); });
  upload.addEventListener('change', () => void loadResults());
  single.addEventListener('click', () => void run([choice.value]));
  all.addEventListener('click', () => void run(unfinished(), false, true));
  capture.addEventListener('click', () => void run(scenarios.map(scenario => scenario.id), true));
  stop.addEventListener('click', () => batch?.abort());
  replayLlm.addEventListener('click', () => replay('llm'));
  replayJev.addEventListener('click', () => replay('jev'));
  download.addEventListener('click', () => {
    const url = URL.createObjectURL(new Blob([JSON.stringify(records, null, 2)], {type: 'application/json'}));
    const link = Object.assign(document.createElement('a'), {href: url, download: 'stackchan-jev-comparisons.json'});
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  return {record, update, close() { batch?.abort(); }};
}
