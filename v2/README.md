# StackChan V2.4-B1.1

텍스트와 목소리로 대화하는 브라우저용 StackChan 시뮬레이터예요. V2는 로컬 주소 `127.0.0.1:8766`에서 실행되며, 응답을 생성할 때 머리를 기울이고 브라우저가 음성을 재생할 때 입을 움직여요.

## Windows 11에서 실행

저장소 루트에서 PowerShell을 열어요. Python 3.10 이상과 최신 Chrome을 사용하세요.

```powershell
python -m venv .\v2\.venv
.\v2\.venv\Scripts\python.exe -m pip install -r .\v2\requirements.txt
```

API 키 없이 먼저 실행하려면 모의 모드를 켜고 서버를 시작하세요. 모의 응답은 대화를 확인할 수 있도록 직전 메시지를 인용해요.

```powershell
$env:STACKCHAN_MOCK = "1"
.\v2\.venv\Scripts\python.exe -m v2
```

[StackChan V2 열기](http://127.0.0.1:8766). OpenAI로 전환하려면 서버 창에서 `Ctrl+C`를 누르고 아래를 실행하세요.

```powershell
if (!(Test-Path .\v2\.env)) { Copy-Item .\v2\.env.example .\v2\.env }
notepad .\v2\.env
```

`OPENAI_API_KEY=` 뒤에 프로젝트의 API 키를 입력해 저장하세요. 기본 모델은 `gpt-6-luna`이며, 다른 Responses API 호환 모델을 쓸 때는 `OPENAI_MODEL`을 바꾸세요. 키와 모델은 PowerShell 환경 변수로도 설정할 수 있어요. 환경 변수가 `v2/.env`보다 우선해요.

```powershell
$env:STACKCHAN_MOCK = "0"
.\v2\.venv\Scripts\python.exe -m v2
```

V1도 쓰려면 별도의 PowerShell 창에서 기존 명령을 실행하세요. 기존 가상 환경이 없다면 V1 설치 문서를 참고하세요. [V1 설치와 사용법](../README.md)

```powershell
.\.venv\Scripts\python.exe -m stackchan_bridge
```

[V1 시뮬레이터 열기](http://127.0.0.1:8765)

## Chrome에서 한국어 인식이 안 될 때

선택적으로 한국어 받아쓰기를 PC에서 실행할 수 있어요. 저장소 루트의 PowerShell에서 V2를 `Ctrl+C`로 종료한 뒤 아래 명령을 실행하세요.

```powershell
.\v2\.venv\Scripts\python.exe -m pip install -r .\v2\requirements-korean.txt
.\v2\.venv\Scripts\python.exe -m v2.local_stt
.\v2\.venv\Scripts\python.exe -m v2
```

두 번째 명령은 Whisper 모델을 한 번 다운로드해요. 모델은 약 150MB이며, PC의 CPU로 인식해요. 초기 설치를 끝낸 뒤 시뮬레이터를 새로고침하고 **마이크 언어 → 한국어**를 선택하세요. **PC에서 한국어 받아쓰기 사용 중**이 보이면, **눌러서 말하기**를 누르고 마이크가 열린 뒤 말한 다음 버튼을 놓으세요. 한 번에 최대 20초를 녹음해요. [faster-whisper](https://github.com/SYSTRAN/faster-whisper)

녹음은 `127.0.0.1`의 V2 서버에서 메모리로 받아 처리해요. 입력창의 변환된 문장을 전송하면 기존 대화 모델이 답변을 만들어요. 영어는 Chrome의 음성 인식으로 처리합니다.

## 대화하기

- 메시지를 입력하고 **보내기**를 누르거나 Enter를 눌러요. Shift+Enter는 줄바꿈이에요.
- **눌러서 말하기**를 누른 채 이야기하고 버튼을 놓으세요. 키보드로는 버튼에 포커스한 뒤 Space 또는 Enter를 누르고 있어도 돼요. 처음에는 브라우저의 마이크 권한을 허용하세요.
- 인식한 문장이 입력창에 들어가면 수정한 뒤 보낼 수 있어요. 빈 입력창에서 **인식 후 바로 전송**을 켜면 음성 인식이 끝났을 때 바로 보내요. **마이크 언어**는 한국어가 기본이에요.
- Chrome 방식에서 버튼을 놓거나 말이 끝난 뒤 8초 안에 최종 결과가 오지 않으면 오류를 표시하고 마이크를 해제해요. 입력창에 임시 인식 문장이 남아 있으면 직접 수정해서 보낼 수 있어요.
- Chrome이 선택한 언어의 기기 내 음성 인식을 지원하면 **인식 팩 설치**가 표시돼요. 다운로드가 끝나고 **기기 내 음성 인식 사용 중**으로 바뀌면 같은 마이크 버튼으로 말하세요. 인식 팩이 이미 설치된 언어는 기기 안에서 인식해요. [Chrome 기기 내 음성 인식](https://developer.mozilla.org/en-US/docs/Web/API/Web_Speech_API/Using_the_Web_Speech_API#on-device_speech_recognition)
- **음성 재생**을 켜면 PC 스피커로 답변을 읽어요. **중지**는 마이크 사용, 답변 생성 또는 음성 재생을 끊어요. 전송 중 중지하거나 요청이 실패하면 입력창이 비어 있을 때 해당 문장을 다시 넣어요.
- **재생 언어**에서 한국어 또는 English를 고르고 **재생 음성**을 선택한 뒤 **미리 듣기**를 눌러 보세요. 선택은 언어별로 이 브라우저에 저장돼요. 앱은 답변의 글자를 보고 재생 언어를 고르고, 판단하기 어려울 때는 **재생 언어** 설정을 사용해요. 음성 목록과 음색은 Chrome과 Windows에서 사용할 수 있는 음성에 따라 달라요.
- **대화 지우기**를 누르거나 탭을 새로고침하면 새 대화가 시작돼요.

## 카메라로 사람 따라보기

처음 한 번 저장소 루트에서 아래 명령을 실행해 MediaPipe 실행 파일과 BlazeFace 모델을 설치하세요. 다운로드는 약 9MB예요. 이 파일들은 V2 서버에서 읽어 와 브라우저에서 실행해요. [MediaPipe 얼굴 감지](https://developers.google.com/edge/mediapipe/solutions/vision/face_detector)

```powershell
.\v2\.venv\Scripts\python.exe -m v2.gaze_assets
.\v2\.venv\Scripts\python.exe -m v2
```

Windows 11 Chrome에서 [시뮬레이터](http://127.0.0.1:8766)를 열고 아래 순서로 확인하세요.

1. **카메라 켜기**를 누르고 Chrome에서 허용하세요. 화면에 **얼굴 추적 중**이 표시될 때까지 카메라 가까이에서 정면을 보세요. **미리 보기**를 켜면 좌우 반전된 영상이 나타나요.
2. 미리 보기를 기준으로 천천히 좌우, 위아래로 움직이세요. StackChan이 같은 방향을 부드럽게 따라가는지 확인하세요. 미리 보기를 꺼도 추적은 계속돼요.
   3D 머리가 목 관절을 중심으로 돌아가서 옆면이나 윗면이 보이고 베이스는 제자리에 있어요.
3. 잠깐 얼굴을 가렸다가 다시 비춰 보세요. 잠깐 가린 동안에는 직전 시선을 유지하고, 약 0.65초 이상 얼굴이 없으면 서서히 가운데로 돌아와요.
4. 카메라를 켜 둔 상태에서 마이크로 대화해 보세요. 시선이 따라가는 동안 듣기, 생각하기, 말하기 동작이 보여요.
5. **카메라 끄기**를 누르고 미리 보기와 Chrome의 카메라 표시가 꺼지는지 확인하세요. 권한을 거절한 경우 안내가 표시되고 대화는 계속 쓸 수 있어요.

시선 추적용 영상은 Chrome 안에서 실시간으로 처리돼요. 브라우저 페이지의 외부 연결은 콘텐츠 보안 정책으로 차단해요. 가까운 거리에서 보이는 얼굴을 기준으로 추적하며, 뒷모습이나 어두운 환경에서는 감지가 끊길 수 있어요. Chrome과 OS에서 동작 줄이기를 켜면 회전 효과가 꺼져요.

## 카메라 장면에 대해 대화하기

OpenAI 모드에서 이미지 입력을 지원하는 모델을 사용하세요. 기본값은 `gpt-6-luna`이고 `OPENAI_MODEL`에서 변경할 수 있어요. **카메라로 질문**을 누른 뒤 메시지를 입력하거나 마이크로 말하고 전송하세요. 마이크의 **인식 후 바로 전송** 설정도 적용돼요. 카메라 질문 선택은 다음 전송 시도 한 번에 적용돼요. [GPT-6 Luna 모델](https://developers.openai.com/api/docs/models/gpt-6-luna) · [Responses API 입력](https://developers.openai.com/api/reference/resources/responses/methods/create)

**메시지마다 사진 자동 첨부**는 페이지를 열 때 꺼져 있어요. 직접 켜고 카메라가 켜져 있으면, 타이핑하거나 마이크로 말한 메시지를 보낼 때마다 새 사진 한 장을 첨부해요. “새 컵을 보여줄게” 같은 평서문에도 적용돼요. 한 번만 사진을 붙이고 싶으면 **카메라로 질문**을 사용하세요.

전송할 때 Chrome이 현재 영상을 JPEG 한 장으로 만들어요. 긴 변은 최대 768px이고 압축된 JPEG는 최대 384KiB예요. V2 서버는 해당 메시지와 JPEG를 같은 Responses 요청으로 보내요. 이전 이미지에 관한 설명은 대화 텍스트로 남고, 현재 모습을 다시 보려면 새 사진을 보내야 해요. 앱은 사진을 메모리에서 처리하며, API 요청에 `store: false`를 사용해요. 모의 모드에서는 첨부 여부를 확인하는 응답을 표시해요.

### Windows 11 실물 웹캠 확인

1. Chrome에서 카메라를 켜고, 미리 보기를 켰다가 끄세요. 끈 뒤에도 StackChan의 시선이 얼굴을 따라가는지 확인하세요.
2. 컵처럼 구분하기 쉬운 물건을 들고 **카메라로 질문**을 선택한 뒤 “내가 지금 뭘 들고 있어?”를 입력해 보내세요. 답변이 물건을 설명하고 음성으로도 재생되는지 확인하세요.
3. 다른 물건으로 바꾸고 **메시지마다 사진 자동 첨부**를 켜세요. 마이크로 “이번에는 다른 물건을 들고 있어”라고 말해 보내고, 새 장면이 답변에 반영되는지 확인하세요.
4. 다시 물건을 바꾼 뒤 같은 문장을 직접 타이핑하세요. 버튼이 **사진과 보내기**로 표시되고, 답변이 전송 시점의 장면을 반영하는지 확인하세요.
5. 카메라를 끄거나 자동 첨부를 해제하고 메시지를 보내세요. 버튼이 **보내기**로 표시되고 텍스트 대화가 이어지는지 확인하세요.

## 답변에 맞춘 감정과 수동 테스트

StackChan은 OpenAI에 한 번 요청해서 답변과 그 답변에 어울리는 감정을 함께 받아요. 답변이 준비되면 표정과 고개 동작을 시작해요. 음성 재생을 꺼도 감정은 표현되고, 대화 기록과 음성에는 답변 문장만 사용돼요. 기본 모델 GPT-6 Luna는 이미지 입력과 Structured Outputs를 지원해요. 모의 모드는 화면 동작을 확인할 수 있도록 고정된 **차분함**을 보내요. [GPT-6 Luna 모델](https://developers.openai.com/api/docs/models/gpt-6-luna) · [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)

**감정 테스트**에서 **답변에 맞춰 자동으로 감정 표현**을 끄면 수동 모드가 돼요. 자동 모드에서도 수동으로 감정을 적용할 수 있고, 다음 답변이 도착하면 다시 자동으로 이어져요. 이전 감정은 정해진 시간에 걸쳐 자연스럽게 사라져요. **대화 지우기**를 누르면 감정도 중립으로 돌아와요.

감정 정보가 빠졌거나 잘못되면 읽을 수 있는 답변은 중립으로 표시돼요. 구조화 응답을 지원하지 않는 모델을 쓰려면 `v2/.env`에 `STACKCHAN_STRUCTURED_REPLIES=0`을 추가하고 V2 서버를 다시 시작하세요. 서버가 사용 중인 모델의 형식 미지원을 감지하면 입력창에 남은 문장을 한 번 다시 보내세요. 같은 서버 세션에서 그다음부터는 일반 텍스트 응답으로 진행돼요. 사진을 버튼으로 한 번만 첨부했다면 다시 보내기 전에 사진을 다시 선택하세요.

시뮬레이터 아래의 **감정 테스트**를 열면 중립, 기쁨, 호기심, 놀람, 걱정, 차분함을 직접 적용할 수 있어요. 강도는 0.00에서 1.00까지 조절해요. **유지 시간**에서 감정별 기본값, 지정 시간 또는 **계속 유지**를 선택하세요. **감정 적용**을 누르면 눈, 입, 고개가 새 감정으로 전환되고, **중립으로**를 누르면 부드럽게 돌아와요. 현재 감정과 강도는 패널에서 확인할 수 있어요.

### Chrome에서 확인하기

자동 모드와 OpenAI 연결을 켜고 “오늘 논문이 합격했어!”, “오늘 실험이 잘 안돼서 속상해”, “천천히 설명해줘”를 차례로 보내 보세요. 감정은 맥락에 따라 달라질 수 있어요. 카메라를 켜고 사진과 함께 “이 물건은 어떻게 작동하는 걸까?”를 보내면 표정이 바뀌는 동안에도 얼굴을 따라가요. **음성 재생**을 끄고 한 번 더 보내 보세요. 답변과 표정은 계속 표시돼요.

수동 모드에서도 다음 동작을 확인할 수 있어요.

1. **계속 유지**와 강도 **0.2**를 선택하고 여섯 감정을 하나씩 적용해 보세요. 눈의 모양, 눈썹, 입과 고개 자세가 어떻게 다른지 확인하세요. **기쁨**을 **0.8**로 다시 적용하면 미소와 몸짓이 더 뚜렷해져요.
2. **놀람**을 감정별 기본 시간으로 적용하세요. 머리를 살짝 들어 잠깐 멈췄다가 중립으로 돌아와요. 다시 적용한 뒤 즉시 **걱정** 또는 **중립으로**를 눌러 진행 중인 동작이 이어서 전환되는지 보세요.
3. **호기심**을 계속 유지하면서 **카메라 켜기**를 누르세요. 얼굴을 좌우와 위아래로 움직이면 감정의 표정과 자세를 유지하면서 고개가 얼굴을 따라가요.
4. **기쁨**을 계속 유지한 상태에서 **눌러서 말하기**로 메시지를 보내세요. 듣고 답하는 동안 표정은 이어지고, 음성이 재생될 때 입이 움직여요.

감정 동작은 브라우저 안에서 처리돼요. Windows나 Chrome에서 동작 줄이기를 사용하면 감정 표정은 표시되고 고개 움직임과 깜빡임은 줄이기 설정을 따릅니다.

## 구조와 데이터 처리

| 구성 | 역할 |
| --- | --- |
| `app.py`, `providers.py`, `replies.py`, `character.txt` | 로컬 API, 대화 모델, 구조화 응답 검증, 캐릭터 지침 |
| `web/conversation.js` | 탭의 메시지와 모델 요청. 최근 완료된 16턴과 현재 메시지를 함께 보냄 |
| `web/interaction.js` | 상태 전환, 작업 취소, 이전 작업 이벤트 차단 |
| `web/speech.js` | Web Speech API 음성 인식과 SpeechSynthesis 재생 |
| `web/recognition-options.js` | 기기 내 음성 인식 지원 확인, 언어 팩 설치와 전환 |
| `local_stt.py`, `web/local-korean-speech.js` | 선택적 한국어 녹음과 로컬 Whisper 인식 |
| `web/camera.js`, `web/camera-view.js` | 웹캠 흐름, 미리 보기, 약 8Hz 프레임 처리 |
| `web/perception.js`, `web/gaze.js` | 정규화된 얼굴 위치, 대상 선택, 시선 각도와 보간 |
| `web/vision.js` | 한 번 또는 메시지마다 사진 첨부, 현재 프레임을 JPEG로 압축 |
| `web/emotion.js`, `web/emotion-view.js` | 감정 강도와 전환·유지·복귀 시간, 수동 패널 |
| `web/expression.js`, `web/motion.js` | 표정 보간과 깜빡임, 감정 몸짓과 시선의 합성 |
| `web/behavior.js`, `web/robot-model.js`, `web/styles.css` | 감정과 대화 상태를 적용하는 3D 모형과 발화 애니메이션 |
| `web/app.js` | 사용자 입력과 위 모듈 연결 |

입력과 음성은 탭의 같은 대화 기록에 합쳐져요. 기록은 탭 메모리에만 유지되고, 앱은 대화를 파일이나 브라우저 저장소에 기록하지 않아요. OpenAI 모드에서는 메시지와 최근 맥락을 OpenAI API로 보내며 Responses 요청에 `store: false`를 사용해요. 모델 키는 서버에서 읽어요. 음성 인식은 브라우저 설정에 따라 브라우저 제공사의 네트워크 서비스에서 처리될 수 있어요.

타이핑 또는 바로 보내는 음성은 `GENERATING`으로 이어져요. 편집 모드의 음성은 `LISTENING → TRANSCRIBING → IDLE`에서 입력을 기다려요. 브라우저의 재생 시작 이벤트가 도착하면 `SPEAKING`으로 전환하고, 종료 또는 중지하면 `IDLE`로 돌아와요. 음성 재생을 끈 경우 답변 표시 후 바로 `IDLE`로 돌아와요. 오류 시에는 `ERROR`에서 안내를 표시하고 새 입력을 받습니다.

시선은 각도를 나타내는 `yaw`와 `pitch`로 렌더러에 전달돼요. CSS 3D 머리 관절에 시선, 감정 몸짓, 말할 때의 끄덕임을 합성해요. 감정 입력과 동작의 API는 아키텍처 문서를 참고하세요. [V2.4-A 감정과 움직임](../docs/architecture.md#v24-a-emotion-and-head-motion)

## 현재 제한

- 음성 인식 지원, 권한, 사용 가능한 음성 및 언어는 Chrome 버전과 Windows 설정에 따라 달라요. Chrome 인식이 실패하면 입력창을 클릭하고 Windows 11의 `Win+H` 음성 입력을 사용할 수도 있어요. [Windows 음성 입력](https://support.microsoft.com/en-us/accessibility/windows/use-voice-typing-to-talk-instead-of-type-on-your-pc)
- 브라우저와 운영체제가 음성 이벤트를 제공해요. 말하기 애니메이션은 실제 재생 시작부터 종료까지 표시되며 개별 발음과 입 모양은 동기화되지 않아요.
- 요청이 중지되면 탭의 연결을 닫고 서버가 취소를 전달해요. 이미 OpenAI가 처리한 부분의 사용량이 발생할 수 있어요.
- 실기 K151·ESP32 제어와 오디오는 후속 범위예요.

## 테스트

V2가 8766 포트를 사용 중이면 서버를 종료한 뒤 실행하세요. 테스트는 모의 모델, 합성 음성 이벤트, 카메라 스트림과 얼굴 감지 결과를 사용해요. 브라우저 테스트는 JPEG 크기와 현재 프레임 첨부를 검증하고, API 테스트는 가짜 Responses 응답으로 이미지 입력과 실패 경로를 검사해요.

```powershell
.\v2\.venv\Scripts\python.exe -m pip install pytest "playwright>=1.62,<2"
.\v2\.venv\Scripts\python.exe -m playwright install --no-shell chromium
.\v2\.venv\Scripts\python.exe -m pytest -q v2/tests/api.py v2/tests/browser_character.py v2/tests/browser_perception.py v2/tests/browser_vision.py v2/tests/browser_emotion.py
```
