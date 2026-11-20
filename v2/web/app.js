import {BehaviorRenderer} from './behavior.js';
import {attachCameraControls} from './camera-view.js';
import {Conversation} from './conversation.js';
import {Interaction} from './interaction.js';
import {LocalKoreanSpeech} from './local-korean-speech.js';
import {RecognitionOptions} from './recognition-options.js';
import {BrowserSpeech} from './speech.js';
import {VisionInput} from './vision.js';
import {VoicePicker} from './voice-picker.js';

const byId = id => document.getElementById(id);
const input = byId('input');
const mic = byId('mic');
const tts = byId('tts');
const autoSend = byId('auto-send');
const language = byId('language');
const messages = byId('messages');
const welcome = byId('welcome');
const announcer = byId('announcer');
const errorBox = byId('error');
const activity = byId('activity');
const renderer = new BehaviorRenderer(byId('robot'));
const vision = new VisionInput(
  byId('camera-video'), byId('vision-ask'), byId('vision-auto'), byId('vision-status'), byId('send'),
);
attachCameraControls(renderer, active => vision.setCameraActive(active));
const speech = new BrowserSpeech();
const koreanSpeech = new LocalKoreanSpeech();
const recognitionOptions = new RecognitionOptions(
  speech, language, byId('recognition-options'), byId('recognition-status'), byId('recognition-mode'),
);
const voiceSelect = byId('voice');
const voiceLanguage = byId('voice-language');
const voicePreview = byId('voice-preview');
const voicePicker = new VoicePicker(speech, voiceSelect, voiceLanguage, byId('current-voice'));
const activities = {
  IDLE: '대화 대기 중',
  LISTENING: '마이크 입력을 듣는 중',
  TRANSCRIBING: '말한 내용을 글로 바꾸는 중',
  GENERATING: '답변을 만드는 중',
  SPEAKING: '음성을 재생하는 중',
  ERROR: '다시 시도할 수 있어요',
};

let microphone = null;
let playback = null;
let pendingDraft = null;
let draftFromVoice = false;
let hasHistory = false;

const interaction = new Interaction((state, error) => {
  byId('state').textContent = state;
  activity.textContent = activities[state];
  renderer.show(state);
  errorBox.textContent = error;
  errorBox.hidden = !error;
  updateControls();
});

const conversation = new Conversation((entries, change) => {
  hasHistory = entries.length > 0;
  if (!hasHistory) {
    messages.replaceChildren(welcome);
    announcer.textContent = '';
  } else {
    messages.replaceChildren(...entries.map(entry => {
      const item = document.createElement('article');
      item.className = `message ${entry.role}`;
      const label = document.createElement('p');
      label.className = 'message-label';
      label.textContent = entry.role === 'assistant' ? '스택찬' : '나';
      const bubble = document.createElement('p');
      bubble.className = 'bubble';
      bubble.textContent = entry.content;
      item.append(label, bubble);
      return item;
    }));
  }
  if (change === 'reply') announcer.textContent = entries.at(-1).content;
  messages.scrollTop = messages.scrollHeight;
  updateControls();
});

function useKoreanSpeech() {
  return language.value === 'ko-KR' && koreanSpeech.ready;
}

function updateMicrophoneOptions() {
  const local = useKoreanSpeech();
  const notice = byId('voice-notice');
  const unavailable = [];
  if (!local && !speech.canListen) unavailable.push('이 브라우저에서는 마이크 입력을 사용할 수 없어요. 메시지를 입력해 주세요.');
  if (!speech.canSpeak) unavailable.push('이 브라우저에서는 음성 재생을 사용할 수 없어요.');
  notice.textContent = unavailable.join(' ');
  notice.hidden = unavailable.length === 0;
  autoSend.disabled = !local && !speech.canListen;
  byId('recognition-options').hidden = local || !speech.canListen;
  byId('local-korean-status').hidden = !local;
  updateControls();
}

