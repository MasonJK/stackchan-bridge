// Shows the server's speech settings. The form does not store audio or the token.

function option(select, value) {
  const item = document.createElement('option');
  item.value = value;
  item.textContent = value;
  select.append(item);
}

function fillSelect(select, values, current) {
  select.replaceChildren();
  for (const value of values) option(select, value);
  select.value = current;
}

export function attachSttSettings(root, onConfig) {
  const status = root.querySelector('#stt-settings-status');
  const model = root.querySelector('#stt-model');
  const device = root.querySelector('#stt-device');
  const compute = root.querySelector('#stt-compute');
  const languageFixed = root.querySelector('#stt-language-fixed');
  const prompt = root.querySelector('#stt-prompt');
  const beam = root.querySelector('#stt-beam');
  const vad = root.querySelector('#stt-vad');
  const backend = root.querySelector('#stt-backend');
  const host = root.querySelector('#stt-host');
  const port = root.querySelector('#stt-port');
  const allowRemote = root.querySelector('#stt-allow-remote');
  const token = root.querySelector('#stt-token');
  const clearToken = root.querySelector('#stt-clear-token');

  function show(config, extra) {
    fillSelect(model, config.models, config.model);
    fillSelect(device, config.devices, config.device);
    fillSelect(compute, config.computeTypes, config.computeType);
    languageFixed.checked = config.languageFixed === true;
    prompt.value = config.initialPrompt || '';
    beam.value = String(config.beamSize);
    vad.checked = config.vad === true;
    backend.value = config.backend;
    host.value = config.host;
    port.value = String(config.port);
    allowRemote.checked = config.allowRemote === true;
    token.value = '';
    clearToken.checked = false;
    const parts = [
      extra || '',
      config.deviceError || '',
      config.configError || '',
      config.tokenConfigured ? '토큰이 서버 메모리에 있어요.' : '',
      config.backend === 'remote' ? '모델과 장치는 다른 PC의 서버 설정을 따라요.' : '',
      config.scope === 'public' ? '이 주소는 공개 주소예요. 음성은 보내지 않아요.' : '',
      config.scope === 'name' ? '이름 주소는 사설망인지 여기서 확인하지 않아요.' : '',
    ].filter(Boolean);
    status.textContent = parts.join(' ');
    onConfig(config);
  }

  async function load() {
    try {
      const response = await fetch('/api/speech/settings');
      if (!response.ok) throw new Error('설정을 불러오지 못했어요.');
      show(await response.json(), '');
    } catch (error) {
      status.textContent = error.message || '설정을 불러오지 못했어요.';
    }
  }

  root.querySelector('#stt-settings-form').addEventListener('submit', async event => {
    event.preventDefault();
    status.textContent = '설정을 적용하는 중';
    try {
      const response = await fetch('/api/speech/settings', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          model: model.value,
          device: device.value,
          computeType: compute.value,
          languageFixed: languageFixed.checked,
          initialPrompt: prompt.value,
          beamSize: Number(beam.value),
          vad: vad.checked,
          backend: backend.value,
          host: host.value,
          port: Number(port.value),
          allowRemote: allowRemote.checked,
          token: token.value,
          clearToken: clearToken.checked,
        }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || '설정을 적용하지 못했어요.');
      show(data, '이 서버를 끄는 순간까지 적용돼요. 다음 시작은 환경 변수를 따라요.');
    } catch (error) {
      status.textContent = error.message || '설정을 적용하지 못했어요.';
    }
  });

  void load();
}
