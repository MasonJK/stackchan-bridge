const BASE = 'http://127.0.0.1:8765';

function chatId(url) {
  try {
    const value=new URL(url);
    if(value.hostname !== 'chatgpt.com') return null;
    return value.pathname.match(/^\/c\/([a-zA-Z0-9-]+)\/?$/)?.[1] || null;
  } catch (_) { return null; }
}

async function request(endpoint, method, body) {
  const response = await fetch(BASE+endpoint, {
    method,
    headers: body ? {'Content-Type':'application/json'} : {},
    body: body ? JSON.stringify(body) : undefined
  });
  if(!response.ok) throw new Error('Local bridge: HTTP '+response.status);
  return response.json();
}

chrome.runtime.onMessage.addListener((msg,sender,respond)=>{
  (async()=>{
    if(msg.type==='select') {
      const id=chatId(msg.url);
      if(!id) throw new Error('Open a chatgpt.com/c/... conversation first.');
      const target={provider:'chatgpt_web',conversation_id:id};
      const result=await request('/api/target','POST',target);
      await chrome.storage.local.set({selected:target});
      return result;
    }
    if(msg.type==='disconnect') {
      const result=await request('/api/target','DELETE');
      await chrome.storage.local.remove('selected');
      return result;
    }
    if(msg.type==='status') {
      const [s,server] = await Promise.all([
        chrome.storage.local.get('selected'),
        request('/api/state','GET')
      ]);
      return {selected:s.selected||null,server};
    }
    if(msg.type==='activity') {
      const id=chatId(sender.url||'');
      const {selected}=await chrome.storage.local.get('selected');
      if(!id || !selected || selected.conversation_id!==id) return {accepted:false,reason:'not_selected'};
      if(!['IDLE','THINKING','RESPONDING','WAITING_USER','ERROR'].includes(msg.state))
        return {accepted:false,reason:'invalid_state'};
      return await request('/api/events','POST',{...selected,state:msg.state});
    }
    return {error:'unknown_message'};
  })().then(respond).catch(e=>respond({error:String(e.message||e)}));
  return true;
});
