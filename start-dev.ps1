$ErrorActionPreference = "Stop"
Write-Host "Menjalankan Backend FastAPI (http://localhost:8000) dan Frontend Next.js (http://localhost:3000)..." -ForegroundColor Cyan

Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$PSScriptRoot'; backend\.venv\Scripts\uvicorn.exe app.main:app --app-dir backend --host 127.0.0.1 --port 8000"

$frontendCmd = "Set-Location '$PSScriptRoot\frontend'; if (-not (Test-Path '.next\BUILD_ID')) { npm run build }; npm run start"
Start-Process powershell -ArgumentList "-NoExit", "-Command", $frontendCmd
