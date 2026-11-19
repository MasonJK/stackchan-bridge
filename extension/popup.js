const status = document.getElementById('status');
const diagnosisStatus = document.getElementById('diagnosis-status');
const diagnosisResult = document.getElementById('diagnosis-result');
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
  return result;
}

async function sendFromActiveTab(type) {
  const [tab] = await chrome.tabs.query({active: true, currentWindow: true});
  if (!tab) throw new Error('활성 ChatGPT 탭이 없어.');
  return send({type, tabId: tab.id});
}

document.getElementById('connect').onclick = () => act(() => sendFromActiveTab('select'));
document.getElementById('disconnect').onclick = () => act(() => send({type: 'disconnect'}));
document.getElementById('diagnosis-start').onclick = () => act(async () => {
  await sendFromActiveTab('diagnosis-start');
  diagnosisResult.hidden = true;
  diagnosisStatus.hidden = false;
  diagnosisStatus.textContent = '2분 동안 기록해요. 새 메시지를 보내고 답변이 끝나면 진단 결과를 복사해 주세요.';
});
document.getElementById('diagnosis-report').onclick = () => act(async () => {
  const {report} = await sendFromActiveTab('diagnosis-report');
  const text = JSON.stringify(report, null, 2);
  diagnosisStatus.hidden = false;
  try {
    await navigator.clipboard.writeText(text);
    diagnosisResult.hidden = true;
    diagnosisStatus.textContent = '진단 결과를 복사했어요.';
  } catch {
    diagnosisResult.hidden = false;
    diagnosisResult.value = text;
    diagnosisResult.select();
    diagnosisStatus.textContent = '아래 진단 결과를 Ctrl+C로 복사해 주세요.';
  }
});
act(async () => {});
