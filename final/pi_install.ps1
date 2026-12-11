# 라즈베리파이 5 준비: 프로그램·모델 복사, 환경 설치, 서버 주소와 key, 켜면 저절로 시작, ESP32 펌웨어. 다시 실행해도 된다
#   powershell -ExecutionPolicy Bypass -File pi_install.ps1 [-Pi fitmate-admin@fitmate-pi.local] [-Server <이 PC 주소>] [-FlashEsp 2pin|neopixel]
# 파이와 이 PC가 서로 닿는 네트워크여야 한다. 처음에는 파이 비밀번호를 직접 입력한다
param([string]$Pi = 'fitmate-admin@fitmate-pi.local', [string]$Server = '', [ValidateSet('', '2pin', 'neopixel')][string]$FlashEsp = '')
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not (Test-Path private\site_key.txt)) { throw '먼저 setup.ps1 을 실행하세요.' }
if (-not $Server) {
    $Server = (Get-NetRoute -DestinationPrefix 0.0.0.0/0 | Sort-Object { $_.RouteMetric + $_.InterfaceMetric } | Select-Object -First 1 | Get-NetIPAddress -AddressFamily IPv4).IPAddress
}
if ($Server -notmatch '^[\w.-]+$') { throw "서버 주소가 이상합니다: $Server" }
function Remote($command) { ssh $Pi $command; if ($LASTEXITCODE) { throw "파이에서 실패: $command" } }
function Send($files, $to) { scp -q @files "${Pi}:fitmate/$to"; if ($LASTEXITCODE) { throw "파이로 복사 실패: $to" } }

Write-Host '== 접속 (이 PC의 ssh 키 등록)' -ForegroundColor Cyan
ssh -o BatchMode=yes -o ConnectTimeout=8 $Pi 'true'
if ($LASTEXITCODE) {
    powershell -ExecutionPolicy Bypass -File ClosetCam\pi\key_setup.ps1 -Pi $Pi
    Remote 'true'
}

Write-Host '== 프로그램과 모델 복사' -ForegroundColor Cyan
Remote 'mkdir -p fitmate/tools fitmate/incam/models fitmate/esp/2pin fitmate/esp/neopixel fitmate/logs'
$pi5 = 'ClosetCam\pi'
Send @("$pi5\pi_stream.py", "$pi5\incam_events.py", "$pi5\pair_log.py", "$pi5\setup.sh", 'ClosetCam\pi_cam.py', 'ClosetCam\pi_led.py') ''
Send @("$pi5\run_here.sh", "$pi5\restart_here.sh", "$pi5\boot.sh", "$pi5\run_led.sh", "$pi5\flash_esp.sh", "$pi5\add_school_wifi.sh") 'tools/'
$incam = 'ClosetCam\models\incam'
Send @("$incam\hanger_runtime.py", "$incam\hanger_pi.py", "$incam\door_sensor.py", "$incam\hanger_pi.json") 'incam/'
Send @("$incam\models\detect5.pt", "$incam\models\classify-3.pt") 'incam/models/'
Send @("$incam\hanger_live_slots.json") 'incam/slots.new'
Remote 'cd fitmate/incam && if [ -e hanger_live_slots.json ]; then rm slots.new; else mv slots.new hanger_live_slots.json; fi'  # 파이에서 다시 그린 칸은 지우지 않는다
Send @('ClosetCam\esp_led_2pin\main.py') 'esp/2pin/'
Send @('ClosetCam\esp_led\main.py') 'esp/neopixel/'
Send @('private\site_key.txt') 'camweb_key.txt'
Remote "chmod 600 fitmate/camweb_key.txt; echo $Server > fitmate/led_server.txt"

Write-Host '== 파이 환경 (처음 한 번, 10분쯤)' -ForegroundColor Cyan
Remote 'if [ ! -e fitmate/.setup-ok ]; then bash fitmate/setup.sh && touch fitmate/.setup-ok; fi'
if ($FlashEsp) {
    Write-Host "== ESP32 펌웨어 ($FlashEsp)" -ForegroundColor Cyan
    Remote "bash fitmate/tools/flash_esp.sh $FlashEsp"
}

Write-Host '== 시작 (파이를 켤 때마다 저절로 시작하게 등록)' -ForegroundColor Cyan
Remote "(crontab -l 2>/dev/null | grep -v tools/boot.sh; echo '@reboot bash `$HOME/fitmate/tools/boot.sh') | crontab -"
Remote 'cd fitmate && bash tools/restart_here.sh; bash tools/run_led.sh; for i in $(seq 30); do [ -s pi_stream_key.txt ] && exit 0; sleep 1; done; echo pi_stream_key.txt 가 생기지 않았습니다. logs/pi_stream.log 를 보세요; exit 1'
scp -q "${Pi}:fitmate/pi_stream_key.txt" private\pi_stream_key.txt
if ($LASTEXITCODE) { throw '파이의 stream key 를 받지 못했습니다.' }
[IO.File]::WriteAllText("$PSScriptRoot\private\pi_host.txt", ($Pi -split '@')[-1])
Write-Host "`n파이 준비 끝. LED 서버 주소: $Server. 다음: run.ps1 -View" -ForegroundColor Green
