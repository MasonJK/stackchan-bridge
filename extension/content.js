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
    '[data-assistant-markdown-root]',
    '[data-markdown-text-style="assistant-message"]',
    '[data-message-author-role="assistant"] :is(.markdown, .standard-markdown, [data-testid="assistant-message-content"])',
  ].join(',');
  const HEARTBEAT_MS = 5000;
  let observation;
  let stoppedDiagnosis;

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

  function hasRenderedText(answer) {
    const textNodes = document.createTreeWalker(answer, NodeFilter.SHOW_TEXT);
    const range = document.createRange();
    while (textNodes.nextNode()) {
      const text = textNodes.currentNode;
      const parent = text.parentElement;
      if (parent.closest('[aria-hidden="true"], [inert], script, style') ||
          getComputedStyle(parent).visibility !== 'visible') continue;
      // Measure the rendered range without reading the text.
      range.selectNodeContents(text);
      const bounds = range.getBoundingClientRect();
      if (bounds.width > 0 && bounds.height > 0) return true;
    }
    return false;
  }

  function latestAnswer() {
    const answers = document.querySelectorAll(ANSWER);
    for (let index = answers.length - 1; index >= 0; index--) {
      const answer = answers[index];
      if (!visible(answer) || answer.closest(SIDE_CHAT) || !hasRenderedText(answer)) continue;
      const turn = answer.closest('[data-message-author-role="assistant"], [data-turn-key]');
      return turn?.getAttribute('data-message-id') || turn?.getAttribute('data-turn-key') || turn || answer;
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
    let responding = false;
    let diagnosis;

    function send(next, detached = false) {
      const capture = diagnosis;
      chrome.runtime.sendMessage({type: 'activity', observationId, state: next, detached})
        .then(result => {
          capture?.delivery(next, result?.accepted === true ? 'accepted' :
            result?.accepted === false ? 'rejected' : 'failed');
          if (result?.accepted === false && observation?.id === observationId) stop();
        })
        .catch(() => {
          capture?.delivery(next, 'failed');
          // The heartbeat retries after a transient connection failure.
        });
    }

    function inspect(heartbeat = false) {
      if (!routeMatches()) {
        detach();
        return;
      }

      const form = composer();
      const answer = latestAnswer();
      const busy = Boolean(form && hasControl(form, STOP));
      const newAnswer = answer !== null && answer !== baseline;
      let next;
      if (busy) {
        responding ||= newAnswer;
        next = responding ? 'RESPONDING' : 'THINKING';
      } else {
        baseline = answer;
        responding = false;
        next = form && hasControl(form, form === document ? READY : COMPOSER_READY)
          ? 'WAITING_USER' : 'UNKNOWN';
      }

      if (diagnosis?.active()) {
        diagnosis.sample({
          state: next,
          busy,
          answer_roots: Array.from(document.querySelectorAll(ANSWER)).filter(node => !node.closest(SIDE_CHAT)).length,
          rendered_answer: answer !== null,
          new_rendered_answer: newAnswer,
        });
      }
      if (heartbeat || next !== state) {
        state = next;
        send(next);
      }
    }

    function stop() {
      if (diagnosis && routeMatches()) {
        stoppedDiagnosis = {id: observationId, report: diagnosis.report()};
      }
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

    const observer = new MutationObserver(records => {
      if (diagnosis && routeMatches()) diagnosis.recordChanges(records);
      if (queued !== undefined || !records.some(record => record.type !== 'characterData' ||
          record.target.parentElement?.closest(ANSWER))) return;
      queued = setTimeout(() => {
        queued = undefined;
        inspect();
      }, 90);
    });
    observer.observe(document.documentElement, {
      subtree: true,
      childList: true,
      attributes: true,
      characterData: true,
      attributeFilter: [
        'data-testid', 'data-message-author-role', 'data-markdown-text-style', 'data-assistant-markdown-root',
        'data-composer-voice-start', 'data-chatgpt-composer', 'type', 'd', 'aria-label', 'aria-hidden',
        'hidden', 'inert', 'class',
      ],
    });
    const heartbeat = setInterval(() => inspect(true), HEARTBEAT_MS);
    window.addEventListener('pagehide', detach);
    observation = {
      id: observationId,
      stop,
      startDiagnosis() {
        diagnosis = globalThis.createStackchanDiagnosis();
        inspect();
      },
      diagnosisReport: () => diagnosis?.report() ?? null,
    };
    inspect();
    return true;
  }

  chrome.runtime.onMessage.addListener((message, sender, respond) => {
    if (sender.id !== chrome.runtime.id) return;
    if (message.type === 'observe') {
      observation?.stop();
      stoppedDiagnosis = undefined;
      respond(observe(message.conversationId, message.observationId));
    } else if (message.type === 'stop' && observation?.id === message.observationId) {
      observation.stop();
      respond(true);
    } else if (observation?.id === message.observationId) {
      if (message.type === 'diagnosis-start') {
        observation.startDiagnosis();
        respond(true);
      } else if (message.type === 'diagnosis-report') {
        respond(observation.diagnosisReport());
      }
    } else if (message.type === 'diagnosis-report' && stoppedDiagnosis?.id === message.observationId) {
      respond(stoppedDiagnosis.report);
    }
  });
})();
