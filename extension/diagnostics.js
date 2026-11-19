// Loaded in the selected tab's isolated extension world.
globalThis.createStackchanDiagnosis = function createDiagnosis(inConversation) {
  const startedAt = performance.now();
  const phases = [];
  const deliveries = {};
  const changes = {characterData: new Map(), childList: new Map()};
  const transcript = 'main, [role="main"], [data-thread-find-transcript], [data-app-action-timeline-scroll][role="region"]';
  const excluded = 'aside, nav, form, button, [role="button"], [contenteditable="true"]';
  const semanticAttribute = /^data-(?:assistant|chatgpt|conversation|content|markdown|message|role|testid|turn)(?:-[a-z-]{1,40})?$/;
  const roleAttributes = new Set(['data-conversation-role', 'data-message-author-role', 'data-message-role', 'data-role']);
  const semanticTags = new Set(['article', 'blockquote', 'code', 'div', 'h1', 'h2', 'li', 'ol', 'p', 'pre', 'section', 'span', 'ul']);
  const pickerTags = new Set([...semanticTags, 'aside', 'canvas', 'h3', 'h4', 'h5', 'h6',
    'iframe', 'main', 'math', 'svg', 'table', 'td']);
  const pickerClasses = ['assistant-message', 'conversation-turn', 'markdown', 'markdown-body',
    'message-content', 'prose', 'sr-only', 'standard-markdown', 'text-message', 'whitespace-pre-wrap'];
  const knownRoles = new Set(['article', 'assistant', 'group', 'log', 'main', 'presentation', 'region', 'status', 'user']);
  let pickedAnswer;
  let lastPhase;
  let finished = false;

  function active() {
    return !finished && performance.now() - startedAt < 120000;
  }

  function sample(phase) {
    if (!active()) return;
    const key = JSON.stringify(phase);
    if (key === lastPhase) return;
    lastPhase = key;
    if (phases.length < 30) {
      phases.push({ms: Math.round(performance.now() - startedAt), ...phase});
    }
  }

  function path(element, main) {
    const parts = [];
    for (let node = element; node && node !== main; node = node.parentElement) {
      const attrs = node.getAttributeNames().filter(name => semanticAttribute.test(name)).sort();
      const tag = semanticTags.has(node.localName) ? node.localName : 'element';
      // Keep the mutation site's tag and ancestor structural attributes only.
      if (node === element || attrs.length) {
        const markers = attrs.slice(0, 6).map(name => {
          const role = roleAttributes.has(name) ? node.getAttribute(name) : null;
          return '[' + name + (role === 'assistant' || role === 'user' ? '=' + role : '') + ']';
        });
        parts.push(tag + markers.join(''));
      }
      if (parts.length === 5) break;
    }
    return parts.join(' < ');
  }

  function recordChanges(records) {
    if (!active()) return;
    const ms = Math.round(performance.now() - startedAt);
    for (const record of records.slice(0, 80)) {
      if (!Object.hasOwn(changes, record.type)) continue;
      const added = record.type === 'childList' &&
        Array.from(record.addedNodes).find(node => node.nodeType === Node.ELEMENT_NODE && node.isConnected);
      const element = added || (record.type === 'characterData' ? record.target.parentElement : record.target);
      const main = element?.closest(transcript);
      if (!main || element.closest(excluded) || !inConversation(element)) continue;
      const counts = changes[record.type];
      const shape = path(element, main);
      const timing = counts.get(shape);
      if (timing) {
        timing.count += 1;
        timing.last_ms = ms;
      } else if (counts.size < 40) {
        counts.set(shape, {count: 1, first_ms: ms, last_ms: ms});
      }
    }
  }

  function delivery(state, status) {
    if (!active()) return;
    deliveries[state] ??= {};
    deliveries[state][status] = (deliveries[state][status] ?? 0) + 1;
  }

  function pickAnswer(path, details) {
    if (!active()) return;
    const hierarchy = [];
    for (const node of path) {
      if (node instanceof ShadowRoot) {
        hierarchy.push({tag: 'shadow-root'});
      } else if (node instanceof Element) {
        const attributes = node.getAttributeNames()
          .filter(name => /^data-[a-z-]{1,48}$/.test(name) || name === 'role' || name === 'aria-live')
          .sort().slice(0, 12);
        const classes = pickerClasses.filter(name => node.classList.contains(name));
        const roles = [...roleAttributes, 'role'].map(name => node.getAttribute(name)).filter(role => knownRoles.has(role));
        if (!hierarchy.length || attributes.length || classes.length || node.matches('main, article, iframe')) {
          hierarchy.push({
            tag: pickerTags.has(node.localName) ? node.localName : 'element',
            attributes,
            classes,
            roles: [...new Set(roles)],
          });
        }
      }
      if (hierarchy.length === 16) break;
    }
    pickedAnswer = {status: 'captured', ...details, hierarchy};
  }

  function report() {
    finished = true;
    return {
      phases,
      deliveries,
      ...(pickedAnswer ? {picked_answer: pickedAnswer} : {}),
      mutations: Object.fromEntries(Object.entries(changes).map(([type, counts]) => [
        type,
        [...counts].sort((first, second) => second[1].count - first[1].count).slice(0, 10),
      ])),
    };
  }

  return {
    active, sample, recordChanges, delivery, report, pickAnswer,
    waitForAnswerPick: () => { pickedAnswer = {status: 'awaiting_click'}; },
  };
};
