# Hospital Insight Windows PowerShell 一键启动脚本
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Join-Path $Root "backend"
$FrontendDir = Join-Path $Root "frontend"

Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  Hospital Insight 本地开发环境启动中..." -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan

if (-not (Test-Path (Join-Path $BackendDir ".venv\Scripts\python.exe"))) {
    Write-Host "[1/2] 初始化后端 Python 3.12 虚拟环境..." -ForegroundColor Yellow
    Push-Location $BackendDir
    uv venv --python 3.12 .venv
    uv pip install --python .venv\Scripts\python.exe -r requirements.txt
    Pop-Location
}

if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
    Write-Host "[2/2] 安装前端依赖..." -ForegroundColor Yellow
    Push-Location $FrontendDir
    npm install
    Pop-Location
}

Write-Host "启动后端 FastAPI (http://127.0.0.1:8000)..." -ForegroundColor Green
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$BackendDir'; .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload"

Write-Host "启动前端 Vite (http://127.0.0.1:5173)..." -ForegroundColor Green
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$FrontendDir'; npm run dev"

Write-Host ""
Write-Host "启动指令已发出：" -ForegroundColor Cyan
Write-Host "  前端页面：http://127.0.0.1:5173"
Write-Host "  后端健康检查：http://127.0.0.1:8000/health"
Write-Host "  后端 API 文档：http://127.0.0.1:8000/docs"
