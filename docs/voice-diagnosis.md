# Real-mic voice diagnosis (simulator only)

This note ranks why a spoken Korean turn can feel slow, and why the transcript can be wrong, after the synthetic CPU comparison did not reproduce the recognition errors. It is a reading of branch `cursor/v2-voice-latency-whisper-64d0`. It does not change the simulator.

Nothing in this file is a latency or accuracy measurement from a microphone, a GPU, or OpenAI. The only number counted here is the persona instruction length, from `render_instructions()` on this checkout. The synthetic error rates (base 3.4%, small 6.1%, medium 4.7%, large-v3 5.2%) are quoted from the README and the settings panel. They were not re-run.

Evidence labels:

- **Code.** Read from this checkout, with `file:line`.
- **Inferred.** Follows from that code plus library or browser documentation. Not executed here.
- **Unverified.** Needs the Windows PC, the real microphone, Chrome, or the GPU.

## What the synthetic comparison did not cover

The settings panel and README state that those four rates are synthetic Korean speech on CPU, not a live microphone and not the RTX 3060. They also state that fixed language, the initial prompt, beam size, and VAD were not part of that comparison (`v2/README.md:90-92`, `v2/web/index.html:307`). This checkout has no script that opens a microphone or posts a `MediaRecorder` blob into `KoreanSpeech`. The live path below is therefore a different input than the comparison that scored 3.4% on `base`.

## How one spoken turn actually runs

Default Korean path, when local Whisper is ready:

1. **Press.** `pointerdown` calls `turn.press()` (`v2/web/app.js:193-198`). That asks for the microphone only after the press (`v2/web/local-korean-speech.js:105`). There is no open stream beforehand and no pre-roll buffer.
2. **Hold.** `MediaRecorder.start()` is called with no timeslice, so the browser keeps one recording until stop (`v2/web/local-korean-speech.js:111-117`). The button must stay down. `pointerup`, `pointercancel`, `lostpointercapture`, and blur all release it (`v2/web/app.js:200-218`).
3. **Release.** The release is the end-of-speech mark for the timing panel (`v2/web/turn-session.js:35-37`, `v2/web/turn.js:225-229`). There is no energy-based silence timer on this path. The mock-only `silence` event is not used (`v2/web/turn.js:397-401`, `v2/web/voice-mock.js`).
4. **Upload.** The whole blob is posted to `POST /api/speech/transcribe` (`v2/web/local-korean-speech.js:63-71`). The server decodes it, resamples to 16 kHz mono, and runs faster-whisper (`v2/local_stt.py:136-163`, `v2/local_stt.py:192-199`).
5. **Reply, only if auto-send is on and the draft was empty.** Otherwise the text sits in the box until Send (`v2/web/turn.js:251-261`, `v2/web/index.html:298`). Auto-send is off by default.
6. **Optional camera JPEG, then `/api/reply`, then speech.** The snapshot is taken before the reply timer starts (`v2/web/turn-session.js:226-234`). The OpenAI call returns the full reply before `speechSynthesis.speak` (`v2/web/turn-session.js:234-253`, `v2/web/turn-session.js:264-276`). Nothing in that chain is streamed.

Chrome Web Speech is a different engine. It is used only when `useKoreanSpeech()` is false (`v2/web/app.js:104-106`, `v2/web/turn-session.js:180-187`).

## How to read 말 한 번의 시간

The panel keeps five turns in tab memory and stores no audio (`v2/web/voice-timing.js:1-3`, `v2/web/index.html:347-350`).

