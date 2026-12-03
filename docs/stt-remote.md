# 다른 PC의 Whisper

V2 시뮬레이터는 기본적으로 이 PC에서 받아써요. 다른 PC로 보내는 설정은 꺼져 있고, 주소 기본값은 `127.0.0.1`이에요. 이 문서는 나중에 실험실 PC에서 참고 서버를 직접 켤 때의 보안 메모예요. 이 저장소의 테스트는 로컬 가짜 서버와 `127.0.0.1`만 사용해요. 실험실 장비에는 연결하지 않아요.

브라우저의 녹음은 `127.0.0.1`의 V2로만 가고, V2가 선택적으로 다른 주소로 같은 바이트를 전달해요. 어느 쪽도 녹음을 파일로 쓰지 않아요. 응답이 끝나면 그 바이트는 버려요.

## 켜기 전에

1. 참고 서버는 기본적으로 `127.0.0.1`만 열어요. `0.0.0.0`, `::`, 공개 IP로는 시작을 거절해요.
2. 사설 LAN 또는 VPN 주소로 묶을 때만 `--allow-lan`과 `--token`을 같이 주세요. 토큰 없는 LAN 바인딩은 거절해요.
3. 포트포워딩이나 공개 인터넷에 열지 마세요. 이 참고 서버는 TLS가 없어요. 집 밖에서는 VPN 안의 사설 주소만 생각하세요.
4. V2에서 루프백이 아닌 주소는 `STACKCHAN_STT_ALLOW_REMOTE=1`과 `STACKCHAN_STT_TOKEN`이 둘 다 있어야 해요. 공개 IP로는 그 설정이 있어도 음성을 보내지 않아요.
5. 토큰은 `v2/.env`나 환경 변수에만 두고, 채팅이나 저장소에 적지 마세요. 화면은 토큰이 있는지만 보여 주고 값은 다시 내려주지 않아요.
6. 리다이렉트를 따라가지 않아요. 받은 주소 그대로만 한 번 보내요.

실험실 PC에서, 그 PC의 저장소 루트 PowerShell:

```powershell
python -m venv .\v2\.venv
.\v2\.venv\Scripts\python.exe -m pip install -r .\v2\requirements.txt
.\v2\.venv\Scripts\python.exe -m pip install -r .\v2\requirements-korean.txt
$env:STACKCHAN_STT_TOKEN = "<직접 만든 토큰>"
.\v2\.venv\Scripts\python.exe -m v2.stt_server --host 127.0.0.1 --port 8770 --token $env:STACKCHAN_STT_TOKEN
```

LAN에서 그 PC만 열 때는 사설 주소를 하나 지정하세요. `0.0.0.0`은 쓰지 마세요.

```powershell
.\v2\.venv\Scripts\python.exe -m v2.stt_server --host 192.168.0.20 --port 8770 --allow-lan --token $env:STACKCHAN_STT_TOKEN
```

시뮬레이터 PC에서는 V2를 다시 시작하기 전에 같은 토큰과 그 주소, `STACKCHAN_STT_ALLOW_REMOTE=1`, `STACKCHAN_STT_BACKEND=remote`를 넣으세요. 화면의 **한국어 받아쓰기 설정**에서도 바꿀 수 있고, 그 변경은 서버를 끄면 사라져요.

GPU가 있는 PC에서 모델을 준비하는 명령은 [V2 README](../v2/README.md)의 CUDA 절을 보세요. 합성 한국어를 CPU로 잰 오류는 base 3.4%, small 6.1%, medium 4.7%, large-v3 5.2%예요. 더 큰 모델이 더 정확하다는 결과는 아니고, GPU 속도는 재지 않았어요. 실제 마이크 녹음과 화면의 말 한 번의 시간으로 고르세요.
