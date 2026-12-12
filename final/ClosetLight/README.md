# ClosetLight: 옷장 천장 조명 (안 쓰는 안드로이드 폰 후레쉬)

옷장 천장에 붙인 폰이, 문이 열려 있는 동안 후레쉬를 켭니다. 옷장 파이(`ClosetCam/pi/pi_stream.py`)의
`ws://<파이>:8091/live?key=<pi_stream 키>&only=door`에 붙어 있다가 `{"door": "open"/"closed"}`가 올 때마다 켜고 끕니다.

- 문을 닫고 8초 뒤에 꺼짐(파이 `pi_stream.py`의 `LIGHT_OFF`). 내부 카메라가 문 닫히고 7초 뒤에 찍는 사진이 밝게 나오도록. 8초 안에 다시 열면 꺼지지 않음
- 문이 10분 넘게 열려 있으면 끔(열·배터리). 닫았다 다시 열면 다시 켜짐
- 연결이 끊기면 끄고 3초 뒤 다시 연결(20초마다 ping)
- 화면이 꺼져도 동작: 포그라운드 서비스(상단 알림) + WakeLock + WifiLock. 폰을 다시 켜면 자동 시작(정지를 누르지 않았다면)
- 제조사 절전 기능이 끄지 않게: 설정 → 앱 → 옷장 조명 → 배터리 → 제한 없음. 폰은 충전기에 꽂아 둠

## 설치·사용
1. APK 설치(출처를 알 수 없는 앱 허용)
2. 앱에서 파이 주소, `pi_stream` 키(파이의 `~/fitmate/pi_stream_key.txt`) → **시작**, 알림 허용
   - 같은 와이파이: `fitmate-pi.local` 또는 파이 IP
   - USB로 파이에 연결: 폰 USB 디버깅 켜고 파이에서 `adb reverse tcp:8091 tcp:8091` → 주소 `127.0.0.1`

## 빌드 (Android Studio 또는 명령줄)
```
gradlew assembleDebug        → app/build/outputs/apk/debug/app-debug.apk
```
JDK 17 이상(`JAVA_HOME`, Android Studio의 `jbr` 가능), Android SDK 36(`local.properties`의 `sdk.dir`, Android Studio가 만들어 줌).
의존성은 OkHttp(웹소켓) 하나. 코드: `LightService.java`(연결·후레쉬), `MainActivity.java`(주소·키·시작/정지), `Boot.java`(재부팅 후 시작).