| Row | Field | What it includes | What it does not include |
| --- | --- | --- | --- |
| 말 끝 → 받아쓰기 | `sttMs` | From the first of button release or Chrome `speech_end`, until the final transcript (`v2/web/voice-timing.js:29-41`, `v2/web/turn-session.js:35-39`) | Time spent talking, and time waiting for the mic to open |
| 서버 처리 | `inferenceMs` | Server time around decode + model load + Whisper, or the remote forward. Shown only when the JSON has `inferenceMs` (`v2/app.py:373-382`, `v2/web/voice-timing.js:104-106`) | Upload, `MediaRecorder` flush, and the browser receiving the JSON. It is already inside 말 끝 → 받아쓰기 |
| 입력 대기 | `waitMs` | Transcript until `/api/reply` is started. Shown only when it is at least 50 ms (`v2/web/voice-timing.js:45-49`, `v2/web/voice-timing.js:101-103`) | Hidden when the gap is under 50 ms, but that gap is still inside 합계 |
| `/api/reply` | `replyMs` | The browser wait for `POST /api/reply`, including server retries that still return 200 (`v2/web/turn-session.js:233-235`) | Camera capture (that is 입력 대기) and JEV / TTS (that is the next row) |
| 답 수신 → 음성 시작 | `outputMs` | From the reply JSON arriving until `speechSynthesis` fires `onstart` (`v2/web/voice-timing.js:57-61`, `v2/web/speech.js:211-215`) | The time spent speaking the sentence |
| 합계 · 말 끝 → 음성 시작 | `totalMs` | `speech start − speech end` (`v2/web/voice-timing.js:62`) | Not the arithmetic sum of the visible rows. 서버 처리 is nested. A hidden 입력 대기 is still inside the total (`v2/README.md:133`) |

Two checks that identify the engine:

- **PC에서 한국어 받아쓰기 사용 중** (or the remote-PC variant) means this tab will post audio to the V2 server (`v2/web/app.js:118-122`). The timing row should then contain **서버 처리**.
- If that line is hidden, Korean is using Chrome (`SpeechRecognition` / `webkitSpeechRecognition`). **서버 처리** is absent because `BrowserSpeech` has no `lastInferenceMs` (`v2/web/turn-session.js:207`, `v2/web/speech.js`). Changing the Whisper model does nothing on that path.

Mock mode prints 받아쓰기 as 0 ms because the script delivers the sentence at the same moment speech ends (`v2/web/voice-timing.js:35-38`). That 0 ms is not a microphone measurement.

## Ranked candidates

Rank is for the reported pair of symptoms: the reply feels slow, and Korean from the real mic is often wrong, while synthetic files were not. Confirm the engine first. After that, split the timing row before changing a model.

### 1. The live turn may not be the Whisper that scored 3.4%

**Code.** Local Whisper is selected only when the mic language is `ko-KR` and `GET /api/speech/status` returned `korean_ready: true` at page load (`v2/web/app.js:104-106`, `v2/web/app.js:263`, `v2/web/local-korean-speech.js:13-15`, `v2/app.py:326-328`). `korean_ready` is true when faster-whisper is installed, the model files are already on disk, and the backend is local, or when the backend is a configured remote transcriber (`v2/speech_runtime.py:16-23`, `v2/local_stt.py:50-61`). The recognition-options panel is hidden while that local path is active (`v2/web/app.js:117`), so there is no button that switches Korean from Whisper to Chrome.

Chrome's recognizer, when it is the one running, sets `lang` from the mic dropdown (default `ko-KR`), `continuous = false`, `interimResults = true`, and `processLocally = true` only if Chrome reports an on-device pack and the user has not switched back to the default recognizer (`v2/web/index.html:291-296`, `v2/web/speech.js:72-78`, `v2/web/recognition-options.js:33-36`). Interim text only fills the draft. The turn submits the final result (`v2/web/speech.js:143-153`, `v2/web/turn.js:209-216`).

**Inferred.** Chrome cloud or on-device Korean recognition is a different error profile from faster-whisper on clean files. If the status line is hidden, the synthetic numbers do not describe the session that felt wrong.

**Unverified.** Which line was on screen during the slow session.

### 2. The microphone audio is processed and re-encoded before Whisper sees it

