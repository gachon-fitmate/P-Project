# 카메라·파이·LED 없이 되는 시험을 모두 돌린다. 팀 DB 와 OpenAI 는 쓰지 않는다
#   powershell -ExecutionPolicy Bypass -File test.ps1
Set-Location $PSScriptRoot
$env:PYTHONUTF8 = '1'; $env:FITMATE_NO_DB = '1'; $env:LANGFUSE_TRACING_ENABLED = 'false'; $env:LANGSMITH_TRACING = 'false'
$cam = "$PSScriptRoot\.venv_cam\Scripts\python.exe"; $bad = @()
function Try-Test($name, $folder, $command) {
    Push-Location $folder
    $out = & $command[0] $command[1..99] 2>&1 | Out-String
    $ok = $LASTEXITCODE -eq 0
    Pop-Location
    Write-Host ("{0} {1}" -f $(if ($ok) { '통과' } else { '실패' }), $name) -ForegroundColor $(if ($ok) { 'Green' } else { 'Red' })
    if (-not $ok) { Write-Host $out; $script:bad += $name }
}
foreach ($t in 'test_db', 'test_live', 'test_pair', 'test_inside', 'test_incam_events', 'test_pi_cam', 'test_pi_stream', 'test_led_2pin') { Try-Test "ClosetCam/$t" ClosetCam @($cam, "$t.py") }
Try-Test '등록·LED·보관함 (hub)' . @($cam, 'ClosetVoice\test_hub.py', 'ClosetCam')
Try-Test '추천·비서' . @("$PSScriptRoot\.venv\Scripts\python.exe", '-m', 'unittest', 'ClosetVoice.test_assistant', 'ClosetVoice.test_picks')
Try-Test '화면' ClosetVoice\web @('node', 'node_modules\vitest\vitest.mjs', 'run')
if ($bad) { Write-Host "`n실패: $($bad -join ', ')" -ForegroundColor Red; exit 1 }
Write-Host "`n모두 통과" -ForegroundColor Green
