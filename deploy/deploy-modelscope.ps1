<#
.SYNOPSIS
    智筛 HireJudge 本地一键同步并部署至魔搭社区创空间（ModelScope Studio）。
.DESCRIPTION
    1. 可选执行前端 TypeScript/Vite 构建门禁；
    2. 通过 git archive 导出纯净受控代码（自动剔除 .env / tests / 本地临时文件）推送到魔搭 master；
    3. 调用魔搭官方 OpenAPI 触发云端 Docker 增量构建并轮询运行状态与 /api/v1/health 探活；
    4. 退出时自动清理临时目录，绝不将 Access Token 写入本地仓库 .git/config。
.EXAMPLE
    $env:MODELSCOPE_API_KEY = "ms-xxxx"
    .\deploy\deploy-modelscope.ps1
#>
[CmdletBinding()]
param(
    [string]$Studio = "ruijiegao/hirejudge",
    [string]$HostUrl = "https://ruijiegao-hirejudge.ms.show",
    [switch]$SkipFrontendBuild,
    [switch]$NoWait
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path

$Token = $env:MODELSCOPE_API_KEY
if ([string]::IsNullOrWhiteSpace($Token)) {
    $sec = Read-Host -Prompt "请输入魔搭 Access Token (MODELSCOPE_API_KEY，输入不回显)" -AsSecureString
    $bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
    try {
        $Token = [System.Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)
    } finally {
        [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    }
}
if ([string]::IsNullOrWhiteSpace($Token)) {
    throw "未提供 MODELSCOPE_API_KEY，已取消部署。"
}

# 1. 前端本地构建门禁
if (-not $SkipFrontendBuild) {
    Write-Host "[1/4] 校验前端 TypeScript 与 Vite 构建..." -ForegroundColor Cyan
    Push-Location (Join-Path $RepoRoot "frontend")
    try {
        npm run build
        if ($LASTEXITCODE -ne 0) { throw "前端构建失败，已终止发布。" }
    } finally {
        Pop-Location
    }
} else {
    Write-Host "[1/4] 已跳过本地前端构建门禁 (-SkipFrontendBuild)" -ForegroundColor Yellow
}

# 2. 使用 git archive 同步纯净源码至魔搭创空间 master
$StageDir = Join-Path ([System.IO.Path]::GetTempPath()) ("hirejudge-ms-deploy-" + [System.Guid]::NewGuid().ToString("N").Substring(0, 8))
$RemoteUrl = "https://oauth2:$Token@www.modelscope.cn/studios/$Studio.git"

try {
    Write-Host "[2/4] 同步纯净代码至魔搭创空间 ($Studio)..." -ForegroundColor Cyan
    git clone $RemoteUrl $StageDir 2>&1 | ForEach-Object { $_ -replace 'ms-[a-f0-9-]+', '<REDACTED>' } | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "克隆魔搭创空间仓库失败，请核对 MODELSCOPE_API_KEY。" }

    foreach ($p in @("backend", "frontend", "Dockerfile", ".dockerignore")) {
        $target = Join-Path $StageDir $p
        if (Test-Path $target) { Remove-Item -Recurse -Force $target }
    }

    git -C $RepoRoot archive HEAD Dockerfile .dockerignore backend frontend | tar -x -C $StageDir
    $testsDir = Join-Path $StageDir "backend\tests"
    if (Test-Path $testsDir) { Remove-Item -Recurse -Force $testsDir }

    $leakedEnv = Get-ChildItem -Recurse -Force $StageDir -Filter "*.env*" | Where-Object { $_.Name -notlike "*.example" }
    if ($leakedEnv.Count -gt 0) {
        throw "安全门禁拦截：检测到 $($leakedEnv.Count) 个非示例 .env 文件，已中止推送！"
    }

    git -C $StageDir add -A
    $diffStatus = git -C $StageDir status --porcelain
    if (-not [string]::IsNullOrWhiteSpace($diffStatus)) {
        $sha = (git -C $RepoRoot rev-parse --short HEAD).Trim()
        git -C $StageDir commit -m "deploy(local): sync HEAD ($sha)" | Out-Null
        git -C $StageDir push origin master 2>&1 | ForEach-Object { $_ -replace 'ms-[a-f0-9-]+', '<REDACTED>' }
        if ($LASTEXITCODE -ne 0) { throw "推送魔搭仓库失败。" }
        Write-Host "已推送最新提交 ($sha) 至魔搭 master。" -ForegroundColor Green
    } else {
        Write-Host "魔搭仓库代码与当前 HEAD 一致，跳过推送，直接触发重建。" -ForegroundColor Yellow
    }
} finally {
    if (Test-Path $StageDir) { Remove-Item -Recurse -Force $StageDir }
}

# 3. 通过魔搭 OpenAPI 触发云端部署
Write-Host "[3/4] 调用魔搭 OpenAPI 触发云端 Docker 部署..." -ForegroundColor Cyan
$ApiBase = "https://modelscope.cn/openapi/v1/studios/$Studio"
$Headers = @{
    Authorization  = "Bearer $Token"
    "Content-Type" = "application/json"
}
$DeployResp = Invoke-RestMethod -Uri "$ApiBase/deploy" -Method Post -Headers $Headers -Body "{}" -TimeoutSec 30
Write-Host ("已触发部署，当前状态: " + $DeployResp.data.status) -ForegroundColor Green

if ($NoWait) {
    Write-Host "已指定 -NoWait，部署将在魔搭云端继续执行：$HostUrl" -ForegroundColor Yellow
    exit 0
}

# 4. 轮询等待 Running 并执行 /api/v1/health 线上探活
Write-Host "[4/4] 等待云端构建并执行健康探活..." -ForegroundColor Cyan
$Deadline = (Get-Date).AddMinutes(10)
$LastStatus = ""
while ((Get-Date) -lt $Deadline) {
    Start-Sleep -Seconds 15
    $Info = (Invoke-RestMethod -Uri $ApiBase -Method Get -Headers $Headers -TimeoutSec 20).data
    if ($Info.status -ne $LastStatus) {
        Write-Host ("  -> [" + (Get-Date -Format "HH:mm:ss") + "] 状态: " + $Info.status)
        $LastStatus = $Info.status
    }
    if ($Info.status -eq "Running") { break }
    if ($Info.status -in @("Failed", "BuildFailed", "DeployFailed", "Error")) {
        throw "魔搭云端部署失败（状态：$($Info.status)），请在控制台查看构建/运行日志。"
    }
}

if ($LastStatus -ne "Running") {
    throw "等待云端启动超时（10 分钟）。"
}

$Ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
for ($i = 1; $i -le 6; $i++) {
    try {
        $Health = Invoke-RestMethod -Uri "$HostUrl/api/v1/health" -Headers @{ "User-Agent" = $Ua } -TimeoutSec 25
        if ($Health.status -eq "ok" -and $Health.postgres.connected) {
            Write-Host "部署成功！线上健康检查已通过：$HostUrl" -ForegroundColor Green
            Write-Host ("访问地址：https://www.modelscope.cn/studios/$Studio?mode=full") -ForegroundColor Green
            exit 0
        }
    } catch {
        Write-Host "  探活第 $i 次重试中..."
    }
    Start-Sleep -Seconds 10
}
throw "容器已 Running，但 /api/v1/health 未返回 ok。"
