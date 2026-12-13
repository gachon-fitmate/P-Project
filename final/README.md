# Fitmate: 옷을 알아보는 스마트 옷장

옷장에 드나드는 옷을 카메라가 알아보고 몇 번 칸에 걸렸는지 기록해, 태블릿에서 내 옷장을 보고 날씨에 맞는 코디를 추천받는 스마트 옷장입니다. 이 `final` 폴더가 최종본이며, 이 폴더만 있으면 새 PC에서 처음부터 똑같이 만들 수 있습니다.

## 주요 기능

| 기능 | 하는 일 |
|---|---|
| 옷 등록 | 태블릿 카메라로 옷의 앞·뒤를 찍으면 옷만 잘라 내고, GPT가 종류와 속성을 정해 DB에 저장 ([처리 흐름](vision_model1/README.md#처리-흐름)) |
| 입고·출고 판정 | 문 카메라가 어떤 옷이 들어가고 나갔는지, 내부 카메라가 몇 번 칸에 걸렸는지 정해 DB에 기록 |
| 내 옷장 | 옷 목록과 칸별 위치. 옷장이 바뀌면 새로고침 없이 바로 반영(웹소켓) |
| 코디 추천 | 요청 문장과 날씨(지역·날짜)에 맞춰 등록한 옷으로 코디를 짜 줌. 기준 옷 고르기, 다른 코디 받기, 옷 빼기 |
| 칸 LED | 고른 코디나 찾는 옷이 있는 칸에 불을 켬 |
| AI 비서 | "헤이 핏메이트"라고 부르면 말로 옷 찾기·추천·등록. 부르는 말은 기기 안에서 알아들음 |
| 확인할 옷 | 처음 보는 옷이 들어오면 새로 등록하거나 이미 등록한 옷으로 고르게 함 |
| 천장 조명 | 문을 열면 안 쓰는 안드로이드 폰의 플래시가 켜짐 |

## 구성과 동작

<img src="docs/architecture.png" width="900" alt="전체 구성: 옷장 하드웨어, 라즈베리파이 5, 서버 PC, 태블릿, Supabase·OpenAI·Chroma">

옷이 들고 나면 문 카메라가 누구 옷인지 정하고, 내부 카메라가 몇 번 칸인지 정해 `clothes.storage_location`(1~8, 밖이면 빈 값)에 씁니다. 사이트가 옷을 추천하고 사용자가 다 고르면 그 칸의 LED가 30초 켜집니다.

<img src="docs/flow.png" width="540" alt="옷이 들고 날 때: 문 열림, 문 카메라 판정, 내부 카메라 판정, 짝 맞추기, 태블릿 반영, 칸 LED">

아래는 새 PC에서 처음부터 설치하는 순서입니다. 위에서부터 차례로 하면 시연 때와 같은 상태가 됩니다.

## 0. 준비물

| 것 | 내용 |
|---|---|
| 서버 PC | Windows 10/11 64비트, 빈 공간 15 GB 이상. 판정이 빠르려면 NVIDIA 그래픽카드(있으면 저절로 씀). 없으면 CPU·인텔 내장 그래픽으로 돎 |
| 라즈베리파이 5 | Raspberry Pi OS 64비트(Debian 13). 사용자 `fitmate-admin`, 이름 `fitmate-pi`, SSH 켜기. 서버 PC와 서로 닿는 네트워크 |
| 카메라 2대 | 문: "USB Camera 1080P"(IMX662), 내부: "USB HD Camera"(720p). 파이가 **이름으로** 찾으므로 꽂는 자리는 상관없음 |
| 문 센서 | 자석 리드 스위치(2선) |
| 칸 LED | ESP32(USB, CP2102) + 2핀 LED 8개(저항 220~330Ω) 또는 NeoPixel(WS2812B) 8개 |
| 태블릿 | 안드로이드 8 이상 |
| 비밀 파일 | GitHub에 없음. 아래 2번 |

## 1. 받기와 설치 (서버 PC)

PowerShell에서 한 번만. 설치한 뒤에는 PowerShell을 새로 엽니다.

```powershell
winget install Git.Git GitHub.GitLFS astral-sh.uv OpenJS.NodeJS.LTS
```

이 폴더만 받습니다(저장소 전체는 1.8 GB라 오래 걸립니다).

```powershell
git clone --depth 1 --filter=blob:none --sparse -b main https://github.com/gachon-fitmate/P-Project.git fitmate
```

```powershell
cd fitmate; git sparse-checkout set final; cd final
```

## 2. 비밀 파일

GitHub에는 올리지 않습니다. **쓰던 PC에서 USB로** `final` 폴더 안에 그대로 넣습니다. 메신저나 공개된 곳으로 보내지 마세요.

| 파일 | 무엇 | 없으면 |
|---|---|---|
| `.env` | 팀 DB·OpenAI 키 (이름은 `.env.example`) | 팀원에게 받아 채움. 꼭 필요 |
| `private\site_key.txt` | 사이트 key | `setup.ps1`이 새로 만듦. 전에 열어 둔 브라우저와 앱은 다시 연결해야 함 |
| `private\site_cert.pem` | 사이트 https 인증서(개인 키 포함) | 처음 켤 때 새로 생김. 전에 설치한 앱이 경고를 띄움 |
| `private\debug.keystore` | 앱 서명 | 이 PC의 것으로 만듦. 전에 설치한 앱은 지우고 새로 설치해야 함 |
| `private\demo\` | 시연용 문 카메라 사진 | 시연 단추가 안 보임 |

`private\pi_host.txt`, `private\pi_stream_key.txt`, `private\chroma\`는 아래 단계에서 저절로 생깁니다.

`.env`의 선택 항목: 오류 알림 메일(`ALERT_SMTP_USERNAME`, `ALERT_SMTP_PASSWORD`, `ALERT_EMAIL_TO`), 카카오 지역 검색(`KAKAO_REST_API_KEY`), 실행 기록 Langfuse(`LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`). 비워 두면 그 기능만 꺼집니다. 시연·제출에 쓴 DB는 옷 등록 과정을 거쳐 만든 별도 Supabase 프로젝트입니다.

이어서 설치합니다. 모델(약 850 MB)과 패키지를 받아 10~20분 걸립니다. 다시 실행해도 됩니다.

```powershell
powershell -ExecutionPolicy Bypass -File setup.ps1
```

카메라·파이 없이 되는 시험을 돌려 봅니다. 모두 "통과"여야 합니다(팀 DB는 건드리지 않음).

```powershell
powershell -ExecutionPolicy Bypass -File test.ps1
```

## 3. 배선 (이미 되어 있으면 건너뜀)

**문 자석 센서** — 자석이 붙으면(문 닫힘) 0, 떨어지면 1

| 선 | 파이 핀 |
|---|---|
| 한쪽 | 12번 핀 = GPIO18 |
| 다른 쪽 | 9번 핀 = GND |

**칸 LED, 2핀 단색 (지금 쓰는 것)** — 칸마다 GPIO → 저항 → LED 긴 다리, 짧은 다리 → GND

| 칸 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |
|---|---|---|---|---|---|---|---|---|
| ESP32 GPIO | 13 | 14 | 23 | 25 | 27 | 33 | 32 | 26 |

<img src="docs/slots.png" width="540" alt="칸 번호: 옷장 앞에서 봤을 때 맨 왼쪽이 1번, DB 기록 번호는 반대 순서">

1번 칸 = 옷장 앞에서 봤을 때 맨 왼쪽. 실제 봉과 배선에서 1→8번이 왼쪽부터 차례로 켜지는 것을 확인했습니다. 배선이 바뀌면 `ClosetCam/esp_led_2pin/main.py` 맨 위 `PINS`만 고칩니다. DB·카메라 기록의 칸 번호는 카메라 왼쪽이 1번이라, `hub.py`가 LED로 보낼 때 9−번호로 뒤집습니다(화면·비서도 같은 번호로 보여 줌).

**칸 LED, NeoPixel** — 1번 칸 DIN ← GPIO16(330Ω), 칸끼리 DOUT → DIN, 5V와 GND는 나란히. 이은 순서가 칸 번호입니다.

ESP32와 카메라 두 대는 파이의 USB에 꽂습니다. 카메라는 두 대 모두 **옷걸이 봉이 보이는 지금 자리 그대로** 둡니다. 모델이 그 구도로 학습됐습니다.

## 4. 라즈베리파이

파이를 켜고, 서버 PC에서 실행합니다. 처음에는 파이 비밀번호를 직접 입력합니다. `-FlashEsp`는 ESP32에 펌웨어를 넣을 때만 붙입니다(**보드에 있던 것은 지워집니다**).

```powershell
powershell -ExecutionPolicy Bypass -File pi_install.ps1 -Pi fitmate-admin@fitmate-pi.local -FlashEsp 2pin
```

- 프로그램·내부 카메라 모델 복사 → 파이 환경 설치 → ESP32 → 서버 주소와 key 저장 → 파이를 켤 때마다 저절로 시작 등록까지 합니다.
- `fitmate-pi.local`로 못 찾으면 파이에서 `hostname -I`로 본 주소를 씁니다(학교 와이파이가 그렇습니다).
- **이미 쓰던 파이를 새 서버 PC에 붙일 때도** 같은 명령을 `-FlashEsp` 없이 실행합니다. 파이에서 다시 그려 둔 칸 박스는 그대로 둡니다.
- 서버 PC 주소가 바뀌면 다시 실행합니다. 주소를 직접 정하려면 `-Server <주소>`.
- 학교 와이파이 등록: 파이에서 `sudo bash ~/fitmate/tools/add_school_wifi.sh`

파이 안의 기록은 `~/fitmate/logs/`에 있습니다: `pi_stream.log`(문 카메라·문), `incam.log`(옷걸이), `pi_led.out`(LED), `boot.log`.

## 5. 켜기

```powershell
powershell -ExecutionPolicy Bypass -File run.ps1 -View
```

한 번에 모두 켜지고, 하나가 죽으면 그것만 다시 켭니다. `Ctrl+C`로 모두 끕니다. 문 판정이 팀 DB에 두 번 쓰이지 않게 **한 PC에서만** 켭니다. 다른 PC에서 켜 둔 것은 먼저 끄세요.

| 주소 | 화면 |
|---|---|
| `https://<서버 PC 주소>:8000/?key=<private\site_key.txt 의 값>` | 사이트. 인증서 경고는 "고급 → 계속". key는 기기마다 처음 한 번만 |
| `http://localhost:8095/` (`-View`) | 두 카메라 영상과 실시간 판정, 8칸, "칸 다시 박스치기". 서버 PC에서만 열림 |

다른 기기에서 열리지 않으면 **관리자 PowerShell**에서 방화벽을 엽니다.

```powershell
New-NetFirewallRule -DisplayName "Fitmate 8000" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow
```

집 밖에서도 쓰려면 공유기에서 8000 포트를 서버 PC로 넘기고 공인 IP로 엽니다. 8090·8091(파이)과 8501·8502(안쪽 서버)는 열지 않습니다.

PC가 잠들면 모두 멈춥니다. Windows 설정 → 전원에서 절전을 끕니다.

## 6. 태블릿 앱

Android Studio(`winget install Google.AndroidStudio`)를 한 번 실행해 SDK 36을 받은 뒤:

```powershell
powershell -ExecutionPolicy Bypass -File build_app.ps1 -Server <서버 PC 주소>
```

`private\fitmate.apk`를 태블릿에 설치하면 주소와 key가 들어 있어 바로 실제 옷장이 열립니다. 평소에는 거울이고, 누르거나 "헤이 핏메이트"라고 부르면 옷장이 됩니다. **이 파일을 가진 사람은 누구나 옷장을 열 수 있으니 공개된 곳에 올리지 마세요.**

- 서버 주소가 앱 안에 있으므로 **주소가 바뀌면 다시 만듭니다.** 집 안에서만 쓰면 사설 주소(예: 192.168.…), 밖에서도 쓰면 공인 IP를 넣습니다.
- 설치한 기기마다 빈 옷장이 새로 생기는 앱: 끝에 `-OwnCloset`
- 천장 조명 앱(안 쓰는 안드로이드 폰의 플래시가 문을 열면 켜짐): `build_app.ps1 -Light` → `private\closet-light.apk`. 앱에 파이 주소와 `private\pi_stream_key.txt`의 값을 넣습니다.

## 7. 다 됐는지 확인

| 순서 | 하는 일 | 되어야 하는 것 |
|---|---|---|
| 1 | `test.ps1` | 모두 통과 |
| 2 | 사이트 열기 | 홈에 날씨와 "등록한 옷 N벌" |
| 3 | 문 열기 | `localhost:8095`에 두 영상, 배지 "판정 중" |
| 4 | 등록한 옷을 3번 칸에 걸고 문 닫기 | 판정 기록에 입고, 사이트 **칸**에서 3번 칸에 보임 |
| 5 | 사이트 **옷장**에서 그 옷의 "불 켜기" | 3번 LED가 30초 켜짐 |
| 6 | 코디 추천받기 → 종류마다 고르기 | 고른 옷의 칸에 불 |
| 7 | 태블릿 앱에서 "헤이 핏메이트, 옷장 보여줘" | 대답하고 화면이 바뀜 |
| 8 | 처음 보는 옷을 걸기 | 홈의 "확인할 옷"에 숫자 |
| 9 | 사이트 `+` → 옷 등록 | "저장된 것을 확인했어요" |

## 8. 들어 있는 모델

| 파일 | 하는 일 | 누가 |
|---|---|---|
| `ClosetCam/match/held.pt` | 문 카메라: 손에 든 옷·팔·옷걸이 (YOLO26 s, 16차) | 우리가 학습 |
| `ClosetCam/match/match_siglip.pt`, `match_dino.pt`, `decider.npz` | 등록한 옷인지 비교하고 판정 | 우리가 학습(비교 모델은 공개 모델 기반) |
| `ClosetCam/match/pose.pt` | 얼굴을 옷으로 잘못 본 상자 버리기 | 공개 |
| `ClosetCam/match/yoloe-11s-seg.pt`, `yoloe_text_pe.pt` | 옷 배경 지우기, 등록 화면의 옷 찾기 | 공개 |
| `ClosetCam/models/incam/models/detect5.pt`, `classify-3.pt` | 내부 카메라: 옷걸이 고리 찾기, 옷이 걸렸는지 | 우리가 학습 |
| `vision_model1/weights/category.pt` | 등록: 상의·하의·외투 (예비. 기본은 GPT가 정함) | 우리가 학습 |
| `vision_model1/weights/face_detection_yunet_2023mar.onnx` | 등록 사진에서 얼굴 지우기 | 공개 |
| `ClosetVoice/web/public/wake/*.onnx` | "헤이 핏메이트" (기기 안에서만 들음) | 우리가 학습 |

등록 서버를 처음 켤 때 공개 글자 모델(`mobileclip_blt.ts`, 약 600 MB)을 한 번 더 받습니다. 추천·비서·받아쓰기·실시간 대화·옷 속성은 OpenAI를 씁니다(요금 발생).

모델을 바꿀 때는 같은 이름으로 덮어쓰고 `run.ps1`을 다시 켭니다. 내부 카메라 모델은 `pi_install.ps1`도 다시 실행합니다. 학습 코드와 기록은 이 브랜치의 [`개발기록/ClosetCam/`](../개발기록/ClosetCam/README.md), `jy_incam`, `hj_vision_model1` 브랜치에 있습니다.

## 9. 잘 안 될 때

| 증상 | 할 일 |
|---|---|
| `setup.ps1`이 "모델이 받아지지 않았습니다" | `git lfs install` 후 다시. GitHub의 LFS 전송 한도를 넘었으면 쓰던 PC의 `ClosetCam\match\*.pt`를 복사 |
| 문 카메라가 안 붙음 | 파이의 `logs/pi_stream.log`. 서버 PC에서 `ssh fitmate-admin@<파이>`가 되는지 |
| 영상은 나오는데 출입을 놓침 | 판정이 초당 몇 장인지 보기. 5장 아래면 그래픽카드가 쓰이는지 `setup.ps1`의 "GPU:" 줄 확인 |
| "불을 켜지 못했어요" | 파이의 `logs/pi_led.out`. 서버 주소(`~/fitmate/led_server.txt`)와 8000 포트 방화벽. LED만 시험: 파이에서 `cd ~/fitmate && pkill -f run_led.sh; venv/bin/python pi_led.py --test 3; bash tools/run_led.sh` |
| 내부 카메라가 움직여 칸이 안 맞음 | `localhost:8095` → "칸 다시 박스치기" |
| 추천에 새 옷이 안 나옴 | `setup.ps1`을 다시 실행(검색 목록을 다시 만듦) |
| 앱이 인증서 경고를 띄움 | 인증서가 새로 만들어진 것. `private\site_cert.pem`을 되돌리거나 앱을 다시 만듦 |
| 카메라·마이크가 안 켜짐 | `https://` 주소인지, 브라우저에서 허용했는지 |

## 10. 폴더와 출처

| 폴더 | 내용 | 가져온 곳 |
|---|---|---|
| `ClosetCam/` | 문 카메라 판정, 파이 프로그램(`pi/`), LED(`esp_led*/`, `pi_led.py`) | `orbbec_doorcam` `5b4fcc3` (`live.py`는 AMD 그래픽카드에서도 돌도록 고침) |
| `ClosetCam/models/incam/` | 내부 카메라 모델과 8칸 좌표 | `jy_incam` `497d7a6` |
| `ClosetVoice/` | 사이트, 음성, 추천·비서 API, 앱(`android/`) | 서버·앱·`gate.js`: `voice_ui` `1038492`. 태블릿 화면(`web/src`): `hj_vision_model1`. 부르는 말 인식(`useVoice.js`, `ears.js`, `voice.js`, `wakeword.js`): `orbbec_doorcam` `c3d960b`. `api.py`의 `/api/outfit`은 새 옷을 검색 목록에 넣은 뒤 추천 모듈로 추천 |
| `DataBase/`, `Recommendation/`, `app_tracing.py` | 팀 DB 연결과 코디 추천 | `main` `3e7a1b7` (추천 모듈 최종본: 기준 옷 2벌, 다시 받기에서 앞 단계 결과 재사용) |
| `vision_model1/` | 옷 등록 | `hj_vision_model1` `098ce5e` (팀 DB 칸 수정, 새 예비 모델, 옷 등록 화면) |
| `ClosetLight/` | 천장 조명 앱 | `orbbec_doorcam` `5b4fcc3` |

### 시험 기록

- **새 PC 설치 (2026-12-11, Windows 11, AMD Ryzen 5 5600, NVIDIA 없음)**: 빈 폴더에 새로 받아 `setup.ps1` → `test.ps1` 모두 통과 → `run.ps1`로 전부 켜기(파이 자리에는 녹화 영상) → 추천 한 번 끝까지 → 앱 3개 빌드.
- **통합본 (2026-12-12)**: 옷 등록·태블릿 화면과 최종 추천 모듈을 넣은 뒤 `setup.ps1` → `test.ps1` 모두 통과, 태블릿에서 옷 목록·추천(날씨, 다른 코디)·옷 등록 확인.
- **실제 옷장 시연 (2026-12-12~13)**: 라즈베리파이, 두 카메라, 칸 LED, 태블릿을 모두 붙여 입고·출고 판정, 칸 기록, 태블릿 실시간 반영, LED 켜기 확인.
- 아직 시험하지 않은 것: NVIDIA 그래픽카드로 하는 문 판정.

함께 돌려 확인한 조합을 그대로 담은 것이라, 각 브랜치에 그 뒤로 올라온 변경은 들어 있지 않습니다. 자세한 동작은 [`ClosetVoice/README.md`](ClosetVoice/README.md), [문 카메라 설명](../개발기록/ClosetCam/README.md), [`vision_model1/README.md`](vision_model1/README.md)에 있습니다.

문 카메라 모델에는 비상업 조건의 공개 데이터로 만든 것이 섞여 있습니다. 상업적으로 쓰기 전에 [`개발기록/ClosetCam/README.md`의 사용 조건](../개발기록/ClosetCam/README.md#사용-조건)을 확인하세요.

## 참고: 로컬 모델 시험 사이트

**참고용입니다. 이 폴더에는 들어 있지 않고, 최종본은 OpenAI를 씁니다.** 개발 PC에서 비서와 음성만 OpenAI 대신 PC 안의 모델로 돌려 본 시험 사이트(포트 8010)가 쓴 것입니다.

| 하는 일 | 시험 사이트 | 최종본 |
|---|---|---|
| 비서(말 알아듣고 할 일 정하기) | **Qwen3.5-9B** Q4_K_M ([`unsloth/Qwen3.5-9B-GGUF`](https://huggingface.co/unsloth/Qwen3.5-9B-GGUF), 5.3 GB), llama.cpp `llama-server`(Vulkan) | `gpt-5.6` |
| 받아쓰기 | **cohere-transcribe-2.0-nano** ([`CohereLabs/cohere-transcribe-2.0-nano`](https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano), 0.9 GB), CPU | `gpt-transcribe` |
| 목소리 | **Supertonic 3** ([`Supertone/supertonic-3`](https://huggingface.co/Supertone/supertonic-3), 0.4 GB), 목소리 F1, CPU | 실시간 대화 `gpt-live-1.1` |
| 코디 추천, 옷 등록 | 로컬로 바꾸지 않음(OpenAI 그대로) | OpenAI |

옷장 문장 82개로 비교(2026-12-11, Radeon RX 580 8 GB): `gpt-5.6` 80개 맞음·보통 1.7초, Qwen3.5-9B 77개 맞음·보통 2.9초. gemma-4-26B도 80개를 맞혔지만 4~5초로 느려 빠른 9B를 골랐습니다. 듣기와 말하기를 동시에 하는 한국어 로컬 모델은 이 그래픽카드로 돌릴 수 없어 받아쓰기 → 비서 → 목소리로 이었습니다.
