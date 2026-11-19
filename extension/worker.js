const BASE = 'http://127.0.0.1:8765';
const STATES = new Set(['IDLE', 'THINKING', 'WAITING_USER']);

function chatId(url) {
  if (!url) return null;
  const page = new URL(url);
  if (page.origin !== 'https://chatgpt.com') return null;
  return page.pathname.match(/^\/c\/([a-zA-Z0-9-]{1,160})\/?$/)?.[1] ?? null;
}

async function request(endpoint, method = 'GET', body) {
  const response = await fetch(BASE + endpoint, {
    method,
    headers: body ? {'Content-Type': 'application/json'} : {},
    body: body ? JSON.stringify(body) : undefined,
    credentials: 'omit',
    signal: AbortSignal.timeout(3000),
  });
  if (!response.ok) throw new Error('Local bridge: HTTP ' + response.status);
  return response.json();
}

function tellTab(binding, message) {
  return chrome.tabs.sendMessage(binding.tabId, {
    ...message,
    observationId: binding.observationId,
  }, {documentId: binding.documentId});
}

async function stopTab(binding) {
  if (binding) await tellTab(binding, {type: 'stop'}).catch(() => {});
}

async function select(tabId, previous) {
  const tab = await chrome.tabs.get(tabId);
  const id = chatId(tab.url);
  if (!id) throw new Error('Open a https://chatgpt.com/c/... conversation first.');
  const [injected] = await chrome.scripting.executeScript({
    target: {tabId},
    files: ['content.js'],
  });
  const binding = {
    target: {provider: 'chatgpt_web', conversation_id: id},
    tabId,
    documentId: injected.documentId,
    observationId: crypto.randomUUID(),
  };

  await request('/api/target', 'POST', {
    ...binding.target,
    observation_id: binding.observationId,
  });
  await chrome.storage.session.set({binding});
  await stopTab(previous);

  const started = await tellTab(binding, {type: 'observe', conversationId: id}).catch(() => false);
  if (!started) throw new Error('The conversation changed or closed. Select it again.');
}

async function activity(message, sender, binding) {
  if (!binding || sender.frameId !== 0 || sender.tab?.id !== binding.tabId ||
      sender.documentId !== binding.documentId || message.observationId !== binding.observationId) {
    return {accepted: false};
  }

  const id = binding.target.conversation_id;
  if (!message.detached) {
    const tab = await chrome.tabs.get(binding.tabId).catch(() => null);
    if (chatId(sender.url) !== id || chatId(tab?.url) !== id || !STATES.has(message.state)) {
      return {accepted: false};
    }
  }

  return request('/api/events', 'POST', {
    ...binding.target,
    observation_id: binding.observationId,
    state: message.detached ? 'IDLE' : message.state,
  });
}

async function handle(message, sender) {
  if (sender.id !== chrome.runtime.id) return {error: 'Invalid sender'};
  const {binding} = await chrome.storage.session.get('binding');
  if (message.type === 'activity') return activity(message, sender, binding);
  if (sender.url !== chrome.runtime.getURL('popup.html')) return {error: 'Invalid sender'};

  switch (message.type) {
    case 'select':
      await select(message.tabId, binding);
      return {ok: true};
    case 'disconnect':
      await request('/api/target', 'DELETE');
      await chrome.storage.session.remove('binding');
      await stopTab(binding);
      return {ok: true};
    case 'status':
      return request('/api/state');
    case 'popup-check':
      return {ok: true};
    default:
      return {error: 'Unknown message'};
  }
}

// Keep a tab's updates and explicit selection/disconnect operations in arrival order.
let pending = Promise.resolve();
chrome.runtime.onMessage.addListener((message, sender, respond) => {
  pending = pending.then(() => handle(message, sender)).then(
    result => respond(result),
    error => respond({error: error.message}),
  );
  return true;
});
