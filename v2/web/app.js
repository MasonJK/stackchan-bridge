import {BehaviorRenderer} from './behavior.js?v=2.5-motion';
import {attachCameraControls} from './camera-view.js?v=2.4-b2';
import {Conversation} from './conversation.js?v=2.4-c.1';
import {attachEmotionControls} from './emotion-view.js?v=2.4-b2';
import {Interaction} from './interaction.js';
import {attachBenchmark} from './jev-benchmark.js';
import {attachJevControls} from './jev-view.js';
import {LocalKoreanSpeech} from './local-korean-speech.js';
import {attachMotionPreview} from './motion-preview.js?v=2.5-motion';
import {attachOpenAIDiagnostics} from './openai-diagnostics.js';
import {attachPersonaCheck} from './persona-view.js?v=2.4-c.1';
import {RecognitionOptions} from './recognition-options.js';
import {BrowserSpeech} from './speech.js';
import {attachSttSettings} from './stt-settings.js?v=2.7-stt';
import {createTurnSession} from './turn-session.js?v=2.7-stt';
import {VisionInput} from './vision.js';
import {attachVoiceMock} from './voice-mock.js?v=2.7-stt';
import {attachVoiceTiming} from './voice-timing.js?v=2.7-stt';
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
const openaiDiagnostics = attachOpenAIDiagnostics(byId('openai-diagnostics'));
const personaCheck = attachPersonaCheck(byId('persona-check'));
const activity = byId('activity');
const renderer = new BehaviorRenderer(byId('robot'));
attachMotionPreview(byId('motion-preview'), renderer);
const emotionControls = attachEmotionControls(byId('emotion-playground'), renderer, () => jev.manual());
const benchmark = attachBenchmark(byId('jev-panel'), renderer, () => interaction.busy,
  (kind, behavior) => jev.replayed(kind, behavior), result => jev.showBenchmark(result), () => jev.stop());
const jev = attachJevControls(byId('jev-panel'), renderer, emotionControls,
  () => interaction.busy || renderer.replaying, benchmark.record);
const vision = new VisionInput(
  byId('camera-video'), byId('vision-ask'), byId('vision-auto'), byId('vision-status'), byId('send'),
);
attachCameraControls(renderer, active => vision.setCameraActive(active), visible => jev.face(visible));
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
  INTERRUPTED: '말을 끊고 듣는 중',
  ERROR: '다시 시도할 수 있어요',
};

let playback = null;
let hasHistory = false;
let speechBackend = 'local';

const interaction = new Interaction((state, error) => {
  byId('state').textContent = state;
  activity.textContent = activities[state];
  renderer.show(state);
  jev.state(state);
  if (state === 'GENERATING' || state === 'LISTENING') benchmark.close();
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
      if (entry.interrupted) item.classList.add('interrupted');
      const label = document.createElement('p');
      label.className = 'message-label';
      label.textContent = entry.role === 'assistant' ? (entry.interrupted ? '스택찬 · 말이 끊김' : '스택찬') : '나';
      const bubble = document.createElement('p');
      bubble.className = 'bubble';
      bubble.textContent = entry.content;
      item.append(label, bubble);
      return item;
    }));
  }
  if (change === 'reply' || change === 'interrupt') announcer.textContent = entries.at(-1).content;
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
  const koreanStatus = byId('local-korean-status');
  koreanStatus.hidden = !local;
  koreanStatus.textContent = speechBackend === 'remote'
    ? '다른 PC의 Whisper로 한국어를 받아쓰는 중'
    : 'PC에서 한국어 받아쓰기 사용 중';
  updateControls();
}

function updateControls() {
  const canTalk = useKoreanSpeech() || speech.canListen;
  const openMic = turn.holding || turn.state.phase === 'listening' || turn.state.phase === 'interrupted';
  const bargeable = ['SPEAKING', 'GENERATING', 'INTERRUPTED'].includes(interaction.state);
  mic.disabled = !canTalk || (interaction.busy && !openMic && !bargeable);
  mic.setAttribute('aria-pressed', String(interaction.state === 'LISTENING' || interaction.state === 'INTERRUPTED'));
  input.readOnly = (turn.state.phase === 'listening' || turn.state.phase === 'interrupted') && !turn.mocked;
  byId('send').disabled = interaction.busy || !input.value.trim();
  byId('stop').disabled = !interaction.busy;
  byId('clear').disabled = !hasHistory && !interaction.busy && !input.value;
  voiceSelect.disabled = interaction.busy || !speech.canSpeak;
  voiceLanguage.disabled = voiceSelect.disabled;
  voicePreview.disabled = voiceSelect.disabled;
  vision.update(interaction.busy);
}

