# PowerShell script to start Backend API, Worker, and Frontend in separate windows
Write-Host "====================================================" -ForegroundColor Cyan
Write-Host "  Starting AI Comic Translator (M1 Development)" -ForegroundColor Cyan
Write-Host "====================================================" -ForegroundColor Cyan

$root = $PSScriptRoot
$venvPy = Join-Path $root "backend\.venv\Scripts\python.exe"
$pyExe = if (Test-Path $venvPy) { "`"$venvPy`"" } else { "python" }

# Check if Windows Terminal (wt.exe) is available
$hasWT = (Get-Command wt.exe -ErrorAction SilentlyContinue) -ne $null

if ($hasWT) {
    Write-Host "[Mode: Windows Terminal] Launching tabs in Windows Terminal..." -ForegroundColor Green
    Start-Process wt.exe -ArgumentList "-w 0 nt -d `"$root\backend`" --title `"Backend API`" powershell -NoExit -Command `"& '$root\disable_quickedit.ps1'; & $pyExe -m alembic upgrade head; & $pyExe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload`" ; nt -d `"$root\backend`" --title `"Worker Process`" powershell -NoExit -Command `"& '$root\disable_quickedit.ps1'; & $pyExe -m app.pipeline.worker`" ; nt -d `"$root\frontend`" --title `"Frontend Vite`" powershell -NoExit -Command `"npm.cmd run dev`""
} else {
    Write-Host "[Mode: Standalone PowerShell] Launching 3 separate windows with per-session QuickEdit disabled..." -ForegroundColor Yellow

    # 1. Start Backend FastAPI
    Write-Host "[1/3] Starting Backend API on http://127.0.0.1:8000 ..." -ForegroundColor Green
    Start-Process powershell -ArgumentList "-NoExit", "-Command", "& '$root\disable_quickedit.ps1'; cd '$root\backend'; & $pyExe -m alembic upgrade head; & $pyExe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload"

    # 2. Start Background Worker
    Write-Host "[2/3] Starting Background Worker Process ..." -ForegroundColor Yellow
    Start-Process powershell -ArgumentList "-NoExit", "-Command", "& '$root\disable_quickedit.ps1'; cd '$root\backend'; & $pyExe -m app.pipeline.worker"

    # 3. Start Frontend Vite
    Write-Host "[3/3] Starting Frontend Vite on http://localhost:5173 ..." -ForegroundColor Magenta
    Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$root\frontend'; npm.cmd run dev"
}

Write-Host "`nAll 3 processes launched! You can monitor each in its dedicated terminal." -ForegroundColor Green
Write-Host "Manual worker command (from repo root): cd backend; .\.venv\Scripts\python.exe -m app.pipeline.worker" -ForegroundColor DarkGray
Write-Host "Note: QuickEdit mode was disabled locally for these console sessions via SetConsoleMode (no registry change)." -ForegroundColor Cyan
Write-Host "Open http://localhost:5173 in your browser." -ForegroundColor Cyan
