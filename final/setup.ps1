# 새 PC 준비: 모델 받기, 파이썬 환경 2개, 사이트 패키지, 사이트 key, 옷 검색 목록. 다시 실행해도 된다
#   powershell -ExecutionPolicy Bypass -File setup.ps1
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$env:PYTHONUTF8 = '1'
function Step($text) { Write-Host "`n== $text" -ForegroundColor Cyan }
function Check($what) { if ($LASTEXITCODE) { throw "$what 실패 (종료 코드 $LASTEXITCODE). 위의 오류를 고치고 다시 실행하세요." } }

Step '필요한 프로그램'
$need = [ordered]@{ git = 'Git.Git'; 'git-lfs' = 'GitHub.GitLFS'; uv = 'astral-sh.uv'; node = 'OpenJS.NodeJS.LTS' }
$missing = $need.Keys | Where-Object { -not (Get-Command $_ -ErrorAction SilentlyContinue) }
if ($missing) {
    $missing | ForEach-Object { Write-Host "  winget install $($need[$_])" -ForegroundColor Yellow }
    throw '위 명령으로 설치하고 PowerShell 을 새로 연 뒤 다시 실행하세요.'
}

Step '모델 받기 (Git LFS, 약 850 MB)'
git lfs install --local; Check 'git lfs install'
git lfs pull --include 'final/ClosetCam/match/*.pt'; Check 'git lfs pull'
if ((Get-Item ClosetCam\match\match_dino.pt).Length -lt 1MB) { throw '모델이 받아지지 않았습니다 (LFS 주소 파일만 있음).' }
Copy-Item ClosetCam\match\yoloe-11s-seg.pt vision_model1\ -Force  # 등록 화면도 같은 모델을 쓴다

Step '비밀 파일'
New-Item -ItemType Directory -Force private | Out-Null
if (-not (Test-Path .env)) { Copy-Item .env.example .env; Write-Host '  .env 를 새로 만들었습니다. 값을 채워야 합니다.' -ForegroundColor Yellow }
if (-not (Test-Path private\site_key.txt)) {
    $bytes = New-Object byte[] 18
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    [IO.File]::WriteAllText("$PSScriptRoot\private\site_key.txt", [Convert]::ToBase64String($bytes).Replace('+', '-').Replace('/', '_'))
    Write-Host '  사이트 key 를 새로 만들었습니다: private\site_key.txt'
}

Step '파이썬 1: 옷장·추천·비서 API (3.14, .venv)'
uv sync --locked --no-dev; Check 'uv sync'

Step '파이썬 2: 카메라 모델·옷 등록 (3.12, .venv_cam). NVIDIA 그래픽카드가 있으면 GPU 용으로 설치'
if (-not (Test-Path .venv_cam\Scripts\python.exe)) { uv venv --no-project --python 3.12 .venv_cam; Check 'uv venv' }
uv pip install --python .venv_cam\Scripts\python.exe --torch-backend auto -r requirements-cam.txt; Check '패키지 설치'
.venv_cam\Scripts\python.exe -c "import torch; print('  torch', torch.__version__, '| GPU:', torch.cuda.get_device_name(0) if torch.cuda.is_available() else '없음(CPU)')"; Check 'torch'

Step '사이트 패키지'
Push-Location ClosetVoice\web
npm ci --no-fund --no-audit; $code = $LASTEXITCODE
Pop-Location
if ($code) { throw "npm ci 실패 (종료 코드 $code)" }
if (Test-Path private\site_cert.pem) {  # 옛 PC의 인증서를 이어 쓰면 이미 설치한 앱이 경고를 띄우지 않는다
    New-Item -ItemType Directory -Force ClosetVoice\web\node_modules\.vite\basic-ssl | Out-Null
    Copy-Item private\site_cert.pem ClosetVoice\web\node_modules\.vite\basic-ssl\_cert.pem -Force
}

Step '옷 검색 목록 (팀 DB 의 옷 설명 → private\chroma, OpenAI 임베딩 요금 약간)'
$blank = @('SUPABASE_URL', 'SUPABASE_KEY', 'IMPORT_USER_ID', 'OPENAI_API_KEY') | Where-Object { -not (Select-String -Path .env -Pattern "^\s*$_\s*=\s*\S" -Quiet) }
if ($blank) {
    Write-Host "`n.env 에서 비어 있는 값: $($blank -join ', ')" -ForegroundColor Yellow
    Write-Host '값을 채운 뒤 이 스크립트를 한 번 더 실행하세요. 나머지 설치는 끝났습니다.' -ForegroundColor Yellow
    exit 2
}
$env:CHROMA_PATH = "$PSScriptRoot\private\chroma"; $env:LANGFUSE_TRACING_ENABLED = 'false'; $env:LANGSMITH_TRACING = 'false'
.venv\Scripts\python.exe -m DataBase.Scripts.insertion_chroma; Check '검색 목록'

Write-Host "`n준비 끝. 다음: pi_install.ps1 (파이) 또는 run.ps1 (실행)" -ForegroundColor Green