**Code.** The only audio constraint is `{audio: {channelCount: 1}}` (`v2/web/local-korean-speech.js:105`). The call does not set `echoCancellation`, `noiseSuppression`, `autoGainControl`, or `sampleRate`. The recorder asks for `audio/webm;codecs=opus`, then `audio/ogg;codecs=opus`, then `audio/mp4`, at `audioBitsPerSecond: 32_000`, and `start()` is given no timeslice (`v2/web/local-korean-speech.js:1`, `v2/web/local-korean-speech.js:111-117`). The server accepts `audio/webm`, `audio/ogg`, or `audio/mp4`, rejects anything over 2 MB, and resamples every clip to 16 kHz mono s16 with PyAV before dividing by 32768 (`v2/local_stt.py:15-18`, `v2/local_stt.py:136-163`). A clip longer than 25 seconds at 16 kHz is rejected (`v2/local_stt.py:147-149`). The browser stops the recorder at 20 seconds (`v2/web/local-korean-speech.js:2`, `v2/web/local-korean-speech.js:119`).

**Inferred.** Omitted processing flags are left to Chrome. Chrome's usual defaults turn echo cancellation, noise suppression, and automatic gain on, and the capture rate is often 48 kHz. `getSettings()` is how that is read (`MediaStreamTrack.getSettings` reports platform defaults for properties the page did not set). This repository never calls `getSettings()`, so the defaults are not pinned here. 32 kbps Opus is a requested bitrate; a browser may ignore it. A clean synthetic file that never passed through `getUserMedia` and Opus would not show this damage. The published comparison also did not use the production beam, VAD, prompt, or language flag (`v2/README.md:90`).

**Unverified.** The actual `getSettings()` values, the MIME type Chrome picked, and whether 32 kbps was honored. The procedure below prints the settings once and does not save audio. There is no settings control for these constraints. Comparing them one at a time needs a later code change. This note does not add that control.

### 3. Push-to-talk cuts the start and the end of the utterance

**Code.** Audio starts only after `getUserMedia` resolves and `recorder.start()` runs (`v2/web/local-korean-speech.js:105-120`). Speech during "마이크를 여는 중" is not in the blob. If the button is released before the recorder exists, the turn errors instead of sending a short clip (`v2/web/local-korean-speech.js:84-88`). On release, `recorder.stop()` runs immediately, with no appended tail of silence (`v2/web/local-korean-speech.js:84-96`). The same release paths fire on pointer cancel and blur (`v2/web/app.js:200-218`).

**Inferred.** `MediaRecorder` often drops a short region at the start (encoder delay) and can truncate the last frame on `stop()` when `start()` had no timeslice. Synthetic files are complete utterances, so they would not show a clipped particle at either end. This is a known class of recorder behavior, not a measurement from this checkout.

**Unverified.** Whether the wrong words are specifically the first or last syllable. The timing panel cannot show this. Compare the transcript with what was said, and note whether speech started before the status changed to "마이크 입력을 듣는 중".

### 4. Whisper VAD and the temperature ladder run on that mic audio, and they were not in the synthetic comparison

**Code.** Every local transcription passes `language="ko"` when the language is fixed (the default), `beam_size` from settings (default 3), `vad_filter` from settings (default true), and `condition_on_previous_text=False`. An initial prompt is sent only when the box is non-empty (`v2/stt_config.py:56-64`, `v2/stt_config.py:72-94`, `v2/local_stt.py:113-122`). The call does not pass `vad_parameters`, `temperature`, `no_speech_threshold`, or `compression_ratio_threshold`.

**Inferred.** Current faster-whisper `WhisperModel.transcribe` defaults, from upstream master as fetched for this note, are a temperature list `[0.0, 0.2, 0.4, 0.6, 0.8, 1.0]`, `compression_ratio_threshold=2.4`, `no_speech_threshold=0.6`, and `vad_filter=False` unless the caller sets it. This server does set `vad_filter`. When `vad_parameters` is omitted, that library builds `VadOptions()`. On the same upstream file those defaults are `threshold=0.5`, `min_speech_duration_ms=0`, `min_silence_duration_ms=2000`, `speech_pad_ms=400`. The 2000 ms figure splits long audio inside an already recorded clip. It is not the button-release timer. The user's installed wheel was not imported here (faster-whisper is not installed in this analysis environment), so the wheel may differ.