function updateControls() {
  mic.disabled = !(useKoreanSpeech() || speech.canListen) || (interaction.busy && !microphone);
  mic.setAttribute('aria-pressed', String(interaction.state === 'LISTENING'));
  input.readOnly = Boolean(microphone);
  byId('send').disabled = interaction.busy || !input.value.trim();
  byId('stop').disabled = !interaction.busy;
  byId('clear').disabled = !hasHistory && !interaction.busy && !input.value;
  voiceSelect.disabled = interaction.busy || !speech.canSpeak;
  voiceLanguage.disabled = voiceSelect.disabled;
  voicePreview.disabled = voiceSelect.disabled;
  vision.update(interaction.busy, draftFromVoice && Boolean(input.value.trim()));
}

function restoreDraft(draft) {
  if (!input.value.trim()) {
    input.value = draft.text;
    draftFromVoice = draft.fromVoice;
  }
}

function interrupt(keepDraft = true) {
  const capture = microphone;
  const draft = pendingDraft;
  microphone = null;
  playback = null;
  pendingDraft = null;
  interaction.interrupt();
  if (keepDraft && capture) {
    input.value = capture.draft;
    draftFromVoice = capture.fromVoice;
  }
  if (keepDraft && draft) restoreDraft(draft);
  updateControls();
}

async function play(text, operation, pronunciation) {
  playback = operation;
  activity.textContent = '음성 재생 준비 중';
  try {
    await speech.speak(text, {
      ...pronunciation,
      signal: operation.signal,
      onStart: () => {
        if (!interaction.isCurrent(operation)) return;
        voicePicker.showPlayback(pronunciation.voice);
        interaction.move(operation, 'SPEAKING');
      },
    });
  } finally {
    if (playback === operation) playback = null;
  }
}

async function submit(text, voiceOperation = null) {
  const content = text.trim();
  if (!content || (voiceOperation && !interaction.isCurrent(voiceOperation))) return;
  const operation = voiceOperation ?? interaction.begin('GENERATING');
  if (!operation) return;
  if (voiceOperation) interaction.move(operation, 'GENERATING');

  const draft = {text: content, fromVoice: draftFromVoice};
  pendingDraft = draft;
  input.value = '';
  draftFromVoice = false;
  updateControls();
  try {
    let image;
    if (vision.wantsFrame(draft.fromVoice)) {
      activity.textContent = '카메라 사진을 붙이는 중';
      image = await vision.takeFrame(operation.signal);
      activity.textContent = '사진과 함께 답변을 만드는 중';
    }
    operation.signal.throwIfAborted();
    const reply = await conversation.send(content, operation.signal, image);
    if (!interaction.isCurrent(operation)) return;
    pendingDraft = null;
    if (tts.checked && speech.canSpeak) {
      await play(reply, operation, voicePicker.forReply(reply));
    }
    interaction.finish(operation);
  } catch (error) {
    if (!interaction.isCurrent(operation)) return;
    if (pendingDraft === draft) restoreDraft(draft);
    interaction.fail(operation, error.message || '대화를 계속할 수 없어요. 다시 시도해 주세요.');
  } finally {
    if (pendingDraft === draft) pendingDraft = null;
  }
}

function mergeDraft(draft, transcript) {
  return [draft.trimEnd(), transcript].filter(Boolean).join(' ').slice(0, input.maxLength);
}

async function startMicrophone() {
  const local = useKoreanSpeech();
  if (!(local || speech.canListen) || interaction.busy) return;
  const capture = {draft: input.value, transcript: '', fromVoice: draftFromVoice};
  microphone = capture;
  const operation = interaction.begin('LISTENING');
  if (local) activity.textContent = '마이크를 여는 중';
  updateControls();
  try {
    const transcribing = () => interaction.move(operation, 'TRANSCRIBING');
    const recognizer = local ? koreanSpeech : speech;
    const {finish, result} = recognizer.listen({
      language: language.value,
      processLocally: recognitionOptions.processLocally,
      signal: operation.signal,
      onListening: () => {
        if (interaction.isCurrent(operation)) activity.textContent = activities.LISTENING;
      },
      onTranscribing: transcribing,
      onTranscript: text => {
        if (!interaction.isCurrent(operation)) return;
        capture.transcript = text;
        input.value = mergeDraft(capture.draft, text);
      },
    });
    capture.finish = finish;
    const transcript = await result;
    if (!interaction.isCurrent(operation)) return;
    transcribing();
    microphone = null;
    input.value = mergeDraft(capture.draft, transcript);
    draftFromVoice = capture.fromVoice || input.value.trimEnd().length > capture.draft.trimEnd().length;
    if (autoSend.checked && !capture.draft.trim()) {
      await submit(input.value, operation);
    } else {
      interaction.finish(operation);
      input.focus();
    }
  } catch (error) {
    if (!interaction.isCurrent(operation)) return;
    microphone = null;
    input.value = capture.transcript ? mergeDraft(capture.draft, capture.transcript) : capture.draft;
    draftFromVoice = capture.fromVoice;
    const message = error.message || '마이크를 시작하지 못했어요.';
    interaction.fail(operation, capture.transcript ? `${message} 입력창에 남은 문장을 수정해서 보낼 수 있어요.` : message);
    if (capture.transcript) input.focus();
  }
}

