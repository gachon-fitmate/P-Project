# 서비스를 모두 켠다: 추천 API, 옷 등록·LED, 사이트(https), 파이가 설정돼 있으면 문 카메라 판정. Ctrl+C 로 모두 끈다
#   powershell -ExecutionPolicy Bypass -File run.ps1 [-Port 8000] [-View] [-NoDb]
#   -View: 두 카메라와 판정을 보는 화면(http://localhost:8095)도 켠다.  -NoDb: 팀 DB 에 쓰지 않는 시험
param([int]$Port = 8000, [switch]$View, [switch]$NoDb)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
foreach ($f in '.env', 'private\site_key.txt', '.venv\Scripts\python.exe', '.venv_cam\Scripts\python.exe', 'ClosetVoice\web\node_modules') {
    if (-not (Test-Path $f)) { throw "$f 이(가) 없습니다. 먼저 setup.ps1 을 실행하세요." }
}
$cert = 'ClosetVoice\web\node_modules\.vite\basic-ssl\_cert.pem'  # 처음 켤 때 생긴 인증서. npm ci 를 하면 지워지므로 따로 둔다
if ((Test-Path $cert) -and -not (Test-Path private\site_cert.pem)) { Copy-Item $cert private\site_cert.pem }
$env:PYTHONUTF8 = '1'
if (-not $env:LANGFUSE_TRACING_ENABLED) { $env:LANGFUSE_TRACING_ENABLED = 'true' }  # .env 에 Langfuse 키가 없으면 기록하지 않는다 (app_tracing.py)
# NVIDIA 그래픽카드가 있으면 감지 모델도 거기서 돌린다. 없으면 OpenVINO(인텔 내장 그래픽이나 CPU)
.venv_cam\Scripts\python.exe -c "import sys, torch; sys.exit(not torch.cuda.is_available())"
if ($LASTEXITCODE -eq 0) { $env:FITMATE_OV = '0' }

$options = @('--port', $Port, '--key-file', 'private\site_key.txt', '--chroma', 'private\chroma')
if ($NoDb) { $options += '--no-db' }
if (Test-Path private\demo) { $options += '--demo', 'private\demo' }
if ((Test-Path private\pi_host.txt) -and (Test-Path private\pi_stream_key.txt)) {
    $stream = "http://$((Get-Content private\pi_host.txt -Raw).Trim()):8090/stream?key=$((Get-Content private\pi_stream_key.txt -Raw).Trim())"
    $options += '--pi', $stream
    if ($View) { Start-Process -WorkingDirectory ClosetCam .venv_cam\Scripts\python.exe -ArgumentList 'closet_view.py', "`"$stream`"" }
} else { Write-Host '파이가 설정돼 있지 않아 문 카메라 판정 없이 켭니다 (pi_install.ps1).' -ForegroundColor Yellow }

$ip = (Get-NetRoute -DestinationPrefix 0.0.0.0/0 | Sort-Object { $_.RouteMetric + $_.InterfaceMetric } | Select-Object -First 1 | Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue).IPAddress
Write-Host "주소: https://${ip}:$Port/?key=<private\site_key.txt 의 값>   (처음 한 번 인증서 경고가 나오면 고급 → 계속)" -ForegroundColor Green
.venv_cam\Scripts\python.exe ClosetVoice\run.py @options
