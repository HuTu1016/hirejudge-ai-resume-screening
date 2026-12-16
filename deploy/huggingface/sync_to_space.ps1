<#
.SYNOPSIS
  安全打包并一键推送 HireJudge 后端代码至 Hugging Face Docker Space（自动排除 .env 与本地缓存）。
.EXAMPLE
  .\deploy\huggingface\sync_to_space.ps1 -SpaceRepo "yourname/hirejudge-api" -HfToken "hf_xxx"
#>
param(
    [Parameter(Mandatory = $true)]
    [string]$SpaceRepo,

    [Parameter(Mandatory = $false)]
    [string]$HfToken = $env:HF_TOKEN,

    [switch]$DryRun
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$BackendDir = Join-Path $RepoRoot "backend"
$HfTemplateDir = $PSScriptRoot
$StageDir = Join-Path ([System.IO.Path]::GetTempPath()) ("hirejudge_hf_stage_" + [guid]::NewGuid().ToString("N").Substring(0, 8))

Write-Host "[1/4] 正在组装干净的 Hugging Face Space 构建目录: $StageDir"
New-Item -ItemType Directory -Path $StageDir -Force | Out-Null

try {
    # 仅复制运行时必须的后端源码与依赖锁文件，物理隔绝 .env / tests / uploads / __pycache__
    $DirsToCopy = @("agents", "api", "core", "db", "eval", "pipeline", "schemas", "static")
    $FilesToCopy = @("main.py", "pyproject.toml", "uv.lock")

    foreach ($d in $DirsToCopy) {
        $src = Join-Path $BackendDir $d
        if (Test-Path $src) {
            Copy-Item -Path $src -Destination (Join-Path $StageDir $d) -Recurse -Force
        }
    }
    foreach ($f in $FilesToCopy) {
        Copy-Item -Path (Join-Path $BackendDir $f) -Destination (Join-Path $StageDir $f) -Force
    }

    # 清理任何嵌套 __pycache__ / *.pyc / .env* 文件
    Get-ChildItem -Path $StageDir -Recurse -Force -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
    Get-ChildItem -Path $StageDir -Recurse -Force -File -Include "*.pyc","*.pyo",".env",".env.*" | Remove-Item -Force

    # 放入 HF Space 专用 Dockerfile 与 YAML Frontmatter README.md
    Copy-Item -Path (Join-Path $HfTemplateDir "Dockerfile") -Destination (Join-Path $StageDir "Dockerfile") -Force
    Copy-Item -Path (Join-Path $HfTemplateDir "README.md") -Destination (Join-Path $StageDir "README.md") -Force

    # 安全复检：确保无任何 .env 文件混入
    $leakedEnv = Get-ChildItem -Path $StageDir -Recurse -Force -File -Filter ".env*"
    if ($leakedEnv) {
        throw "安全拦截：检测到未排除的敏感文件 $($leakedEnv.FullName)"
    }

    $fileCount = (Get-ChildItem -Path $StageDir -Recurse -File).Count
    Write-Host "[2/4] 打包校验通过，共 $fileCount 个纯净文件（零 .env 泄露）。"

    if ($DryRun) {
        Write-Host "[DryRun] 演练完成，未执行远端推送。临时目录保留供检查: $StageDir"
        return
    }

    if ([string]::IsNullOrWhiteSpace($HfToken)) {
        throw "未提供 Hugging Face Write Token。请传入 -HfToken 或设置环境变量 HF_TOKEN。"
    }

    Write-Host "[3/4] 初始化 Git 提交并推送至 https://huggingface.co/spaces/$SpaceRepo ..."
    Push-Location $StageDir
    try {
        git init -b main | Out-Null
        git config user.name "HireJudge Deploy Bot"
        git config user.email "deploy@hirejudge.local"
        git add .
        git commit -m "chore(deploy): sync HireJudge backend to Hugging Face Space" | Out-Null

        $encodedToken = [System.Uri]::EscapeDataString($HfToken.Trim())
        $remoteUrl = "https://user:$encodedToken@huggingface.co/spaces/$SpaceRepo"
        git push --force $remoteUrl main:main
        if ($LASTEXITCODE -ne 0) {
            throw "git push 至 Hugging Face Space 失败，请确认 Space 已创建且 Token 具备 Write 权限。"
        }
    } finally {
        Pop-Location
    }

    Write-Host "[4/4] 推送成功！请前往 https://huggingface.co/spaces/$SpaceRepo 查看构建日志并在 Settings -> Secrets 核对环境变量。"
} finally {
    if (-not $DryRun -and (Test-Path $StageDir)) {
        Remove-Item -Path $StageDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}
