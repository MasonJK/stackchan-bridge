export function attachPersonaCheck(root) {
  const button = root.querySelector('#persona-run');
  const status = root.querySelector('#persona-status');
  const report = root.querySelector('#persona-report');
  let controller = null;

  function render(data) {
    status.textContent = `${data.modeLabel} · 통과 ${data.passed} / ${data.total}`;
    const note = document.createElement('p');
    note.className = 'persona-note';
    note.textContent = data.judgement;
    const list = document.createElement('ol');
    list.className = 'persona-result';
    for (const item of data.results) {
      const row = document.createElement('li');
      row.className = item.ok ? 'pass' : 'fail';
      const title = document.createElement('strong');
      title.textContent = `${item.ok ? '통과' : '실패'} · ${item.title}`;
      row.append(title);
      if (item.failureLabels?.length) {
        const why = document.createElement('p');
        why.textContent = `규칙: ${item.failureLabels.join(', ')}`;
        row.append(why);
      }
      if (item.detail) {
        const detail = document.createElement('p');
        detail.textContent = item.detail;
        row.append(detail);
      }
      if (item.text) {
        const reply = document.createElement('p');
        reply.className = 'persona-reply';
        reply.textContent = item.text;
        row.append(reply);
      }
      if (item.note) {
        const aside = document.createElement('p');
        aside.className = 'persona-note';
        aside.textContent = item.note;
        row.append(aside);
      }
      list.append(row);
    }
    report.replaceChildren(note, list);
  }

  async function run() {
    if (controller) {
      controller.abort();
      return;
    }
    controller = new AbortController();
    button.textContent = '점검 중지';
    status.textContent = '고정 시나리오를 검사하는 중';
    report.replaceChildren();
    try {
      const response = await fetch('/api/persona/check', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: '{}',
        signal: controller.signal,
      });
      if (response.status === 204) return;
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || '점검을 끝내지 못했어요.');
      render(data);
    } catch (error) {
      if (error.name === 'AbortError') status.textContent = '점검을 중지했어요.';
      else status.textContent = error.message || '점검을 끝내지 못했어요.';
    } finally {
      controller = null;
      button.textContent = '점검 실행';
    }
  }

  button.addEventListener('click', () => void run());
  return {close() { controller?.abort(); }};
}
