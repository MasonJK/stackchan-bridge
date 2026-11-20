export function attachEmotionControls(panel, renderer) {
  const choice = panel.querySelector('#emotion-choice');
  const duration = panel.querySelector('#emotion-duration');
  const intensity = panel.querySelector('#emotion-intensity');
  const value = panel.querySelector('#emotion-intensity-value');
  const active = panel.querySelector('#emotion-now');
  const activeIntensity = panel.querySelector('#emotion-current-intensity');
  const labels = new Map(Array.from(choice.options, option => [option.value, option.textContent]));

  intensity.addEventListener('input', () => { value.value = Number(intensity.value).toFixed(2); });
  panel.querySelector('#emotion-trigger').addEventListener('click', () => {
    const durationMs = duration.value === 'hold' ? null : Number(duration.value || NaN);
    renderer.setEmotion({emotion: choice.value, intensity: Number(intensity.value), durationMs});
  });
  panel.querySelector('#emotion-neutral').addEventListener('click', () => {
    renderer.setEmotion({emotion: 'neutral'});
  });
  renderer.robot.addEventListener('emotionchange', ({detail}) => {
    const label = labels.get(detail.emotion);
    if (active.textContent !== label) active.textContent = label;
    activeIntensity.value = detail.intensity.toFixed(2);
  });
}
