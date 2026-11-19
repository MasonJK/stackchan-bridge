// Injected into the explicitly selected main document. Inspect only UI structure.
(() => {
  if (globalThis.stackchanBridgeContent) return;
  globalThis.stackchanBridgeContent = true;

  const STOP = [
    'button[data-testid="stop-button"]',
    'button[data-testid="stop-button-chatgpt"]',
    'button[aria-label="Stop"]',
    'button[aria-label="Stop generating"]',
    'button[aria-label="Stop response"]',
    'button[aria-label="Stop streaming"]',
    'button[aria-label="중지"]',
    'button[aria-label="응답 중지"]',
    // Current ChatGPT uses the square Stop icon in the primary composer action.
    'button.size-token-button-composer[type="button"]:has(svg.icon-primary-action > path[d^="M4.5 5.75C4.5 5.05964"])',
  ].join(',');
  const READY = [
    'button[data-testid="send-button"]',
    'button[data-testid="composer-speech-button"]',
    'button[data-testid="voice-mode-button"]',
    'button[aria-label="Start voice mode"]',
  ].join(',');
  const COMPOSER_READY = `${READY}, button[type="submit"], button[data-composer-voice-start]`;
  const SIDE_CHAT = '[data-app-shell-focus-area="right-panel"], [data-rail-chat-transcript]';
  const ANSWER = [
    '[data-markdown-text-style="assistant-message"]',
    '[data-message-author-role="assistant"] :is(.markdown, .standard-markdown, [data-testid="assistant-message-content"])',
  ].join(',');
  const HEARTBEAT_MS = 5000;
  const ANSWER_SETTLE_MS = 500;
  const RESPONSE_DISPLAY_MS = 750;
  let observation;

  function visible(element) {
    return element.getClientRects().length > 0 && !element.closest('[aria-hidden="true"], [inert]') &&
      getComputedStyle(element).visibility === 'visible';
  }

  function composer() {
    const forms = Array.from(document.querySelectorAll('form[data-chatgpt-composer]'))
      .filter(form => visible(form) && !form.closest(SIDE_CHAT));
    if (forms.length) return forms.length === 1 ? forms[0] : null;
    const legacyInput = document.getElementById('prompt-textarea');
    return legacyInput && visible(legacyInput) && !legacyInput.closest(SIDE_CHAT)
      ? legacyInput.closest('form') ?? document : null;
  }

  function hasControl(scope, selector) {
    return Array.from(scope.querySelectorAll(selector)).some(
      control => visible(control) && !control.closest(SIDE_CHAT),
    );
  }

  function latestAnswer() {
    const answers = document.querySelectorAll(ANSWER);
    for (let index = answers.length - 1; index >= 0; index--) {
      const answer = answers[index];
      if (!answer.hasChildNodes() || !visible(answer) || answer.closest(SIDE_CHAT)) continue;
      const turn = answer.closest('[data-message-author-role="assistant"], [data-turn-key]');
      return {
        key: turn?.getAttribute('data-message-id') || turn?.getAttribute('data-turn-key') || turn || answer,
        animating: answer.hasAttribute('data-markdown-animated'),
      };
    }
    return null;
  }

  function observe(conversationId, observationId) {
    const routeMatches = () => location.pathname.match(
      /^\/c\/([a-zA-Z0-9-]{1,160})\/?$/
    )?.[1] === conversationId;
    if (!routeMatches()) return false;

    let baseline = latestAnswer();
    let state;
    let queued;
    let transition;
    let wasBusy = false;
    let awaitAnswerUntil = 0;
    let showResponseUntil = 0;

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

      clearTimeout(transition);
      const form = composer();
      const busy = Boolean(form && hasControl(form, STOP));
      const answer = latestAnswer();
      const now = performance.now();

      if (busy && !wasBusy) {
        showResponseUntil = 0;
        awaitAnswerUntil = 0;
      } else if (!busy && wasBusy && !showResponseUntil) {
        // The composer can become ready before the reply is mounted.
        awaitAnswerUntil = now + ANSWER_SETTLE_MS;
      }
      wasBusy = busy;

      const awaitingAnswer = busy || now < awaitAnswerUntil;
      if (!showResponseUntil && awaitingAnswer && answer &&
          (answer.key !== baseline?.key || (answer.animating && !baseline?.animating))) {
        baseline = answer;
        showResponseUntil = now + RESPONSE_DISPLAY_MS;
      }

      let next;
      let recheckAt = 0;
      if (showResponseUntil && (busy || now < showResponseUntil)) {
        next = 'RESPONDING';
        recheckAt = showResponseUntil;
      } else if (awaitingAnswer && !showResponseUntil) {
        next = 'THINKING';
        recheckAt = awaitAnswerUntil;
      } else {
        baseline = answer;
        next = form && hasControl(form, form === document ? READY : COMPOSER_READY)
          ? 'WAITING_USER' : 'UNKNOWN';
      }

      if (!busy && recheckAt > now) {
        transition = setTimeout(inspect, Math.ceil(recheckAt - now));
      }

      if (heartbeat || next !== state) {
        state = next;
        send(next);
      }
    }

    function stop() {
      observer.disconnect();
      clearTimeout(queued);
      clearTimeout(transition);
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
      attributeFilter: [
        'data-testid', 'data-message-author-role', 'data-markdown-text-style', 'data-markdown-animated',
        'data-composer-voice-start', 'data-chatgpt-composer', 'type', 'd', 'aria-label', 'aria-hidden',
        'hidden', 'inert', 'class',
      ],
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
