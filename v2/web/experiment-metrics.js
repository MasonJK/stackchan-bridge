import {motionMetrics} from './experiment-replay.js';

export const POLICIES = ['strict', 'soft', 'raw'];
export const SCOPES = ['gesture', 'emotion', 'joint'];
export const RATINGS = ['naturalness', 'liveliness', 'appropriateness', 'distraction'];
const permutations = [
  ['strict', 'soft', 'raw'], ['strict', 'raw', 'soft'], ['soft', 'strict', 'raw'],
  ['soft', 'raw', 'strict'], ['raw', 'strict', 'soft'], ['raw', 'soft', 'strict'],
];
const labels = ['A', 'B', 'C'];
const mean = values => values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : null;

function shuffled(values, random) {
  const copy = [...values];
  for (let end = copy.length - 1; end > 0; end--) {
    const swap = Math.floor(random() * (end + 1));
    [copy[swap], copy[end]] = [copy[end], copy[swap]];
  }
  return copy;
}

export function blindTrials(ids, random = Math.random) {
  let orders = [];
  return ids.map(scenarioId => {
    if (!orders.length) orders = shuffled(permutations, random);
    const presentation = orders.pop();
    const shuffledLabels = shuffled(POLICIES, random);
    const mapping = Object.fromEntries(labels.map((label, index) => [label, shuffledLabels[index]]));
    return {
      scenarioId, mapping, order: presentation.map(policy => labels.find(label => mapping[label] === policy)),
      playbackOrder: [], ratings: {}, preference: null,
    };
  });
}

export function prepareMetrics(study) {
  for (const row of study.rows) {
    if (!row.conditions) continue;
    const evaluated = new Map();
    for (const policies of Object.values(row.conditions)) {
      for (const condition of Object.values(policies)) {
        const key = JSON.stringify(condition.decision);
        if (!evaluated.has(key)) evaluated.set(key, motionMetrics(condition.decision));
        condition.motion = evaluated.get(key);
      }
    }
  }
  return study;
}

function lowConfidence(row) {
  const {confidence, probabilities, prediction, scoreConfidence} = row.evidence;
  return [confidence.emotion, confidence.behavior, probabilities.emotion[prediction.emotion],
    probabilities.behavior[prediction.behavior], scoreConfidence.emotion, scoreConfidence.behavior]
    .some(value => Number.isFinite(value) && value < .55);
}

function summarizeRows(rows, scope) {
  const valid = rows.filter(row => row.conditions);
  const policies = {};
  for (const policy of POLICIES) {
    const conditions = valid.map(row => row.conditions[scope][policy]);
    const predictedEmotion = valid.filter(({evidence: {prediction}}) => prediction.emotion !== 'neutral' && prediction.emotionIntensity > 0);
    const predictedGesture = valid.filter(({evidence: {prediction}}) => prediction.behavior !== 'none' && prediction.behaviorIntensity > 0);
    const distribution = {};
    for (const {decision} of conditions) {
      const behavior = decision.behaviorIntensity > 0 ? decision.behavior : 'none';
      distribution[behavior] = (distribution[behavior] ?? 0) + 1;
    }
    policies[policy] = {
      emotionSuppression: mean(predictedEmotion.map(row => {
        const {emotion, emotionIntensity} = row.conditions[scope][policy].decision;
        return Number(emotion === 'neutral' || emotionIntensity === 0);
      })),
      gestureSuppression: mean(predictedGesture.map(row => {
        const {behavior, behaviorIntensity} = row.conditions[scope][policy].decision;
        return Number(behavior === 'none' || behaviorIntensity === 0);
      })),
      meanEmotionIntensity: mean(conditions.map(({decision}) => decision.emotionIntensity)),
      meanGestureIntensity: mean(conditions.map(({decision}) => decision.behaviorIntensity)),
      visibleGestures: mean(conditions.map(({motion}) => Number(motion.gesturePeakDegrees >= 1))),
      gestureDistribution: distribution,
      expressionChanges: mean(conditions.map(({motion}) => motion.expressionChanges)),
      meanPeakDegrees: mean(conditions.map(({motion}) => motion.peakDegrees)),
    };
  }
  return {samples: valid.length, unavailable: rows.length - valid.length, policies};
}

export function quantitative(study, scope) {
  const rows = study.rows;
  const categories = Object.fromEntries([...new Set(rows.map(row => row.category))]
    .map(category => [category, summarizeRows(rows.filter(row => row.category === category), scope)]));
  return {
    overall: summarizeRows(rows, scope), categories,
    lowConfidence: summarizeRows(rows.filter(row => row.conditions && lowConfidence(row)), scope),
    failures: rows.filter(row => row.error).map(({scenarioId, error}) => ({scenarioId, error})),
  };
}

export function humanSummary(sessions, scope) {
  const sessionsInScope = sessions.filter(session => session.scope === scope);
  const trials = sessionsInScope.flatMap(session => session.trials);
  const paired = trials.filter(trial => Object.keys(trial.ratings).length === 3);
  const preferences = {strict: 0, soft: 0, raw: 0, none: 0};
  for (const trial of paired) {
    if (trial.preference) preferences[trial.mapping[trial.preference] ?? 'none']++;
  }
  const scores = Object.fromEntries(POLICIES.map(policy => [policy, Object.fromEntries(RATINGS.map(item => [
    item, mean(paired.map(trial => trial.ratings[labels.find(label => trial.mapping[label] === policy)][item])),
  ]))]));
  const deltas = Object.fromEntries(['soft', 'raw'].map(policy => [policy, Object.fromEntries(RATINGS.map(item => {
    const differences = paired.map(trial => {
      const get = key => trial.ratings[labels.find(label => trial.mapping[label] === key)][item];
      return get(policy) - get('strict');
    });
    const average = mean(differences);
    const n = differences.length;
    const band = n >= 10 ? 1.96 * Math.sqrt(differences.reduce((sum, value) => sum + (value - average) ** 2, 0) / (n - 1) / n) : null;
    return [item, {mean: average, interval: band === null ? null : [average - band, average + band]}];
  }))]));
  return {sessions: sessionsInScope.length, paired: paired.length, incomplete: trials.length - paired.length, preferences, scores, deltas};
}

export function ratingsByCategory(study, sessions, scope) {
  return Object.fromEntries([...new Set(study.rows.map(row => row.category))].map(category => {
    const ids = new Set(study.rows.filter(row => row.category === category).map(row => row.scenarioId));
    const categorySessions = sessions.map(session => ({...session, trials: session.trials.filter(trial => ids.has(trial.scenarioId))}))
      .filter(session => session.trials.length);
    return [category, humanSummary(categorySessions, scope)];
  }));
}
