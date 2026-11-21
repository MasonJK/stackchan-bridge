export function attachOpenAIDiagnostics(panel) {
  const summary = panel.querySelector('#openai-diagnostic-status');
  const output = panel.querySelector('#openai-diagnostic-details');
  const probe = panel.querySelector('#openai-probe');
  let config;
  let latest;
  let operation;

  function render(message = '') {
    const key = config?.keyLoaded ? (config.keySource === '.env' ? 'v2/.env' : '환경 변수') : '키 없음';
    const mode = {openai: '실제 OpenAI', mock: '모의 모드', missing_key: '키 미설정'};
    const setup = config && [config.model ?? '모델 확인 필요', mode[config.mode], key].join(' · ');
    summary.textContent = [message, setup].filter(Boolean).join(' · ');
    output.hidden = !latest;
    output.textContent = latest ? JSON.stringify(latest, null, 2) : '';
    probe.disabled = !operation && config?.mode !== 'openai';
    probe.textContent = operation ? '진단 중지' : '텍스트 요청 1회';
  }

  async function loadConfig() {
    try {
      const response = await fetch('/api/openai/diagnose');
      if (!response.ok) throw new Error('Unavailable');
      config = await response.json();
      latest ??= config.lastResponse;
      render();
    } catch {
      render('OpenAI 설정을 읽지 못했어요.');
    }
  }

  async function runProbe() {
    if (operation) {
      operation.abort();
      return;
    }
    const current = new AbortController();
    operation = current;
    render('지금 설정으로 짧은 텍스트 요청을 확인 중이에요.');
    let message;
    try {
      const response = await fetch('/api/openai/diagnose', {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}', signal: current.signal,
      });
      const data = await response.json();
      if (data.config) config = data.config;
      if (data.diagnostic) latest = data.diagnostic;
      message = latest?.category === 'ok' && response.ok ? 'OpenAI가 텍스트 요청을 받았어요.'
        : data.diagnostic?.message || '진단 정보를 확인해 주세요.';
    } catch {
      message = current.signal.aborted ? '진단을 중지했어요.' : '진단 요청을 완료하지 못했어요.';
    } finally {
      operation = null;
      render(message);
    }
  }

  panel.addEventListener('toggle', () => { if (panel.open) void loadConfig(); });
  probe.addEventListener('click', () => void runProbe());
  return {
    show(diagnostic) {
      if (diagnostic?.source !== 'openai') return;
      latest = diagnostic;
      panel.open = true;
      render();
    },
    close() { operation?.abort(); },
  };
}
