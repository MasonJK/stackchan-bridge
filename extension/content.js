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
  const CONVERSATION_OWNER = 'data-chatgpt-conversation-selection-target';
  const EXCLUDED_TRANSCRIPT = '[data-rail-chat-transcript], [data-app-action-timeline-scroll][role="presentation"]';
  const ANSWER = [
    '[data-content-search-unit-key$=":assistant"]',
    '[data-chatgpt-search-unit-key$=":assistant"]',
    '[data-assistant-markdown-root]',
    '[data-markdown-text-style="assistant-message"]',
    '[data-message-author-role="assistant"] :is(.markdown, .standard-markdown, [data-testid="assistant-message-content"])',
  ].join(',');
  const EXCLUDED_ANSWER_TEXT = [
    '[aria-hidden="true"]', '[hidden]', '[inert]', '.sr-only', '.visually-hidden',
    '[role="status"]', '[role="progressbar"]', '[role="alert"]', 'button', '[role="button"]',
    ':is(h1, h2, h3, h4, h5, h6)[data-conversation-role]', 'script', 'style',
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
      if (parent.closest(EXCLUDED_ANSWER_TEXT) ||
          getComputedStyle(parent).visibility !== 'visible') continue;
      // Measure the rendered range without reading the text.
      range.selectNodeContents(text);
      const bounds = range.getBoundingClientRect();
      if (bounds.width > 0 && bounds.height > 0) return true;
    }
    return false;
  }

  function latestAnswer(answers) {
    for (let index = answers.length - 1; index >= 0; index--) {
      const answer = answers[index];
      if (!visible(answer) || !hasRenderedText(answer)) continue;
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

    function inConversation(element) {
      if (element.closest(EXCLUDED_TRANSCRIPT)) return false;
      const owner = element.closest('[' + CONVERSATION_OWNER + ']');
      return owner ? owner.getAttribute(CONVERSATION_OWNER) === conversationId : !element.closest(SIDE_CHAT);
    }

    const answerRoots = () => [...document.querySelectorAll(ANSWER)].filter(inConversation);
    let baseline = latestAnswer(answerRoots());
    let state;
    let queued;
    let responding = false;
    let diagnosis;
    let cancelPick;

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
      const answers = answerRoots();
      const answer = latestAnswer(answers);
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
          answer_roots: answers.length,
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
      cancelPick?.();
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
        'data-content-search-unit-key', 'data-chatgpt-search-unit-key', CONVERSATION_OWNER,
        'data-composer-voice-start', 'data-chatgpt-composer', 'type', 'd', 'aria-label', 'aria-hidden',
        'hidden', 'inert', 'class', 'role',
      ],
    });
    const heartbeat = setInterval(() => inspect(true), HEARTBEAT_MS);
    window.addEventListener('pagehide', detach);

    function startDiagnosis() {
      cancelPick?.();
      diagnosis = globalThis.createStackchanDiagnosis(inConversation);
      inspect();
    }

    function pickAnswer() {
      startDiagnosis();
      diagnosis.waitForAnswerPick();
      const controller = new AbortController();
      const timeout = setTimeout(() => cancelPick?.(), 30000);
      cancelPick = () => {
        clearTimeout(timeout);
        controller.abort();
        cancelPick = undefined;
      };

      function capture(path, kind) {
        if (controller.signal.aborted || !routeMatches()) return;
        const elements = path.filter(node => node instanceof Element);
        const target = elements[0];
        const owner = elements.find(node => node.hasAttribute(CONVERSATION_OWNER));
        if (!target || (owner && owner.getAttribute(CONVERSATION_OWNER) !== conversationId)) return;
        diagnosis.pickAnswer(path, {
          kind,
          in_observed_scope: kind === 'element' && target.getRootNode() === document && inConversation(target),
          known_answer_marker: elements.some(node => node.matches(ANSWER)),
        });
        cancelPick?.();
      }

      const options = {capture: true, signal: controller.signal};
      document.addEventListener('click', event => {
        if (!event.isTrusted) return;
        const path = event.composedPath();
        if (path.some(node => node instanceof Element &&
            node.matches('button, a, nav, form, [role="button"], [contenteditable="true"]'))) return;
        capture(path, 'element');
      }, options);

      const previousFocus = document.activeElement;
      window.addEventListener('blur', () => {
        // A click in an embedded frame does not bubble to the conversation document.
        setTimeout(() => {
          const frame = document.activeElement;
          if (frame === previousFocus || frame?.localName !== 'iframe') return;
          const path = [];
          for (let node = frame; node; node = node.parentElement) path.push(node);
          capture(path, 'iframe');
        }, 0);
      }, options);
    }

    observation = {
      id: observationId,
      stop,
      startDiagnosis,
      pickAnswer,
      diagnosisReport() {
        cancelPick?.();
        return diagnosis?.report() ?? null;
      },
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
      } else if (message.type === 'diagnosis-pick-answer') {
        observation.pickAnswer();
        respond(true);
      } else if (message.type === 'diagnosis-report') {
        respond(observation.diagnosisReport());
      }
    } else if (message.type === 'diagnosis-report' && stoppedDiagnosis?.id === message.observationId) {
      respond(stoppedDiagnosis.report);
    }
  });
})();
