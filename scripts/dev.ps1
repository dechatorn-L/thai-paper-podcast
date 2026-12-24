# One-command local development launcher for PodThai Studio (Windows PowerShell)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot

Write-Host "Starting PodThai Studio Backend (FastAPI on :8000) and Frontend (Vite on :5173)..." -ForegroundColor Yellow

$BackendProc = Start-Process -FilePath "$Root\backend\.venv\Scripts\uvicorn.exe" `
    -ArgumentList "app.main:app", "--host", "127.0.0.1", "--port", "8000", "--reload" `
    -WorkingDirectory "$Root\backend" `
    -PassThru

$FrontendProc = Start-Process -FilePath "npm.cmd" `
    -ArgumentList "run", "dev" `
    -WorkingDirectory "$Root\frontend" `
    -PassThru

Write-Host ""
Write-Host "  Studio Web UI : http://localhost:5173" -ForegroundColor Green
Write-Host "  FastAPI Docs  : http://localhost:8000/docs" -ForegroundColor Cyan
Write-Host "  Metrics       : http://localhost:8000/metrics" -ForegroundColor Cyan
Write-Host ""
Write-Host "Press Ctrl+C to stop both services." -ForegroundColor Yellow

try {
    Wait-Process -Id $BackendProc.Id, $FrontendProc.Id
} finally {
    if (!$BackendProc.HasExited) { Stop-Process -Id $BackendProc.Id -Force }
    if (!$FrontendProc.HasExited) { Stop-Process -Id $FrontendProc.Id -Force }
}
