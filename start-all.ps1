Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "   Starting QuantPilot AI v2.1 (Dual Mode Development)    " -ForegroundColor Green
Write-Host "==========================================================" -ForegroundColor Cyan

# 1. Start Backend in separate job/window
Write-Host "[1/2] Launching FastAPI Backend on http://127.0.0.1:8000..." -ForegroundColor Yellow
$backendJob = Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$PSScriptRoot\backend'; python -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload" -PassThru

Start-Sleep -Seconds 2

# 2. Start Frontend Next.js
Write-Host "[2/2] Launching Next.js Frontend on http://localhost:3000..." -ForegroundColor Yellow
$frontendJob = Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$PSScriptRoot\frontend'; npm run dev" -PassThru

Write-Host "QuantPilot AI Services running:" -ForegroundColor Green
Write-Host " - Frontend UI: http://localhost:3000" -ForegroundColor Cyan
Write-Host " - Backend API: http://127.0.0.1:8000" -ForegroundColor Cyan
Write-Host " - API Docs:    http://127.0.0.1:8000/docs" -ForegroundColor Cyan
