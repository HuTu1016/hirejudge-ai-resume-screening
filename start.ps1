<#
.SYNOPSIS
  智筛 (HireJudge) 本地开发与答辩一键启动脚本（Docker PG+Redis + FastAPI + Vite）
.USAGE
  powershell -ExecutionPolicy Bypass -File .\start.ps1
#>
$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RootDir

Write-Host "=== [1/4] 检查并启动 Docker 数据库 (PostgreSQL 16 pgvector + Redis 7) ===" -ForegroundColor Cyan
docker compose up -d

Write-Host "=== [2/4] 等待 PostgreSQL 与 Redis 就绪 ===" -ForegroundColor Cyan
$maxWait = 30
for ($i = 0; $i -lt $maxWait; $i++) {
    $pgReady = docker exec hirejudge-postgres pg_isready -U hirejudge -d hirejudge 2>$null
    $redisReady = docker exec hirejudge-redis redis-cli ping 2>$null
    if ($LASTEXITCODE -eq 0 -and $pgReady -match "accepting connections" -and $redisReady -match "PONG") {
        Write-Host "PostgreSQL 与 Redis 已就绪。" -ForegroundColor Green
        break
    }
    Start-Sleep -Seconds 1
}

if (-not (Test-Path "$RootDir\backend\.env")) {
    Write-Warning "未检测到 backend\.env，已从 .env.example 复制模板，请及时填入 API Key 与管理员密码！"
    Copy-Item "$RootDir\backend\.env.example" "$RootDir\backend\.env"
}

if (-not (Test-Path "$RootDir\frontend\node_modules")) {
    Write-Host "=== 检测到首次拉取代码，正在安装前端依赖 (npm ci) ===" -ForegroundColor Cyan
    Push-Location "$RootDir\frontend"
    try {
        npm ci --no-audit --no-fund
        if ($LASTEXITCODE -ne 0) { throw "前端依赖安装失败，请检查 Node.js (建议 >= 20) 环境。" }
    } finally {
        Pop-Location
    }
}

Write-Host "=== [3/4] 启动 FastAPI 后端服务 (http://127.0.0.1:8000) ===" -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$RootDir\backend'; uv run uvicorn main:app --host 127.0.0.1 --port 8000 --loop core.loops:selector_loop_factory"

Write-Host "=== [4/4] 启动 React 18 前端工作台 (http://127.0.0.1:5173) ===" -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$RootDir\frontend'; npm run dev -- --host 127.0.0.1 --port 5173"

Write-Host ""
Write-Host "智筛 (HireJudge) 已启动完成：" -ForegroundColor Green
Write-Host "  - 3D 官网首页：http://127.0.0.1:5173/"
Write-Host "  - 智能筛选工作台：http://127.0.0.1:5173/workbench"
Write-Host "  - 后端健康监控：http://127.0.0.1:8000/api/v1/health"
Write-Host "  - HR 管理员账号：请在 backend\.env 中查看或修改 ADMIN_USERNAME / ADMIN_PASSWORD"
Write-Host "  - 停止服务请运行：.\stop.ps1"