Noisy or noise-suppressed mic audio is the kind of input that fails the first temperature and gets resampled at a higher one, which both adds time inside **서버 처리** and can substitute words. Clean synthetic speech often stays at temperature 0. VAD can also drop quiet regions before the decoder runs. The README states that VAD was not part of the synthetic comparison (`v2/README.md:90`).

**Unverified.** Whether turning VAD off, or leaving it on, changes the transcript of the same sentence. That is a one-variable check in the procedure. Do not treat a larger model as the fix: on the synthetic set, `base` had the lowest error, and a larger model was not established as more accurate (`v2/README.md:92`).

### 5. CPU Whisper, loaded on the first request, with at most four threads

**Code.** Defaults are model `base`, device `cpu`, compute `int8` (`v2/stt_config.py:56-60`, `v2/stt_config.py:86-90`). CPU loads set `cpu_threads` to `min(4, cpu_count())` (`v2/local_stt.py:102-110`). CUDA does not fall back to CPU (`v2/local_stt.py:175-189`, `v2/stt_config.py:29-33`).

The process that serves the page does not call `prepare()` at startup. `installed_korean_speech` only checks that the files exist and returns a `KoreanSpeech` whose `model` is `None` (`v2/app.py:161-165`, `v2/local_stt.py:50-61`, `v2/local_stt.py:167-170`). `prepare()` constructs `WhisperModel` on the first `transcribe`, and returns immediately once `self.model` is set (`v2/local_stt.py:172-184`, `v2/local_stt.py:192-195`). `python -m v2.local_stt` loads weights in a separate process and then exits (`v2/local_stt.py:202-216`), so it does not warm the server. Applying settings builds a new `KoreanSpeech` and the next utterance loads again (`v2/app.py:349-352`).

`inferenceMs` wraps that whole thread-pool call, after the body has already been read (`v2/app.py:362-382`). The first **서버 처리** therefore includes weight load. A later turn on the same settings does not.

**Inferred.** On CPU, `base` plus beam 3 plus a cold start is a plausible reason the reply feels slow even when the transcript is fine. A 3060 does nothing until the device setting is `cuda`. The code will not switch by itself.

**Unverified.** The first-versus-second **서버 처리** gap, and any CUDA number. No GPU timing is claimed here.

### 6. The reply waits for a full non-streaming OpenAI response, and auto-send is off

**Code.** `POST /api/reply` uses the Responses API, not a stream. The payload sets `store: false`, `max_output_tokens: 800`, and, for `gpt-6-luna` and the other listed families, `reasoning.effort: "low"` (`v2/providers.py:15-19`, `v2/providers.py:126-155`). The default model is `gpt-6-luna` unless `OPENAI_MODEL` is set (`v2/providers.py:15`, `v2/providers.py:38`). Structured output is on unless `STACKCHAN_STRUCTURED_REPLIES=0` (`v2/providers.py:27`, `v2/providers.py:41`, `v2/replies.py:24-35`). The client posts JSON and waits for the body (`v2/providers.py:199-202`). There is no `stream` field.

The instruction text from `render_instructions()` on this checkout is 2913 characters and 73 lines (`v2/persona.py:58-107`). A summary is appended only after the verbatim window (`v2/memory.py:10-18`, `v2/memory.py:56-59`). The browser sends the last 32 stored messages (16 completed turns) plus the new user message, which is the server maximum of 33, and a summary of older lines capped at 900 characters (`v2/web/conversation.js:1-2`, `v2/web/conversation.js:28-31`, `v2/memory.py:10-12`, `v2/app.py:39`, `v2/app.py:66`).

