# One-command launcher for PodThai Studio (Windows PowerShell)
param(
    [switch]$OpenBrowser,
    [switch]$WithVoiceStudio
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot

Write-Host "==========================================================" -ForegroundColor DarkYellow
Write-Host "  PodThai Studio — Thai Paper-to-Podcast Generator" -ForegroundColor Yellow
Write-Host "==========================================================" -ForegroundColor DarkYellow

if ($WithVoiceStudio) {
    $vsExe = "C:\Projects\GO_ON\cutcut\tools\VoiceStudio\VoiceStudio.exe"
    if (Test-Path $vsExe) {
        $vsListening = Get-NetTCPConnection -LocalPort 3900 -State Listen -ErrorAction SilentlyContinue
        if (-not $vsListening) {
            Write-Host "Launching VoiceStudio (openbmb/VoxCPM2 on :3900)..." -ForegroundColor Magenta
            Start-Process -FilePath $vsExe
        } else {
            Write-Host "VoiceStudio already listening on :3900" -ForegroundColor Green
        }
    } else {
        Write-Host "VoiceStudio.exe not found at $vsExe (will use Edge-TTS fallback)" -ForegroundColor DarkGray
    }
}

Write-Host "Starting Backend (FastAPI on :8000) and Web Studio (Vite on :5173)..." -ForegroundColor Yellow

$BackendProc = Start-Process -FilePath "$Root\backend\.venv\Scripts\uvicorn.exe" `
    -ArgumentList "app.main:app", "--host", "127.0.0.1", "--port", "8000", "--reload" `
    -WorkingDirectory "$Root\backend" `
    -PassThru

$FrontendProc = Start-Process -FilePath "npm.cmd" `
    -ArgumentList "run", "dev" `
    -WorkingDirectory "$Root\frontend" `
    -PassThru

# Wait briefly until both services are listening
for ($i = 0; $i -lt 30; $i++) {
    $apiUp = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
    $webUp = Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue
    if ($apiUp -and $webUp) { break }
    Start-Sleep -Milliseconds 400
}

Write-Host ""
Write-Host "  Studio Web UI : http://localhost:5173" -ForegroundColor Green
Write-Host "  FastAPI Docs  : http://localhost:8000/docs" -ForegroundColor Cyan
Write-Host "  RSS Feed XML  : http://localhost:8000/api/rss.xml" -ForegroundColor Cyan
Write-Host "  Metrics       : http://localhost:8000/metrics" -ForegroundColor Cyan
Write-Host ""

if ($OpenBrowser) {
    Start-Process "http://localhost:5173"
}

Write-Host "Press Ctrl+C or close this window to stop both services." -ForegroundColor Yellow

try {
    Wait-Process -Id $BackendProc.Id, $FrontendProc.Id
} finally {
    if ($BackendProc -and !$BackendProc.HasExited) { Stop-Process -Id $BackendProc.Id -Force -ErrorAction SilentlyContinue }
    if ($FrontendProc -and !$FrontendProc.HasExited) { Stop-Process -Id $FrontendProc.Id -Force -ErrorAction SilentlyContinue }
}
