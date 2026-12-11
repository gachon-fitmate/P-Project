# 태블릿 앱(거울 + 옷장)과 천장 조명 앱을 만든다. Android Studio(JDK 포함)와 Android SDK 36 이 필요하다
#   powershell -ExecutionPolicy Bypass -File build_app.ps1 -Server <이 서버 주소>[:8000]   주소와 key 를 넣은 앱: 켜면 실제 옷장이 열린다
#   ... -Server <주소> -OwnCloset     설치한 기기마다 빈 옷장이 새로 생기는 앱 (key 는 들어가지 않는다)
#   ... -Light                        옷장 천장 조명(폰 후레쉬) 앱
# 결과는 private\ 에 생긴다. key 가 든 앱을 가진 사람은 누구나 실제 옷장을 열 수 있으니 공개된 곳에 올리지 않는다
param([string]$Server = '', [switch]$OwnCloset, [switch]$Light)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not $env:JAVA_HOME) { $env:JAVA_HOME = "$env:ProgramFiles\Android\Android Studio\jbr" }
if (-not $env:ANDROID_HOME) { $env:ANDROID_HOME = "$env:LOCALAPPDATA\Android\Sdk" }
if (-not (Test-Path "$env:JAVA_HOME\bin\java.exe")) { throw 'JDK 가 없습니다: winget install Google.AndroidStudio 후 한 번 실행해 SDK 를 받으세요.' }
if (-not (Test-Path "$env:ANDROID_HOME\platforms\android-36")) { throw 'Android SDK 36 이 없습니다: Android Studio → SDK Manager → Android 16 (API 36)' }
New-Item -ItemType Directory -Force private | Out-Null
$options = @('--console=plain', '-q', 'assembleDebug')
if (Test-Path private\debug.keystore) {  # 옛 PC의 서명을 이어 쓰면 지우지 않고 업데이트로 설치된다
    $options += "-Pandroid.injected.signing.store.file=$PSScriptRoot\private\debug.keystore", '-Pandroid.injected.signing.store.password=android',
        '-Pandroid.injected.signing.key.alias=androiddebugkey', '-Pandroid.injected.signing.key.password=android'
}
if ($Light) { $project, $out = 'ClosetLight', 'closet-light.apk' }
else {
    if (-not $Server) { throw '-Server <서버 주소> 가 필요합니다.' }
    if ($Server -notmatch ':\d+$') { $Server += ':8000' }
    $project = 'ClosetVoice\android'
    $options += "-PclosetHost=$Server", "-PclosetKeyFile=$PSScriptRoot\private\site_key.txt"
    if ($OwnCloset) { $out = 'fitmate-own-closet.apk' } else { $out = 'fitmate.apk'; $options += '-PclosetMain' }
    $cert = @("$PSScriptRoot\private\site_cert.pem", "$PSScriptRoot\ClosetVoice\web\node_modules\.vite\basic-ssl\_cert.pem") | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($cert) { $options += "-PclosetCertFile=$cert" } else { Write-Host '사이트를 한 번도 켜지 않아 인증서 없이 만듭니다. 앱이 처음 본 인증서를 기억합니다.' -ForegroundColor Yellow }
}
Push-Location $project
.\gradlew.bat @options; $code = $LASTEXITCODE
Pop-Location
if ($code) { throw "앱 빌드 실패 (종료 코드 $code)" }
Copy-Item "$project\app\build\outputs\apk\debug\app-debug.apk" "private\$out" -Force
Write-Host "만든 앱: private\$out" -ForegroundColor Green