A camera JPEG is attached only when "카메라로 질문" is armed or "메시지마다 사진 자동 첨부" is on while the camera is running (`v2/web/vision.js:74-75`, `v2/web/index.html:283-284`). Both are off by default. The snapshot is taken before `reply_start`, so its capture time is **입력 대기**, and the image bytes then sit inside `/api/reply` (`v2/web/turn-session.js:226-234`, `v2/providers.py:129-135`).

The per-call budget is 32 seconds, with at most 3 attempts and a per-attempt cap of 28 seconds (`v2/providers.py:177-179`, `v2/providers.py:197`). The HTTP client is created with a 40 second timeout and an 8 second connect timeout (`v2/app.py:157`). The route gives up at 45 seconds (`v2/app.py:36`, `v2/app.py:119-126`).

429 handling, from the same provider the diagnostics use:

- Quota and an unrecognized 429 are returned immediately. They are not retried (`v2/openai_errors.py:10-23`, `v2/openai_errors.py:87-93`, `v2/providers.py:219-221`).
- A confirmed rate limit sleeps inside the same `/api/reply`. The delay is `Retry-After`, otherwise the exhausted rate-limit reset, otherwise `uniform(0.5, 1) * 2 ** (attempt - 1)` (`v2/providers.py:222-229`, `v2/openai_errors.py:130-142`).
- One shared lock holds other OpenAI calls, including the benchmark, across that cooldown (`v2/providers.py:114-115`, `v2/providers.py:184-193`). A failed reply opens **OpenAI 진단** with the category, attempt count, and retry fields (`v2/web/turn-session.js:254-260`, `v2/web/openai-diagnostics.js:61-65`). A successful reply does not add an attempt count to the timing row. **`/api/reply` already includes any sleeps that happened before a later 200.**

**Inferred.** If **입력 대기** is the large number, the user is sitting on the draft (auto-send is off) or the camera snapshot is the wait. If `/api/reply` is the large number, Whisper model size will not explain it. Reasoning effort `low` still spends tokens before the spoken text, and `max_output_tokens: 800` covers the JSON reply plus that reasoning. How much of the 800 is reasoning is not measured.

**Unverified.** The live `/api/reply` milliseconds, and whether a 429 occurred. Do not print `OPENAI_API_KEY` or `v2/.env`.

### 7. Speech starts only after the full reply, and the first voice can be slow

**Code.** `speechSynthesis` is called with `rate = 1` and a 7 second deadline before `onstart` (`v2/web/speech.js:177-183`, `v2/web/speech.js:223`, `v2/web/turn.js:13`). Voice choice is the saved URI for that language, else an exact locale match, else the first voice of the language (`v2/web/speech.js:63-69`, `v2/web/voice-picker.js:41-61`). The picker reads `getVoices()` at startup and on `voiceschanged` (`v2/web/voice-picker.js:37-38`). It does not speak a silent utterance to warm the engine. If the reply text is mostly Latin, the locale switches to `en-US` even when the mic language is Korean (`v2/web/speech.js:17-25`, `v2/web/voice-picker.js:60-61`).

JEV blocks that start only in Active mode. The default control is disabled, and the default mode is Shadow. Shadow starts the decision without being awaited; Active is awaited and its client timeout is 4200 ms (`v2/web/index.html:133-138`, `v2/web/jev-view.js:5`, `v2/web/jev-view.js:227-229`, `v2/web/turn-session.js:242-245`). That wait is inside **답 수신 → 음성 시작**, not inside `/api/reply`.

**Inferred.** A large **답 수신 → 음성 시작** with JEV left off is the browser voice engine, including a first-use load. A second turn after one preview is the comparison. Chrome's first `speak()` is often slower than later ones. That delay was not measured here.

**Unverified.** The user's voice list and the first-versus-second output time.

### 8. The stages are serial where a later change could overlap them

