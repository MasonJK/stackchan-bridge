const status = document.getElementById('status');
const diagnosisStatus = document.getElementById('diagnosis-status');
const diagnosisResult = document.getElementById('diagnosis-result');
const diagnosisDownload = document.getElementById('diagnosis-download');
const workerUpdate = document.getElementById('worker-update');
const buttons = [...document.querySelectorAll('button')];

async function refresh() {
  const result = await send({type: 'status'});
  status.textContent = result.target
    ? `${result.target.provider} / ${result.target.conversation_id} · ${result.state}`
    : '선택된 채팅 없음';
}

async function act(action, feedback = status) {
  buttons.forEach(button => { button.disabled = true; });
  try {
    await action();
    if (feedback === status) await refresh();
  } catch (error) {
    feedback.textContent = error.message;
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

async function sendFromActiveTab(type) {
  const [tab] = await chrome.tabs.query({active: true, currentWindow: true});
  if (!tab) throw new Error('활성 ChatGPT 탭이 없어.');
  return send({type, tabId: tab.id});
}

function clearDiagnosisResult() {
  const previousUrl = diagnosisDownload.getAttribute('href');
  if (previousUrl) URL.revokeObjectURL(previousUrl);
  diagnosisDownload.removeAttribute('href');
  diagnosisDownload.hidden = true;
  diagnosisResult.value = '';
  diagnosisResult.hidden = true;
  diagnosisStatus.hidden = true;
}

function diagnose(message, action) {
  clearDiagnosisResult();
  diagnosisStatus.hidden = false;
  diagnosisStatus.textContent = message;
  return act(action, diagnosisStatus);
}

document.getElementById('connect').onclick = () => act(() => {
  clearDiagnosisResult();
  return sendFromActiveTab('select');
});
document.getElementById('disconnect').onclick = () => act(() => {
  clearDiagnosisResult();
  return send({type: 'disconnect'});
});
document.getElementById('manage-extensions').onclick = () => chrome.tabs.create({url: 'chrome://extensions/'});
document.getElementById('diagnosis-start').onclick = () => diagnose('진단을 시작하는 중…', async () => {
  await sendFromActiveTab('diagnosis-start');
  diagnosisStatus.textContent = '2분 동안 기록해요. 새 메시지의 답변이 끝나면 진단 결과 보기를 눌러 주세요.';
});
document.getElementById('diagnosis-pick-answer').onclick = () => diagnose('답변의 글자 부분을 한 번 눌러 주세요.', async () => {
  await sendFromActiveTab('diagnosis-pick-answer');
  window.close();
});
document.getElementById('diagnosis-report').onclick = () => diagnose('진단 결과를 불러오는 중…', async () => {
  const {report} = await sendFromActiveTab('diagnosis-report');
  if (!report) throw new Error('진단 결과가 없어요. 먼저 진단 시작을 눌러 주세요.');
  const text = JSON.stringify(report, null, 2);
  diagnosisResult.value = text;
  diagnosisResult.hidden = false;
  diagnosisDownload.href = URL.createObjectURL(new Blob([text], {type: 'application/json'}));
  diagnosisDownload.hidden = false;
  diagnosisStatus.textContent = report.picked_answer?.status === 'awaiting_click'
    ? '답변 클릭이 기록되지 않았어요. 답변 구조 선택을 다시 눌러 주세요.'
    : '아래 결과를 Ctrl+C로 복사하거나 파일로 저장하세요.';
  diagnosisResult.focus();
  diagnosisResult.select();
});
send({type: 'diagnostics-capability'}).catch(() => {});
refresh().catch(error => { status.textContent = error.message; });
