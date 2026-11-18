const status = document.getElementById('status');
const buttons = [...document.querySelectorAll('button')];

async function refresh() {
  const result = await chrome.runtime.sendMessage({type: 'status'});
  if (result.error) throw new Error(result.error);
  status.textContent = result.target
    ? `${result.target.provider} / ${result.target.conversation_id} · ${result.state}`
    : '선택된 채팅 없음';
}

async function act(action) {
  buttons.forEach(button => { button.disabled = true; });
  try {
    await action();
    await refresh();
  } catch (error) {
    status.textContent = error.message;
  } finally {
    buttons.forEach(button => { button.disabled = false; });
  }
}

async function send(message) {
  const result = await chrome.runtime.sendMessage(message);
  if (result.error) throw new Error(result.error);
}

document.getElementById('connect').onclick = () => act(async () => {
  const [tab] = await chrome.tabs.query({active: true, currentWindow: true});
  if (!tab) throw new Error('활성 ChatGPT 탭이 없어.');
  await send({type: 'select', tabId: tab.id});
});
document.getElementById('disconnect').onclick = () => act(() => send({type: 'disconnect'}));
act(async () => {});