**Code.** For a local Korean turn the order is fixed: open the mic, record until release, flush, upload, transcribe, then (if sending) optionally grab a JPEG, then the full reply, then optionally JEV Active, then `speak`. The turn-machine 8 second transcribe deadline does not run a timer on a real mic. Timers are armed only for mock events (`v2/web/turn-session.js:71-76`, `docs/architecture.md:108`). A late Whisper final is still accepted because `final` is exempt from the deadline check (`v2/web/turn.js:22-24`, `v2/web/turn.js:396`). The live cap for local Whisper is the 30 second client timeout (`v2/web/local-korean-speech.js:3`, `v2/web/local-korean-speech.js:59`). Chrome starts its own 8 second wait when speech ends, audio ends, or the button release asks for a transcript (`v2/web/speech.js:11`, `v2/web/speech.js:122-146`). That wait is inside **말 끝 → 받아쓰기** only after `speech_end` or the button release, whichever the panel recorded first. Silence that Chrome sits through before `onspeechend`, while the button is still down, is not in that number.

**Inferred.** These overlaps are not implemented, and this note does not add them:

- Open the microphone before the press, or keep a short pre-roll, so the start of the sentence is not clipped and the open time is not felt on every press.
- Call `prepare()` at server start so the first **서버 처리** is not a cold load.
- Take the camera frame while Whisper runs, when a photo is requested. Today the frame waits until the transcript exists.
- Start `speechSynthesis` on the first sentence without waiting for JEV Active. Today Active is in front of `speak`.
- Stream the reply into speech. Today both the Responses call and TTS wait for the full text.
- Beam 1 is less work than beam 3. The setting exists. Whether it is accurate enough is unverified.

The browser echo gate is not acoustic echo cancellation. While the robot is speaking, and for 400 ms after a barge-in, recognition events are ignored unless the user is holding the button or a level reaches 0.72 (`v2/web/turn.js:1-7`, `v2/web/turn.js:14-15`, `v2/web/turn.js:79-89`). Chrome does not supply that level, so a live barge-in is the button. Speaker audio can still be inside the recording. That matters for a turn that starts while the robot is talking, not for a quiet first turn.

## What would move the rank

| If the timing row shows this | The higher candidate is | Leave these alone for that turn |
| --- | --- | --- |
| No **서버 처리**, status line hidden | Chrome Web Speech, not Whisper model size | Device, compute, beam, VAD |
| **서버 처리** almost equal to 말 끝 → 받아쓰기, and the first turn is much larger than the second | Cold model load, then CPU threads / beam / device | The OpenAI model |
| **서버 처리** large on every turn, including the second | CPU `base` with beam 3, or VAD plus the temperature ladder on mic audio | TTS voice |
| 말 끝 → 받아쓰기 much larger than **서버 처리** | `MediaRecorder` flush or the upload, not the weight load | A larger Whisper model |
| **입력 대기** large | Auto-send is off, the draft was edited, or a camera frame was taken | Whisper |
| `/api/reply` large, and OpenAI 진단 shows `rate_limit` with `attempts` above 1 | The 429 backoff inside that same request | Whisper and TTS |
| `/api/reply` large, no error | The non-streaming reply: model, reasoning, 800 output tokens, history, optional JPEG | Mic constraints |
| **답 수신 → 음성 시작** large, JEV not Active | `speechSynthesis` start, especially the first utterance | Whisper model size |
| Transcript wrong, **서버 처리** present, synthetic files were fine | Mic processing, Opus, clipping, then VAD. Not "use a larger model" as the first change | `large-v3` until base vs small is filled in on the real mic |

## Procedure on the Windows PC

Do this on the real microphone. Do not save audio, do not copy the recording, and do not print `OPENAI_API_KEY` or the contents of `v2\.env`. Fill the table on the PC. Do not commit the filled table.

The app has no control for echo cancellation, noise suppression, gain, sample rate, or the Opus bitrate. Those stay fixed for every run below. One console check records what Chrome actually applied. It does not store samples.

