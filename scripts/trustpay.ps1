<#
.SYNOPSIS
    TRUSTPAY AI (M1 + M2) Windows PowerShell Automation CLI.
.DESCRIPTION
    Supports: setup, dev, seed, test, test-security, eval, demo, down
    Enforces isolated workspace caches/venvs and safe mock defaults by default.
    Works portably on any drive (A:, C:, D:, etc.) using repo-relative paths.
.EXAMPLE
    .\scripts\trustpay.ps1 setup
    .\scripts\trustpay.ps1 seed
    .\scripts\trustpay.ps1 test
    .\scripts\trustpay.ps1 dev
    .\scripts\trustpay.ps1 down
#>
[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet("setup", "dev", "seed", "test", "test-security", "eval", "demo", "down", "help")]
    [string]$Command = "help",
    [switch]$SkipBrowserInstall,
    [switch]$NoStart
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$AiDir = Join-Path $RepoRoot "services\ai"
$WebDir = Join-Path $RepoRoot "apps\web"

# Derive cache and runtime directories dynamically so the project can run on any drive
$DefaultCacheDir = if ($env:TRUSTPAY_CACHE_DIR) {
    $env:TRUSTPAY_CACHE_DIR
} else {
    Join-Path $RepoRoot ".cache"
}

$RuntimeDir = Join-Path $DefaultCacheDir "trustpay-runtime"
New-Item -ItemType Directory -Force -Path $RuntimeDir | Out-Null
$PidFile = Join-Path $RuntimeDir "pids.json"

function Set-SafeEnv {
    $binDir = Join-Path $DefaultCacheDir "bin"
    if (-not (Test-Path $binDir)) {
        New-Item -ItemType Directory -Force -Path $binDir | Out-Null
    }
    if ($env:PATH -notlike "*$binDir*") {
        $env:PATH = "$binDir;$env:PATH"
    }

    # Auto-enable pnpm via corepack if not in PATH
    if (-not (Get-Command pnpm -ErrorAction SilentlyContinue)) {
        if (Get-Command corepack -ErrorAction SilentlyContinue) {
            try {
                corepack enable pnpm --install-directory $binDir 2>&1 | Out-Null
            }
            catch {
                # Ignore if corepack fails
            }
        }
    }

    # Discover uv if installed in standard user locations
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        $uvCandidates = @(
            "$env:USERPROFILE\.cargo\bin\uv.exe",
            "$env:LOCALAPPDATA\Programs\uv\uv.exe",
            "$env:APPDATA\uv\uv.exe",
            "$env:USERPROFILE\.local\bin\uv.exe"
        )
        foreach ($c in $uvCandidates) {
            if (Test-Path $c) {
                $dir = Split-Path -Parent $c
                $env:PATH = "$dir;$env:PATH"
                break
            }
        }
    }

    if (-not $env:UV_CACHE_DIR) { $env:UV_CACHE_DIR = Join-Path $DefaultCacheDir "uv" }
    if (-not $env:PLAYWRIGHT_BROWSERS_PATH) { $env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $DefaultCacheDir "ms-playwright" }
    New-Item -ItemType Directory -Force -Path $env:UV_CACHE_DIR | Out-Null
    New-Item -ItemType Directory -Force -Path $env:PLAYWRIGHT_BROWSERS_PATH | Out-Null
    if (-not $env:APP_ENV) { $env:APP_ENV = "development" }
    if (-not $env:PAYMENT_MODE) { $env:PAYMENT_MODE = "mock" }
    if (-not $env:ENABLE_LIVE_PAYMENTS) { $env:ENABLE_LIVE_PAYMENTS = "false" }
    if (-not $env:AI_PROVIDER_MODE) { $env:AI_PROVIDER_MODE = "mock" }
    if (-not $env:STORAGE_BACKEND) { $env:STORAGE_BACKEND = "memory" }
    if (-not $env:LANGSMITH_TRACING) { $env:LANGSMITH_TRACING = "false" }
    if (-not $env:A2A_SHARED_SECRET) { $env:A2A_SHARED_SECRET = "dev-a2a-shared-secret-change-me" }
    if (-not $env:A2A_SALES_URL) { $env:A2A_SALES_URL = "http://127.0.0.1:8002" }
    if (-not $env:A2A_TRUSTED_PEERS) { $env:A2A_TRUSTED_PEERS = "http://127.0.0.1:8002" }
    if (-not $env:AI_SERVICE_URL) { $env:AI_SERVICE_URL = "http://127.0.0.1:8001" }
}

