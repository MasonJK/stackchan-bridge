// Injected into the explicitly selected main document. Inspect only UI structure.
(() => {
  if (globalThis.stackchanBridgeContent) return;
  globalThis.stackchanBridgeContent = true;

  const STOP = [
    'button[data-testid="stop-button"]',
    'button[data-testid="stop-button-chatgpt"]',
    'button[aria-label="Stop generating"]',
    'button[aria-label="Stop response"]',
    'button[aria-label="응답 중지"]',
  ].join(',');
  const READY = [
    'button[data-testid="send-button"]',
    'button[data-testid="composer-speech-button"]',
    'button[data-testid="voice-mode-button"]',
    'button[aria-label="Start voice mode"]',
  ].join(',');
  const COMPOSER = '#prompt-textarea, form[data-chatgpt-composer]';
  const ASSISTANT = '[data-message-author-role="assistant"]';
  const ANSWER = '.markdown, .standard-markdown, [data-testid="assistant-message-content"]';
  const HEARTBEAT_MS = 5000;
  let observation;

  function visible(element) {
    return element.getClientRects().length > 0 && !element.closest('[aria-hidden="true"]');
  }

  function hasControl(selector) {
    return Array.from(document.querySelectorAll(selector)).some(visible);
  }

  function latestAnswer() {
    const messages = document.querySelectorAll(ASSISTANT);
    const message = messages[messages.length - 1];
    if (!message) return null;
    const answer = message.querySelector(ANSWER);
    if (!answer?.hasChildNodes() || !visible(answer)) return null;
    return message.getAttribute('data-message-id') || message;
  }

  function observe(conversationId, observationId) {
    const routeMatches = () => location.pathname.match(
      /^\/c\/([a-zA-Z0-9-]{1,160})\/?$/
    )?.[1] === conversationId;
    if (!routeMatches()) return false;

    let baseline = latestAnswer();
    let state;
    let queued;
    let responding = false;

    function send(next, detached = false) {
      chrome.runtime.sendMessage({type: 'activity', observationId, state: next, detached})
        .then(result => {
          if (result?.accepted === false && observation?.id === observationId) stop();
        })
        .catch(() => {
          // The heartbeat retries after a transient connection failure.
        });
    }

    function inspect(heartbeat = false) {
      if (!routeMatches()) {
        detach();
        return;
      }

      const answer = latestAnswer();
      let next;
      if (hasControl(STOP)) {
        responding ||= answer !== null && answer !== baseline;
        next = responding ? 'RESPONDING' : 'THINKING';
      } else {
        baseline = answer;
        responding = false;
        next = hasControl(COMPOSER) && hasControl(READY) ? 'WAITING_USER' : 'UNKNOWN';
      }

      if (heartbeat || next !== state) {
        state = next;
        send(next);
      }
    }

    function stop() {
      observer.disconnect();
      clearTimeout(queued);
      clearInterval(heartbeat);
      window.removeEventListener('pagehide', detach);
      observation = undefined;
    }

    function detach() {
      stop();
      send('UNKNOWN', true);
    }

    const observer = new MutationObserver(() => {
      if (queued !== undefined) return;
      queued = setTimeout(() => {
        queued = undefined;
        inspect();
      }, 90);
    });
    observer.observe(document.documentElement, {
      subtree: true,
      childList: true,
      attributes: true,
      attributeFilter: ['data-testid', 'data-message-author-role', 'aria-label', 'aria-hidden', 'hidden', 'class'],
    });
    const heartbeat = setInterval(() => inspect(true), HEARTBEAT_MS);
    window.addEventListener('pagehide', detach);
    observation = {id: observationId, stop};
    inspect();
    return true;
  }

  chrome.runtime.onMessage.addListener((message, sender, respond) => {
    if (sender.id !== chrome.runtime.id) return;
    if (message.type === 'observe') {
      observation?.stop();
      respond(observe(message.conversationId, message.observationId));
    } else if (message.type === 'stop' && observation?.id === message.observationId) {
      observation.stop();
      respond(true);
    }
  });
})();
