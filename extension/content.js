// Prototype heuristic: UI markup may change without notice.
// Only sends status labels. Never sends message text, cookies, or session tokens.
(() => {
  const chatId = () => location.pathname.match(/^\/c\/([a-zA-Z0-9-]+)\/?$/)?.[1] || null;
  const stopSelector = [
    'button[data-testid="stop-button"]',
    'button[data-testid="stop-button-chatgpt"]',
    'button[aria-label*="Stop generating"]',
    'button[aria-label*="Stop response"]',
    'button[aria-label*="중지"]'
  ].join(',');
  const assistantSelector='[data-message-author-role="assistant"]';
  let currentId=chatId();
  let state='WAITING_USER';
  let turnStart=0;
  let seenStop=false;
  let responseStarted=false;
  let priorAssistantCount=0;
  let priorLength=0;
  let lastSentAt=0;
  let scheduled=false;

  function metrics() {
    const list=document.querySelectorAll(assistantSelector);
    const last=list.length ? list[list.length-1] : null;
    // Length is calculated locally solely to infer streaming; text is not sent.
    return {count:list.length,length:last ? (last.textContent||'').length : 0};
  }
  function send(next) {
    const now=Date.now();
    if(next!==state || now-lastSentAt>7000) {
      state=next;lastSentAt=now;
      chrome.runtime.sendMessage({type:'activity',state:next},()=>{
        // Ignore errors when bridge is not running.
        void chrome.runtime.lastError;
      });
    }
  }
  function inspect() {
    const id=chatId();
    if(id!==currentId) {
      currentId=id;turnStart=0;seenStop=false;responseStarted=false;
      const fresh=metrics();priorAssistantCount=fresh.count;priorLength=fresh.length;
      send('WAITING_USER');
    }
    if(!id) return;
    const stopping=Boolean(document.querySelector(stopSelector));
    const now=metrics();
    if(stopping && !seenStop) {
      seenStop=true;turnStart=turnStart||Date.now();responseStarted=false;
      priorAssistantCount=now.count;priorLength=now.length;
    }
    if(turnStart && (now.count>priorAssistantCount || (now.count===priorAssistantCount && now.length>priorLength))) {
      responseStarted=true;
    }
    priorAssistantCount=now.count;priorLength=now.length;
    if(stopping) send(responseStarted ? 'RESPONDING' : 'THINKING');
    else if(turnStart && Date.now()-turnStart>400) {
      turnStart=0;seenStop=false;responseStarted=false;send('WAITING_USER');
    } else if(!turnStart) send('WAITING_USER');
  }
  function queueInspect() {
    if(scheduled) return;
    scheduled=true;
    setTimeout(()=>{scheduled=false;inspect();},260);
  }
  function submitted(event) {
    if(!chatId()) return;
    // This is a best-effort early signal, not a ChatGPT-internal event API.
    const target=event.target;
    if(event.type==='keydown') {
      if(event.key!=='Enter'||event.shiftKey||event.isComposing) return;
      if(!target?.closest?.('[contenteditable="true"],textarea')) return;
    } else if(event.type==='click') {
      if(!target?.closest?.('button[data-testid="send-button"],button[aria-label="Send message"],button[aria-label="전송"]')) return;
    }
    const now=metrics();priorAssistantCount=now.count;priorLength=now.length;
    turnStart=Date.now();seenStop=false;responseStarted=false;send('THINKING');
    setTimeout(queueInspect,400);
  }
  document.addEventListener('keydown',submitted,true);
  document.addEventListener('click',submitted,true);
  new MutationObserver(queueInspect).observe(document.documentElement,{subtree:true,childList:true,characterData:true});
  setInterval(inspect,2000);
  inspect();
})();