function Assert-Tooling {
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        throw "Required tool 'uv' was not found on PATH. Please install uv with:`n  powershell -ExecutionPolicy ByPass -c `"irm https://astral.sh/uv/install.ps1 | iex`""
    }
}

function Ensure-EnvFile {
    $envPath = Join-Path $RepoRoot ".env"
    $examplePath = Join-Path $RepoRoot ".env.example"
    if (-not (Test-Path $envPath) -and (Test-Path $examplePath)) {
        Copy-Item $examplePath $envPath
        Write-Host "[trustpay] Created .env from .env.example (safe mock defaults)." -ForegroundColor Cyan
    }
}

function Invoke-Checked {
    param(
        [string]$Label,
        [string]$WorkDir,
        [scriptblock]$Action
    )
    Write-Host "==> $Label" -ForegroundColor Cyan
    Push-Location $WorkDir
    try {
        & $Action
        if ($LASTEXITCODE -ne 0) {
            throw "$Label failed with exit code $LASTEXITCODE"
        }
    }
    finally {
        Pop-Location
    }
}

function Wait-HttpOk {
    param(
        [string]$Url,
        [int]$TimeoutSeconds = 45
    )
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $resp = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 3
            if ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 400) {
                return $true
            }
        }
        catch {
            Start-Sleep -Milliseconds 500
        }
    }
    return $false
}

function Stop-TrackedProcesses {
    Write-Host "==> Stopping TrustPay local services..." -ForegroundColor Yellow
    if (Test-Path $PidFile) {
        try {
            $data = Get-Content $PidFile -Raw | ConvertFrom-Json
            foreach ($procId in @($data.sales_a2a, $data.ai, $data.web)) {
                if ($procId) {
                    Stop-Process -Id ([int]$procId) -Force -ErrorAction SilentlyContinue
                }
            }
        }
        catch {
            Write-Warning "Could not parse $PidFile cleanly: $_"
        }
        Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
    }

    foreach ($port in @(8002, 8001, 3000)) {
        try {
            $conns = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
            foreach ($c in $conns) {
                if ($c.OwningProcess -gt 0) {
                    Stop-Process -Id $c.OwningProcess -Force -ErrorAction SilentlyContinue
                }
            }
        }
        catch {
            # Ignore if Get-NetTCPConnection has no matches
        }
    }
    Write-Host "[trustpay] All local ports (8002, 8001, 3000) cleaned up." -ForegroundColor Green
}

