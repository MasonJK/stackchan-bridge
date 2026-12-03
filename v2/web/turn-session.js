import {heardReply, step, initialTurn} from './turn.js?v=2.6-turn';

// Applies the pure turn machine to the existing speech and reply calls.
// Mock events set `mock` and never open a microphone or store audio.
export function createTurnSession(deps) {
  const {
    interaction, conversation, speech, koreanSpeech, recognitionOptions, vision, jev, voicePicker,
    openaiDiagnostics, input, autoSend, tts, language, activity, useKorean, updateControls, now, timing,
  } = deps;

  let state = initialTurn(0);
  let operation = null;
  let handle = null;
  let holding = false;
  let mocked = false;
  let simulate = false;
  let timer = null;
  let utterances = 0;
  let maxUtterances = 0;
  let plannedText = '';
  const trace = [];

  function clock() {
    return Math.trunc(now());
  }

  function remember() {
    trace.push(state.phase);
    if (trace.length > 48) trace.shift();
  }

  function observe(event, before, at) {
    if (!timing) return;
    if (event.type === 'listen') timing.apply({type: 'listen', at});
    if ((event.type === 'speech_end' || event.type === 'release') && (before === 'listening' || before === 'interrupted')) {
      timing.apply({type: 'speech_end', at});
    }
    if (event.type === 'final' && (before === 'listening' || before === 'interrupted')) {
      timing.apply({type: 'transcript', at, text: event.text || '', inferenceMs: event.inferenceMs});
    } else if (event.type === 'final' && event.autoSend && (before === 'speaking' || before === 'thinking')) {
      timing.apply({type: 'listen', at});
      timing.apply({type: 'transcript', at, text: event.text || '', inferenceMs: event.inferenceMs});
    }
    if (event.type === 'tts_start') timing.apply({type: 'speech_start', at});
    if (event.type === 'reply' && event.voice === false) timing.apply({type: 'speech_skipped', at});
    if (event.type === 'stop' || event.type === 'clear') timing.apply({type: 'drop', at});
  }

  function dispatch(event) {
    if (Object.hasOwn(event, 'mock')) mocked = Boolean(event.mock);
    const before = state.phase;
    const at = now();
    const result = step(state, event, clock());
    state = result.state;
    observe(event, before, at);
    for (const effect of result.effects) apply(effect);
    reflect();
    arm();
    remember();
    return result;
  }

  function reflect() {
    const error = state.phase === 'error' ? state.error : '';
    if (interaction.state !== state.ui) interaction.show(state.ui, error);
    else if (state.phase === 'error') interaction.show('ERROR', error);
    if (state.note) activity.textContent = state.note;
    updateControls();
  }

  function arm() {
    clearTimeout(timer);
    timer = null;
    if (!mocked || state.deadline == null) return;
    const delay = Math.max(0, state.deadline - clock());
    timer = setTimeout(() => dispatch({type: 'tick', mock: true}), delay);
  }

  function apply(effect) {
    switch (effect.type) {
      case 'cut':
        jev.stop();
        utterances = 0;
        operation = interaction.cut(effect.ui || 'INTERRUPTED');
        break;
      case 'halt':
        jev.stop();
        utterances = 0;
        handle = null;
        holding = false;
        interaction.interrupt();
        operation = null;
        break;
      case 'fail': {
        timing?.apply({type: 'fail', at: now()});
        jev.stop();
        const current = operation;
        operation = null;
        holding = false;
        handle = null;
        utterances = 0;
        if (interaction.isCurrent(current)) interaction.fail(current, effect.message);
        else interaction.show('ERROR', effect.message);
        current?.abort();
        break;
      }
      case 'end_listen':
        if (interaction.isCurrent(operation)) interaction.finish(operation);
        operation = null;
        holding = false;
        handle = null;
        break;
      case 'finish':
        if (interaction.isCurrent(operation)) interaction.finish(operation);
        operation = null;
        holding = false;
        handle = null;
        utterances = 0;
        jev.finished();
        break;
      case 'listen':
        if (!interaction.busy) operation = interaction.begin(state.ui);
        else if (!interaction.isCurrent(operation)) {
          interaction.interrupt();
          operation = interaction.begin(state.ui);
        }
        if (!mocked) startRecognizer(operation);
        break;
      case 'retry_listen':
        if (!mocked && operation) startRecognizer(operation);
        break;
      case 'await_transcript':
        handle?.finish?.();
        break;
      case 'stop_listen':
        handle = null;
        holding = false;
        break;
      case 'fill_draft':
      case 'restore_draft':
        input.value = effect.text ?? '';
        updateControls();
        break;
      case 'submit':
        if (!interaction.isCurrent(operation)) operation = interaction.begin('GENERATING');
        else if (interaction.state !== 'GENERATING') interaction.move(operation, 'GENERATING');
        void runSubmit(effect);
        break;
      case 'speak':
        utterances += 1;
        maxUtterances = Math.max(maxUtterances, utterances);
        if (simulate) startSimulated(effect);
        else void runSpeak(effect);
        break;
      case 'mark_partial':
        conversation.confirmReply();
        conversation.markPartial(effect);
        break;
      case 'drop_unheard':
      case 'discard_reply':
        if (conversation.claimOpenReply()) {
          conversation.markPartial(heardReply(plannedText, 0, false));
        }
        break;
      case 'commit_reply':
        conversation.confirmReply();
        plannedText = effect.text;
        break;
      case 'clear':
        conversation.clear();
        break;
      case 'status':
        activity.textContent = effect.text;
        break;
      default:
        break;
    }
  }

  function startRecognizer(current) {
    if (!current || mocked) return;
    const local = useKorean();
    if (local) activity.textContent = '마이크를 여는 중';
    const recognizer = local ? koreanSpeech : speech;
    const {finish, result} = recognizer.listen({
      language: language.value,
      processLocally: recognitionOptions.processLocally,
      signal: current.signal,
      onListening: () => {
        if (interaction.isCurrent(current)) activity.textContent = '마이크 입력을 듣는 중';
      },
      onTranscribing: () => {
        if (!interaction.isCurrent(current)) return;
        dispatch({type: 'speech_end', userTurn: true, mock: false});
      },
      onTranscript: text => {
        if (!interaction.isCurrent(current)) return;
        dispatch({type: 'partial', text, userTurn: true, level: 1, mock: false});
      },
    });
    handle = {finish};
    result.then(transcript => {
      if (!interaction.isCurrent(current)) return;
      dispatch({
        type: 'final', text: transcript, userTurn: true, level: 1, mock: false,
        autoSend: autoSend.checked, voice: tts.checked && speech.canSpeak,
        inferenceMs: recognizer.lastInferenceMs,
      });
    }).catch(error => {
      if (!interaction.isCurrent(current) || error?.name === 'AbortError') return;
      dispatch({
        type: 'recognition_error', code: error.code || '', message: error.message || '', mock: false,
      });
    });
  }

  async function runSubmit(effect) {
    const current = operation;
    if (!current) return;
    const content = effect.text;
    input.value = '';
    updateControls();
    const started = now();
    const history = conversation.recentHistory?.() ?? [];
    try {
      let image;
      if (vision.wantsFrame()) {
        activity.textContent = '카메라 사진을 붙이는 중';
        image = await vision.takeFrame(current.signal);
        activity.textContent = '사진과 함께 답변을 만드는 중';
      }
      current.signal.throwIfAborted();
      timing?.apply({type: 'reply_start', at: now()});
      const result = await conversation.send(content, current.signal, image);
      if (interaction.isCurrent(current)) timing?.apply({type: 'reply_end', at: now()});
      const reply = typeof result === 'string' ? {text: result} : result;
      if (!interaction.isCurrent(current)) {
        if (conversation.claimOpenReply()) conversation.markPartial(heardReply(reply.text, 0, false));
        return;
      }
      plannedText = reply.text;
      const decision = jev.reply(reply, {
        history, userMessage: content.slice(0, 1200), assistantReply: String(reply.text).slice(0, 1200),
      }, current.signal, started);
      if (decision) await decision;
      if (!interaction.isCurrent(current)) {
        if (conversation.claimOpenReply()) conversation.markPartial(heardReply(plannedText, 0, false));
        return;
      }
      dispatch({
        type: 'reply', text: reply.text, turn: effect.turn,
        voice: Boolean(effect.voice) && (speech.canSpeak || simulate), mock: mocked,
      });
    } catch (error) {
      if (!interaction.isCurrent(current) || error?.name === 'AbortError') return;
      openaiDiagnostics.show(error.diagnostic);
      dispatch({
        type: 'reply_error', turn: effect.turn, mock: mocked,
        message: error.message || '대화를 계속할 수 없어요. 다시 시도해 주세요.',
      });
    }
  }

  async function runSpeak(effect) {
    const current = operation;
    if (!current) return;
    const pronunciation = voicePicker.forReply(effect.text);
    activity.textContent = '음성 재생 준비 중';
    try {
      await speech.speak(effect.text, {
        ...pronunciation,
        signal: current.signal,
        onStart: () => {
          if (!interaction.isCurrent(current)) return;
          voicePicker.showPlayback(pronunciation.voice);
          dispatch({type: 'tts_start', turn: effect.turn, mock: false});
        },
        onBoundary: index => {
          if (!interaction.isCurrent(current)) return;
          dispatch({type: 'tts_boundary', charIndex: index, turn: effect.turn, mock: false});
        },
      });
      if (interaction.isCurrent(current)) dispatch({type: 'tts_end', turn: effect.turn, mock: false});
    } catch (error) {
      if (!interaction.isCurrent(current) || error?.name === 'AbortError') return;
      dispatch({type: 'tts_error', turn: effect.turn, message: error.message || '', mock: false});
    }
  }

  function startSimulated(effect) {
    const current = operation;
    if (!current) return;
    let chars = 0;
    const text = effect.text;
    const chunk = Math.max(1, Math.ceil(text.length / 16));
    const tick = setInterval(() => {
      if (current.signal.aborted || !interaction.isCurrent(current)) {
        clearInterval(tick);
        return;
      }
      if (chars === 0) {
        chars = Math.min(text.length, chunk);
        dispatch({type: 'tts_start', turn: effect.turn, mock: true});
        dispatch({type: 'tts_boundary', charIndex: chars, turn: effect.turn, mock: true});
        return;
      }
      chars = Math.min(text.length, chars + chunk);
      dispatch({type: 'tts_boundary', charIndex: chars, turn: effect.turn, mock: true});
      if (chars >= text.length) {
        clearInterval(tick);
        dispatch({type: 'tts_end', turn: effect.turn, mock: true});
      }
    }, 140);
    current.signal.addEventListener('abort', () => {
      clearInterval(tick);
      window.speechSynthesis?.cancel?.();
    }, {once: true});
  }

  return {
    dispatch,
    get state() { return state; },
    get holding() { return holding; },
    get mocked() { return mocked; },
    get simulate() { return simulate; },
    set simulate(value) { simulate = Boolean(value); },
    get utterances() { return utterances; },
    get maxUtterances() { return maxUtterances; },
    get trace() { return trace.slice(); },
    press() {
      if (holding && (state.phase === 'listening' || state.phase === 'interrupted')) return;
      holding = true;
      dispatch({
        type: 'listen', userTurn: true, level: 1, mock: false,
        baseDraft: input.value, autoSend: autoSend.checked, voice: tts.checked && speech.canSpeak,
      });
    },
    release() {
      holding = false;
      dispatch({type: 'release', mock: false});
    },
    submitText(text) {
      dispatch({type: 'submit', text, voice: tts.checked && speech.canSpeak, mock: false});
    },
    stop(keepDraft = true) {
      holding = false;
      dispatch({type: 'stop', keepDraft, mock: mocked});
    },
    clear() {
      holding = false;
      dispatch({type: 'clear', mock: mocked});
    },
  };
}