byId('composer').addEventListener('submit', event => {
  event.preventDefault();
  void submit(input.value);
});
input.addEventListener('beforeinput', () => {
  if (input.selectionStart === 0 && input.selectionEnd === input.value.length) draftFromVoice = false;
});
input.addEventListener('input', () => {
  if (!input.value.trim()) draftFromVoice = false;
  updateControls();
});
input.addEventListener('keydown', event => {
  // IME confirmation also uses Enter while composing Korean and other languages.
  if (event.key !== 'Enter' || event.shiftKey || event.isComposing || event.keyCode === 229) return;
  event.preventDefault();
  void submit(input.value);
});

let pushPointer = null;
mic.addEventListener('pointerdown', event => {
  if (event.button !== 0 || microphone || mic.disabled) return;
  pushPointer = event.pointerId;
  mic.setPointerCapture(pushPointer);
  void startMicrophone();
});
for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) {
  mic.addEventListener(type, event => {
    if (event.pointerId !== pushPointer) return;
    pushPointer = null;
    microphone?.finish?.();
  });
}
mic.addEventListener('keydown', event => {
  if (event.key !== ' ' && event.key !== 'Enter') return;
  event.preventDefault();
  if (!event.repeat) void startMicrophone();
});
mic.addEventListener('keyup', event => {
  if (event.key !== ' ' && event.key !== 'Enter') return;
  event.preventDefault();
  microphone?.finish?.();
});
mic.addEventListener('blur', () => {
  if (pushPointer === null) microphone?.finish?.();
});
mic.addEventListener('click', event => {
  if (event.detail !== 0) return;
  if (microphone) microphone.finish?.();
  else void startMicrophone();
});

byId('stop').addEventListener('click', () => interrupt());
byId('clear').addEventListener('click', () => {
  interrupt(false);
  vision.disarm();
  input.value = '';
  draftFromVoice = false;
  conversation.clear();
  input.focus();
});
tts.addEventListener('change', () => {
  if (!tts.checked && playback) interrupt();
});
voicePreview.addEventListener('click', async () => {
  const operation = interaction.begin('IDLE');
  if (!operation) return;
  try {
    await play(voicePicker.sample(), operation, voicePicker.forLocale(voiceLanguage.value));
    interaction.finish(operation);
  } catch (error) {
    interaction.fail(operation, error.message || '음성을 미리 듣지 못했어요.');
  }
});
window.addEventListener('pagehide', () => interrupt(false));

if (!speech.canSpeak) {
  tts.checked = false;
  tts.disabled = true;
  byId('voice-picker').hidden = true;
}
language.addEventListener('change', updateMicrophoneOptions);
updateMicrophoneOptions();
void koreanSpeech.check().then(updateMicrophoneOptions);

async function showModel() {
  const indicator = byId('model');
  try {
    const response = await fetch('/api/config');
    if (!response.ok) throw new Error('Config unavailable');
    const {mode, model} = await response.json();
    vision.setMode(mode);
    if (mode === 'mock') indicator.textContent = '모의 모델';
    else if (mode === 'missing_key') indicator.textContent = `${model} · API 키 필요`;
    else indicator.textContent = model;
  } catch {
    indicator.textContent = '서버 연결 확인 필요';
  }
}
void showModel();