function Start-LocalStack {
    Set-SafeEnv
    Assert-Tooling
    Ensure-EnvFile
    Stop-TrackedProcesses

    $uvExe = (Get-Command uv -ErrorAction Stop).Source
    $nodeExe = (Get-Command node -ErrorAction Stop).Source
    $nextBin = Join-Path $WebDir "node_modules\next\dist\bin\next"
    $logDir = Join-Path $RuntimeDir "logs"
    New-Item -ItemType Directory -Force -Path $logDir | Out-Null

    Write-Host "==> Starting Sales A2A Server (:8002)..." -ForegroundColor Cyan
    $salesProc = Start-Process -FilePath $uvExe `
        -ArgumentList "run --project `"$AiDir`" python -m app.sales_a2a_server" `
        -WorkingDirectory $AiDir `
        -RedirectStandardOutput (Join-Path $logDir "sales_a2a.out.log") `
        -RedirectStandardError (Join-Path $logDir "sales_a2a.err.log") `
        -PassThru -WindowStyle Hidden

    Write-Host "==> Starting AI Orchestrator FastAPI (:8001)..." -ForegroundColor Cyan
    $aiProc = Start-Process -FilePath $uvExe `
        -ArgumentList "run --project `"$AiDir`" uvicorn app.main:app --host 127.0.0.1 --port 8001" `
        -WorkingDirectory $AiDir `
        -RedirectStandardOutput (Join-Path $logDir "ai.out.log") `
        -RedirectStandardError (Join-Path $logDir "ai.err.log") `
        -PassThru -WindowStyle Hidden

    if (-not (Test-Path (Join-Path $WebDir "node_modules\next"))) {
        Invoke-Checked -Label "Installing workspace Node dependencies via pnpm" -WorkDir $RepoRoot -Action {
            pnpm install
        }
    }

    if (-not (Test-Path (Join-Path $WebDir ".next\BUILD_ID"))) {
        Invoke-Checked -Label "Building Next.js production bundle" -WorkDir $WebDir -Action {
            & pnpm build
        }
    }

    Write-Host "==> Starting Next.js Web Shell (:3000)..." -ForegroundColor Cyan
    $webProc = Start-Process -FilePath $nodeExe `
        -ArgumentList "`"$nextBin`" start --port 3000 --hostname 127.0.0.1" `
        -WorkingDirectory $WebDir `
        -RedirectStandardOutput (Join-Path $logDir "web.out.log") `
        -RedirectStandardError (Join-Path $logDir "web.err.log") `
        -PassThru -WindowStyle Hidden

    @{
        sales_a2a = $salesProc.Id
        ai = $aiProc.Id
        web = $webProc.Id
        started_at = (Get-Date).ToString("o")
    } | ConvertTo-Json | Set-Content -Path $PidFile -Encoding UTF8

    if (-not (Wait-HttpOk -Url "http://127.0.0.1:8002/healthz" -TimeoutSeconds 30)) {
        Stop-TrackedProcesses
        throw "Sales A2A server failed to become healthy on :8002"
    }
    if (-not (Wait-HttpOk -Url "http://127.0.0.1:8001/api/v1/healthz" -TimeoutSeconds 30)) {
        Stop-TrackedProcesses
        throw "AI service failed to become healthy on :8001"
    }
    if (-not (Wait-HttpOk -Url "http://127.0.0.1:3000/login" -TimeoutSeconds 45)) {
        Stop-TrackedProcesses
        throw "Web app failed to become healthy on :3000"
    }

    Write-Host "[trustpay] Local stack READY:" -ForegroundColor Green
    Write-Host "  - Sales A2A : http://127.0.0.1:8002/healthz (PID $($salesProc.Id))"
    Write-Host "  - AI Core   : http://127.0.0.1:8001/api/v1/healthz (PID $($aiProc.Id))"
    Write-Host "  - Web Shell : http://127.0.0.1:3000/login (PID $($webProc.Id))"
}

function Invoke-Seed {
    Set-SafeEnv
    Assert-Tooling
    Invoke-Checked -Label "Verifying seeded MemoryRepository & worked_example.json" -WorkDir $RepoRoot -Action {
        uv run --project $AiDir python scripts/seed/seed_data.py --mode memory --verify-only
    }
    Invoke-Checked -Label "Verifying corpus ingestion & Tenant A/B isolation" -WorkDir $RepoRoot -Action {
        uv run --project $AiDir python scripts/ingest/ingest_corpus.py --backend memory --verify-isolation
    }
}

function Invoke-TestSecurity {
    Set-SafeEnv
    Assert-Tooling
    $securityTests = @(
        "tests/test_contracts_fixtures.py",
        "tests/test_rag_ingestion_acl.py",
        "tests/test_rag_hybrid_rerank_tavily.py",
        "tests/test_acl_memory_cache.py",
        "tests/test_sales_a2a_two_process.py",
        "tests/test_evaluation_redaction.py",
        "tests/test_media_stt_ocr_qr.py"
    ) | Where-Object { Test-Path (Join-Path $AiDir $_) }

    if ($securityTests.Count -gt 0) {
        Invoke-Checked -Label "Running Python Security, ACL, A2A, Media & Redaction tests" -WorkDir $AiDir -Action {
            uv run --project $AiDir pytest -v @securityTests
        }
    }
    else {
        Invoke-Checked -Label "Running Python test suite" -WorkDir $AiDir -Action {
            uv run --project $AiDir pytest -v
        }
    }

    Invoke-Checked -Label "Checking M3 ownership boundary & .env gitignore safety" -WorkDir $RepoRoot -Action {
        $trackedEnv = git ls-files .env
        if ($trackedEnv) {
            throw ".env must NEVER be tracked in git!"
        }
        $m3Paths = git status --short -- services/guardian services/protocol-adapter specs/003-agentpay docs/architecture/ap2-profile.md docs/security/PAYMENT_SECURITY.md docs/data/AML_DATA_CARD.md PLAN.md TRUSTPAY_AI_MASTER_PROMPT_CODEX.md
        if ($m3Paths) {
            Write-Warning "Detected changes in protected paths:`n$m3Paths"
            throw "M3 / immutable boundary violation detected!"
        }
        Write-Host "[security] M3 boundary clean and .env untracked." -ForegroundColor Green
    }
}