### Setup

From the repository root, on the branch that contains this note's parent (`cursor/v2-voice-latency-whisper-64d0` or a branch that contains it). Use the existing `v2\.venv`. Leave the API key where it already is.

```powershell
cd <path-to>\stackchan-bridge
git status
.\v2\.venv\Scripts\python.exe -m v2
```

Open Chrome at `http://127.0.0.1:8766`. In the page:

- **마이크 언어** stays **한국어**.
- **음성 재생** stays checked, so 합계 can reach a speech-start time.
- **카메라로 질문** stays off, and **메시지마다 사진 자동 첨부** stays off, except in the one camera row.
- **JEV 사용** stays off. If it is already on, set the mode to Shadow, not Active, except in the one JEV row.
- Open **말 한 번의 시간**. It is the measurement. The four names to copy are **말 끝 → 받아쓰기**, **서버 처리** (if present), **입력 대기** (if present), **/api/reply**, **답 수신 → 음성 시작**, and **합계**.
- Confirm the status line. Write down either `PC에서 한국어 받아쓰기 사용 중` or that the line is hidden. If it is hidden, runs that change Whisper model or device are not testing Whisper. Stop and install the local model with the README commands before those runs. Do not change anything else yet.

Say the same short Korean sentence every time, from the same distance. Give each sentence a private id such as S1. In the table, record whether the transcript matched what was said. Do not write the audio path.

Discard nothing silently. Label the first utterance after a model, device, or settings apply as `cold`. The next two are `warm`. **서버 처리** on `cold` includes weight load. **서버 처리** on `warm` does not (`v2/local_stt.py:172-174`).

After a run that errors, read **OpenAI 진단** if it opened. Copy `category`, `attempts`, and `retryAfterSeconds` or `waitSeconds`. Do not copy a request id into a commit.

### One-time look at the capture format

This is not one of the varied settings. Paste it in the Chrome console while the simulator is open. It uses the same constraint object as the app and then stops the track.

```javascript
const stream = await navigator.mediaDevices.getUserMedia({audio: {channelCount: 1}});
const track = stream.getAudioTracks()[0];
console.log(JSON.stringify({settings: track.getSettings(), constraints: track.getConstraints()}));
console.log(['audio/webm;codecs=opus', 'audio/ogg;codecs=opus', 'audio/mp4'].filter(t => MediaRecorder.isTypeSupported(t)));
track.stop();
```

Write down `echoCancellation`, `noiseSuppression`, `autoGainControl`, `sampleRate`, `channelCount`, and the first supported MIME type. Those values are the PC's measurement. They are not known from this analysis.

### Order of changes

Change one thing, apply it, say S1 three times (`cold`, `warm`, `warm`), then put the setting back before the next change. Leave **인식 후 바로 전송** checked for every row except row A, so **입력 대기** is not the time spent looking at the draft.

