<#
.SYNOPSIS
  智筛 (HireJudge) 本地开发一键停止脚本（可选同时停止 Docker 容器）
.USAGE
  .\stop.ps1            # 停止前后端本地进程
  .\stop.ps1 -StopDb    # 同时停止 PostgreSQL 与 Redis 容器
#>
param(
    [switch]$StopDb
)

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "正在停止本地 FastAPI (8000) 与 Vite (5173) 进程..." -ForegroundColor Cyan
foreach ($port in @(8000, 5173)) {
    $conns = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    foreach ($c in $conns) {
        if ($c.OwningProcess -gt 0) {
            Stop-Process -Id $c.OwningProcess -Force -ErrorAction SilentlyContinue
            Write-Host "  已停止监听端口 $port 的进程 PID=$($c.OwningProcess)" -ForegroundColor Yellow
        }
    }
}

if ($StopDb) {
    Set-Location $RootDir
    docker compose down
    Write-Host "已停止 PostgreSQL 与 Redis 容器。" -ForegroundColor Green
} else {
    Write-Host "Docker 数据库容器保持运行（如需一并停止请运行 .\stop.ps1 -StopDb）。" -ForegroundColor Green
}