Set-SafeEnv

switch ($Command) {
    "setup" {
        Assert-Tooling
        Ensure-EnvFile
        Invoke-Checked -Label "Syncing Python venv (services/ai/.venv) via uv" -WorkDir $RepoRoot -Action {
            uv sync --project $AiDir
        }
        Invoke-Checked -Label "Installing workspace Node dependencies via pnpm" -WorkDir $RepoRoot -Action {
            pnpm install
        }
        if (-not $SkipBrowserInstall) {
            Invoke-Checked -Label "Installing Playwright Chromium to $($env:PLAYWRIGHT_BROWSERS_PATH)" -WorkDir $WebDir -Action {
                pnpm exec playwright install chromium
            }
        }
        Write-Host "[trustpay] Setup complete." -ForegroundColor Green
    }
    "seed" {
        Invoke-Seed
    }
    "dev" {
        Start-LocalStack
    }
    "test" {
        Assert-Tooling
        Invoke-Checked -Label "Running backend pytest suite" -WorkDir $AiDir -Action {
            uv run --project $AiDir pytest -v
        }
        Invoke-Checked -Label "Running frontend TypeScript typecheck" -WorkDir $WebDir -Action {
            pnpm tsc --noEmit
        }
        Invoke-Checked -Label "Running frontend Vitest unit tests" -WorkDir $WebDir -Action {
            pnpm test -- --run
        }
        Invoke-Checked -Label "Building Next.js production bundle" -WorkDir $WebDir -Action {
            pnpm build
        }
        Write-Host "[trustpay] Full test & build verification PASSED." -ForegroundColor Green
    }
    "test-security" {
        Invoke-TestSecurity
    }
    "eval" {
        Assert-Tooling
        Invoke-Checked -Label "Running offline evaluation suite (routing, RAG, Voice/OCR/QR, security)" -WorkDir $RepoRoot -Action {
            uv run --project $AiDir python scripts/eval/run_eval.py
        }
    }
    "demo" {
        Invoke-Seed
        Invoke-Checked -Label "Running 2-process Sales A2A smoke exchange" -WorkDir $RepoRoot -Action {
            uv run --project $AiDir python scripts/smoke/smoke_a2a.py
        }
        if (-not $NoStart) {
            Start-LocalStack
        }
        Write-Host ""
        Write-Host "TRUSTPAY AI North-Star Demo Ready:" -ForegroundColor Green
        Write-Host "  Open: http://127.0.0.1:3000/login"
        Write-Host "  Persona: Minh Anh · Cá nhân (Tenant A) (demo-token-personal-a)"
        Write-Host "  Prompt: Tìm bàn phím dưới 1,5 triệu, xem tháng này tôi còn đủ ngân sách không, mua giúp tôi nếu phù hợp và nhắc tôi ngày giao"
        Write-Host "  Stop servers with: .\scripts\trustpay.ps1 down"
    }
    "down" {
        Stop-TrackedProcesses
    }
    default {
        Write-Host "Usage: .\scripts\trustpay.ps1 <setup|seed|dev|test|test-security|eval|demo|down> [-SkipBrowserInstall] [-NoStart]"
    }
}
