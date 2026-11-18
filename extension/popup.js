const status=document.getElementById('status');
const send=msg=>new Promise(resolve=>chrome.runtime.sendMessage(msg,resolve));
async function activeUrl(){const [tab]=await chrome.tabs.query({active:true,currentWindow:true});return tab?.url||'';}
async function refresh(){
  const r=await send({type:'status'});
  status.textContent=r?.error ? '서버가 실행 중인지 확인: '+r.error :
    r?.server?.target ? `현재 연결: ${r.server.target.provider} / ${r.server.target.conversation_id}\n상태: ${r.server.state}` : '선택된 채팅 없음';
}
document.getElementById('connect').onclick=async()=>{
  const r=await send({type:'select',url:await activeUrl()});
  status.textContent=r?.error ? r.error : '연결 완료';
  if(!r?.error) await refresh();
};
document.getElementById('disconnect').onclick=async()=>{
  const r=await send({type:'disconnect'});
  status.textContent=r?.error ? r.error : '연결 해제 완료';
};
refresh();