| Step | Change | Read this | Stop if |
| --- | --- | --- | --- |
| A | Check **인식 후 바로 전송**. Say S1. Then uncheck it, say S1 again, and press **보내기** yourself | **입력 대기** and **합계** | **입력 대기** is most of **합계**. The slowness is the draft, not Whisper |
| B | Local Whisper, defaults (`base`, `cpu`, `int8`, language fixed, beam 3, VAD on). Three takes | All six numbers, and whether **서버 처리** exists | The status line is hidden. The engine is Chrome. Skip C–F |
| C | Same as B, but compare take `cold` with the two `warm` takes | **서버 처리** | The warm takes are already small and the transcript is right. Look at `/api/reply` and **답 수신 → 음성 시작** instead of a bigger model |
| D | In **한국어 받아쓰기 설정**, set the model to `small`. Before applying, download it, or the next request can 503 and a refresh falls back to Chrome. From the repo root, after stopping the server: `.\v2\.venv\Scripts\python.exe -m v2.local_stt` with `STACKCHAN_STT_MODEL=small`, then start the server again and apply `small` / `cpu` / `int8`. Put the model back to `base` when finished | Transcript match and **서버 처리** | The status line disappears after refresh. The model is not on disk |
| E | Device `cuda` and compute `float16`, model `base`. Apply together. The server does not switch compute type when the device changes, and it will not fall back to CPU. If the status text says CUDA is unavailable, record that and return to `cpu` / `int8`. Optional check, from the README, without printing secrets: `.\v2\.venv\Scripts\python.exe -c "import ctranslate2; print(ctranslate2.get_cuda_device_count())"` and `nvidia-smi` during a transcription | **서버 처리** on a warm take | CUDA errors. That is a setup failure, not an accuracy result |
| F | VAD off, everything else at the baseline. Then VAD on again | Transcript match, not the timer | The transcript does not change. VAD is not the accuracy cause for S1 |
| G | Beam 1, then back to 3 | **서버 처리** and transcript match | |
| H | Turn **메시지마다 사진 자동 첨부** on, camera already running. One warm take. Then off | **입력 대기** and `/api/reply` | |
| I | If JEV is available, one take in Active, then back to off | **답 수신 → 음성 시작** | |
| J | With TTS on, click **미리 듣기** once, then two spoken turns | **답 수신 → 음성 시작** on the first spoken turn versus the second | This number is small on both. TTS is not the delay |

Chrome-only, if step B had no **서버 처리**: say S1 while watching the status. Time spent in "마이크 입력을 듣는 중" after you have finished the sentence, before the text appears, is Chrome deciding that speech ended. That wait is not inside **말 끝 → 받아쓰기**. The number that then appears is recognition after `speech_end`, capped around 8 seconds by `v2/web/speech.js:11`. Also note whether the draft showed a different interim line before the final text (`v2/web/speech.js:145-153`).

### Table

Copy this and fill it on the PC. Times are milliseconds from the panel. Leave a cell blank when the row was not shown. `match` is yes or no.

| step | take | status line | model | device | compute | vad | beam | auto-send | photo | jev | 말 끝→받아쓰기 | 서버 처리 | 입력 대기 | /api/reply | 답 수신→음성 시작 | 합계 | match | diagnostic category / attempts |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A | warm | | | | | | | on | off | off | | | | | | | | |
| A | warm | | | | | | | off | off | off | | | | | | | | |
| B | cold | | base | cpu | int8 | on | 3 | on | off | off | | | | | | | | |
| B | warm | | base | cpu | int8 | on | 3 | on | off | off | | | | | | | | |
| B | warm | | base | cpu | int8 | on | 3 | on | off | off | | | | | | | | |
| D | cold | | small | cpu | int8 | on | 3 | on | off | off | | | | | | | | |
| D | warm | | small | cpu | int8 | on | 3 | on | off | off | | | | | | | | |
| E | warm | | base | cuda | float16 | on | 3 | on | off | off | | | | | | | | |
| F | warm | | base | cpu | int8 | off | 3 | on | off | off | | | | | | | | |
| G | warm | | base | cpu | int8 | on | 1 | on | off | off | | | | | | | | |
| H | warm | | base | cpu | int8 | on | 3 | on | on | off | | | | | | | | |
| I | warm | | base | cpu | int8 | on | 3 | on | off | active | | | | | | | | |
| J | first speech | | base | cpu | int8 | on | 3 | on | off | off | | | | | | | | |
| J | second speech | | base | cpu | int8 | on | 3 | on | off | off | | | | | | | | |

Capture snapshot from the console, once: echoCancellation ____, noiseSuppression ____, autoGainControl ____, sampleRate ____, channelCount ____, MIME ____.

## Not claimed

- No microphone error rate, and no RTX 3060 milliseconds.
- No statement that Chrome's processing flags are on until `getSettings()` is read on that PC.
- No statement that the installed faster-whisper wheel matches upstream master.
- The robot, the firmware, and `v2/.env` were not touched.