const voiceTiming = attachVoiceTiming(byId('voice-timing'));
attachSttSettings(byId('stt-settings'), config => {
  speechBackend = config.backend === 'remote' ? 'remote' : 'local';
  updateMicrophoneOptions();
});
const turn = createTurnSession({
  interaction, conversation, speech, koreanSpeech, recognitionOptions, vision, jev, voicePicker,
  openaiDiagnostics, input, autoSend, tts, language, activity, useKorean: useKoreanSpeech,
  updateControls, now: () => performance.now(), timing: voiceTiming,
});

function userStop(keepDraft = true) {
  playback = null;
  turn.stop(keepDraft);
  if (interaction.busy) {
    jev.stop();
    interaction.interrupt();
  }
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

byId('composer').addEventListener('submit', event => {
  event.preventDefault();
  turn.submitText(input.value);
});
input.addEventListener('input', updateControls);
input.addEventListener('keydown', event => {
  // IME confirmation also uses Enter while composing Korean and other languages.
  if (event.key !== 'Enter' || event.shiftKey || event.isComposing || event.keyCode === 229) return;
  event.preventDefault();
  turn.submitText(input.value);
});

let pushPointer = null;
mic.addEventListener('pointerdown', event => {
  if (event.button !== 0 || turn.holding || mic.disabled) return;
  pushPointer = event.pointerId;
  mic.setPointerCapture(pushPointer);
  turn.press();
});
for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) {
  mic.addEventListener(type, event => {
    if (event.pointerId !== pushPointer) return;
    pushPointer = null;
    turn.release();
  });
}
mic.addEventListener('keydown', event => {
  if (event.key !== ' ' && event.key !== 'Enter') return;
  event.preventDefault();
  if (!event.repeat) turn.press();
});
mic.addEventListener('keyup', event => {
  if (event.key !== ' ' && event.key !== 'Enter') return;
  event.preventDefault();
  turn.release();
});
mic.addEventListener('blur', () => {
  if (pushPointer === null && turn.holding) turn.release();
});
mic.addEventListener('click', event => {
  if (event.detail !== 0) return;
  if (turn.holding) turn.release();
  else turn.press();
});

byId('stop').addEventListener('click', () => userStop());
byId('clear').addEventListener('click', () => {
  userStop(false);
  vision.disarm();
  turn.clear();
  input.value = '';
  renderer.setEmotion({emotion: 'neutral'});
  input.focus();
});
tts.addEventListener('change', () => {
  if (!tts.checked && (playback || turn.state.tts !== 'off')) userStop();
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
window.addEventListener('pagehide', () => {
  userStop(false);
  openaiDiagnostics.close();
  personaCheck.close();
  jev.close();
  benchmark.close();
});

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
    const {mode, model, jev: availability} = await response.json();
    vision.setMode(mode);
    jev.setAvailability(availability);
    benchmark.update();
    if (mode === 'mock') {
      indicator.textContent = '모의 모델';
      attachVoiceMock(byId('voice-mock'), turn, true);
      window.stackchanTurn = {
        dispatch: event => turn.dispatch(event),
        get state() { return turn.state; },
        get trace() { return turn.trace; },
        get maxUtterances() { return turn.maxUtterances; },
        get utterances() { return turn.utterances; },
        get simulate() { return turn.simulate; },
        set simulate(value) { turn.simulate = value; },
        play: text => import('./voice-mock.js?v=2.7-stt').then(mod => mod.playInterruption(turn, text)),
      };
    }
    else if (mode === 'missing_key') indicator.textContent = `${model} · API 키 필요`;
    else indicator.textContent = model;
  } catch {
    indicator.textContent = '서버 연결 확인 필요';
  }
}
void showModel();
