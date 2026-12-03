const status = document.getElementById('status');
const workerUpdate = document.getElementById('worker-update');
const buttons = [...document.querySelectorAll('button')];

async function refresh() {
  const result = await send({type: 'status'});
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
  if (!result) throw new Error('확장 프로그램에서 응답이 없어요. 팝업을 다시 열어 주세요.');
  if (result.error === 'Unknown message') {
    workerUpdate.hidden = false;
    throw new Error('확장 새로고침 후 이 채팅 연결을 다시 눌러 주세요.');
  }
  if (result.error) throw new Error(result.error);
  return result;
}

document.getElementById('connect').onclick = () => act(async () => {
  const [tab] = await chrome.tabs.query({active: true, currentWindow: true});
  if (!tab) throw new Error('활성 ChatGPT 탭이 없어.');
  return send({type: 'select', tabId: tab.id});
});
document.getElementById('disconnect').onclick = () => act(() => send({type: 'disconnect'}));
document.getElementById('manage-extensions').onclick = () => chrome.tabs.create({url: 'chrome://extensions/'});
send({type: 'popup-check'}).catch(() => {});
refresh().catch(error => { status.textContent = error.message; });
