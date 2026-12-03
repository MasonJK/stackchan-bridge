import {EMOTIONS} from './emotion.js';

function replyCue({emotion, intensity, durationMs}) {
  if (!EMOTIONS.includes(emotion) || !Number.isFinite(intensity) || intensity < 0 || intensity > 1
      || !Number.isInteger(durationMs) || durationMs < 0 || durationMs > 6500) {
    return {emotion: 'neutral'};
  }
  return {emotion, intensity, durationMs: emotion === 'surprise' ? Math.min(durationMs, 1400) : durationMs};
}

export function attachEmotionControls(panel, renderer, onManual = () => {}) {
  const automatic = panel.querySelector('#emotion-auto');
  const mode = panel.querySelector('#emotion-mode');
  const choice = panel.querySelector('#emotion-choice');
  const duration = panel.querySelector('#emotion-duration');
  const intensity = panel.querySelector('#emotion-intensity');
  const value = panel.querySelector('#emotion-intensity-value');
  const active = panel.querySelector('#emotion-now');
  const activeIntensity = panel.querySelector('#emotion-current-intensity');
  const labels = new Map(Array.from(choice.options, option => [option.value, option.textContent]));

  const showMode = () => { mode.textContent = automatic.checked ? '자동 켜짐' : '수동 모드'; };
  automatic.addEventListener('change', showMode);
  showMode();
  intensity.addEventListener('input', () => { value.value = Number(intensity.value).toFixed(2); });
  panel.querySelector('#emotion-trigger').addEventListener('click', () => {
    onManual();
    const durationMs = duration.value === 'hold' ? null : Number(duration.value || NaN);
    renderer.setEmotion({emotion: choice.value, intensity: Number(intensity.value), durationMs});
  });
  panel.querySelector('#emotion-neutral').addEventListener('click', () => {
    onManual();
    renderer.setEmotion({emotion: 'neutral'});
  });
  renderer.robot.addEventListener('emotionchange', ({detail}) => {
    const label = labels.get(detail.emotion);
    if (active.textContent !== label) active.textContent = label;
    activeIntensity.value = detail.intensity.toFixed(2);
  });

  return {
    get automatic() { return automatic.checked; },
    applyReply(reply) {
      if (automatic.checked) renderer.setEmotion(replyCue(reply));
    },
  };
}
