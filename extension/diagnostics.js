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

  function report() {
    finished = true;
    return {
      phases,
      deliveries,
      mutations: Object.fromEntries(Object.entries(changes).map(([type, counts]) => [
        type,
        [...counts].sort((first, second) => second[1].count - first[1].count).slice(0, 10),
      ])),
    };
  }

  return {active, sample, recordChanges, delivery, report};
};
