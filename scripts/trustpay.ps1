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
    [switch]$NoStart,
    [ValidateRange(1,65535)][int]$AiPort = 8001,
    [ValidateRange(1,65535)][int]$SalesPort = 8002,
    [ValidateRange(1,65535)][int]$WebPort = 3000
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$AiDir = Join-Path $RepoRoot "services\ai"
$WebDir = Join-Path $RepoRoot "apps\web"

# Keep generated state in an ignored workspace cache unless an explicit cache root is supplied.
$DefaultCacheDir = if ($env:TRUSTPAY_CACHE_DIR) {
    [System.IO.Path]::GetFullPath($env:TRUSTPAY_CACHE_DIR)
} else {
    Join-Path $RepoRoot ".cache"
}

$RuntimeDir = Join-Path $DefaultCacheDir 'trustpay-runtime'
New-Item -ItemType Directory -Force -Path $RuntimeDir | Out-Null
$PidFile = Join-Path $RuntimeDir 'pids.json'

function Get-LocalModeValue {
    param([string]$Name)

    $envPath = Join-Path $RepoRoot '.env'
    if (-not (Test-Path -LiteralPath $envPath)) { return $null }
    $pattern = '^\s*' + [regex]::Escape($Name) + '\s*=(.*)$'
    $match = Select-String -LiteralPath $envPath -Pattern $pattern | Select-Object -Last 1
    if (-not $match) { return $null }
    $value = $match.Matches[0].Groups[1].Value.Trim()
    if ($value.Length -ge 2 -and (($value[0] -eq '"' -and $value[-1] -eq '"') -or ($value[0] -eq "'" -and $value[-1] -eq "'"))) {
        $value = $value.Substring(1, $value.Length - 2)
    }
    return $value
}

function Set-SafeEnv {
    param([switch]$ForceMock)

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

    if (-not $env:UV_CACHE_DIR) { $env:UV_CACHE_DIR = Join-Path $DefaultCacheDir 'uv' }
    if (-not $env:PLAYWRIGHT_BROWSERS_PATH) { $env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $DefaultCacheDir 'ms-playwright' }
    if (-not $env:PADDLE_PDX_CACHE_HOME) { $env:PADDLE_PDX_CACHE_HOME = Join-Path $DefaultCacheDir 'paddlex' }
    New-Item -ItemType Directory -Force -Path $env:UV_CACHE_DIR | Out-Null
    New-Item -ItemType Directory -Force -Path $env:PLAYWRIGHT_BROWSERS_PATH | Out-Null
    New-Item -ItemType Directory -Force -Path $env:PADDLE_PDX_CACHE_HOME | Out-Null
    $forceSafe = $ForceMock -or ($env:CI -match '^(1|true|yes)$')
    $modeDefaults = [ordered]@{
        APP_ENV = 'development'
        PAYMENT_MODE = 'mock'
        ENABLE_LIVE_PAYMENTS = 'false'
        AI_PROVIDER_MODE = 'mock'
        STORAGE_BACKEND = 'memory'
        LANGSMITH_TRACING = 'false'
        ENABLE_TAVILY_SEARCH = 'false'
    }
    foreach ($name in $modeDefaults.Keys) {
        $value = if ($forceSafe) { $modeDefaults[$name] } else { [Environment]::GetEnvironmentVariable($name, 'Process') }
        if ([string]::IsNullOrWhiteSpace($value)) { $value = Get-LocalModeValue $name }
        if ([string]::IsNullOrWhiteSpace($value)) { $value = $modeDefaults[$name] }
        [Environment]::SetEnvironmentVariable($name, $value, 'Process')
    }
    $env:NEXT_PUBLIC_TRUSTPAY_PROFILE = if ($env:APP_ENV -in @('development', 'test')) { 'demo' } else { 'hosted' }
    $serviceDefaults = [ordered]@{
        A2A_SHARED_SECRET = 'dev-a2a-shared-secret-change-me'
        A2A_SALES_URL = 'http://127.0.0.1:8002'
        A2A_TRUSTED_PEERS = 'http://127.0.0.1:8002'
        AI_SERVICE_URL = 'http://127.0.0.1:8001'
    }
    foreach ($name in $serviceDefaults.Keys) {
        $value = [Environment]::GetEnvironmentVariable($name, 'Process')
        if ([string]::IsNullOrWhiteSpace($value)) { $value = Get-LocalModeValue $name }
        if ([string]::IsNullOrWhiteSpace($value)) { $value = $serviceDefaults[$name] }
        [Environment]::SetEnvironmentVariable($name, $value, 'Process')
    }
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
            foreach ($name in @('sales_a2a', 'ai', 'web')) {
                $entry = $data.PSObject.Properties[$name]
                if (-not $entry -or $entry.Value -isnot [PSCustomObject]) { continue }
                $record = $entry.Value
                if ($record.PSObject.Properties['id'] -and $record.PSObject.Properties['started_at']) {
                    $process = Get-Process -Id ([int]$record.id) -ErrorAction SilentlyContinue
                    if ($process -and $process.StartTime.ToUniversalTime().ToString('o') -eq $record.started_at) {
                        Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue
                    }
                }
            }
        }
        catch {
            Write-Warning "Could not parse $PidFile cleanly: $_"
        }
        Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
    }

    Write-Host "[trustpay] Tracked processes stopped when identity matched." -ForegroundColor Green
}

function Start-LocalStack {
    Set-SafeEnv
    Assert-Tooling
    Ensure-EnvFile
    if (@($SalesPort, $AiPort, $WebPort | Select-Object -Unique).Count -ne 3) {
        throw 'Sales, AI and web ports must be distinct.'
    }
    if ($SalesPort -ne 8002) {
        $env:A2A_SALES_URL = "http://127.0.0.1:$SalesPort"
        $env:A2A_TRUSTED_PEERS = $env:A2A_SALES_URL
    }
    if ($AiPort -ne 8001) { $env:AI_SERVICE_URL = "http://127.0.0.1:$AiPort" }
    foreach ($port in @($SalesPort, $AiPort, $WebPort)) {
        $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $port)
        try { $listener.Start() }
        catch { throw "Port $port cannot be bound. Stop its owner or use another profile." }
        finally { $listener.Stop() }
    }

    $pythonExe = Join-Path $AiDir '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $pythonExe)) { throw 'Python venv missing. Run setup first.' }
    $nodeExe = (Get-Command node -ErrorAction Stop).Source
    $nextBin = Join-Path $WebDir "node_modules\next\dist\bin\next"
    $logDir = Join-Path $RuntimeDir "logs"
    New-Item -ItemType Directory -Force -Path $logDir | Out-Null
    $started = @{}
    try {

    Write-Host "==> Starting Sales A2A Server (:$SalesPort)..." -ForegroundColor Cyan
    $salesProc = Start-Process -FilePath $pythonExe `
        -ArgumentList "-m app.sales_a2a_server --port $SalesPort" `
        -WorkingDirectory $AiDir `
        -RedirectStandardOutput (Join-Path $logDir "sales_a2a.out.log") `
        -RedirectStandardError (Join-Path $logDir "sales_a2a.err.log") `
        -PassThru -WindowStyle Hidden
    $started.sales_a2a = @{ id = $salesProc.Id; started_at = $salesProc.StartTime.ToUniversalTime().ToString('o') }
    $started | ConvertTo-Json | Set-Content -Path $PidFile -Encoding UTF8

    Write-Host "==> Starting AI Orchestrator FastAPI (:$AiPort)..." -ForegroundColor Cyan
    $aiProc = Start-Process -FilePath $pythonExe `
        -ArgumentList "-m uvicorn app.main:app --host 127.0.0.1 --port $AiPort" `
        -WorkingDirectory $AiDir `
        -RedirectStandardOutput (Join-Path $logDir "ai.out.log") `
        -RedirectStandardError (Join-Path $logDir "ai.err.log") `
        -PassThru -WindowStyle Hidden
    $started.ai = @{ id = $aiProc.Id; started_at = $aiProc.StartTime.ToUniversalTime().ToString('o') }
    $started | ConvertTo-Json | Set-Content -Path $PidFile -Encoding UTF8

    if (-not (Test-Path (Join-Path $WebDir "node_modules\next"))) {
        Invoke-Checked -Label "Installing workspace Node dependencies via pnpm" -WorkDir $RepoRoot -Action {
            pnpm install
        }
    }

    foreach ($name in @('SUPABASE_URL', 'SUPABASE_PUBLISHABLE_KEY', 'SUPABASE_ANON_KEY')) {
        if (-not [Environment]::GetEnvironmentVariable($name, 'Process')) {
            $value = Get-LocalModeValue $name
            if ($value) { [Environment]::SetEnvironmentVariable($name, $value, 'Process') }
        }
    }

    Write-Host "==> Starting Next.js Web Shell (:$WebPort)..." -ForegroundColor Cyan
    $webProc = Start-Process -FilePath $nodeExe `
        -ArgumentList "`"$nextBin`" dev --port $WebPort --hostname 127.0.0.1" `
        -WorkingDirectory $WebDir `
        -RedirectStandardOutput (Join-Path $logDir "web.out.log") `
        -RedirectStandardError (Join-Path $logDir "web.err.log") `
        -PassThru -WindowStyle Hidden
    $started.web = @{ id = $webProc.Id; started_at = $webProc.StartTime.ToUniversalTime().ToString('o') }
    $started | ConvertTo-Json | Set-Content -Path $PidFile -Encoding UTF8

    if (-not (Wait-HttpOk -Url "http://127.0.0.1:$SalesPort/healthz" -TimeoutSeconds 30)) {
        Stop-TrackedProcesses
        throw "Sales A2A server failed to become healthy on :8002"
    }
    if (-not (Wait-HttpOk -Url "http://127.0.0.1:$AiPort/api/v1/healthz" -TimeoutSeconds 30)) {
        Stop-TrackedProcesses
        throw "AI service failed to become healthy on :8001"
    }
    if (-not (Wait-HttpOk -Url "http://127.0.0.1:$WebPort/login" -TimeoutSeconds 45)) {
        Stop-TrackedProcesses
        throw "Web app failed to become healthy on :3000"
    }

    foreach ($process in @($salesProc, $aiProc, $webProc)) {
        if (-not (Get-Process -Id $process.Id -ErrorAction SilentlyContinue)) {
            Stop-TrackedProcesses
            throw 'A started process exited before readiness; check local logs.'
        }
    }

    Write-Host "[trustpay] Local stack READY:" -ForegroundColor Green
    Write-Host "  - Sales A2A : http://127.0.0.1:$SalesPort/healthz (PID $($salesProc.Id))"
    Write-Host "  - AI Core   : http://127.0.0.1:$AiPort/api/v1/healthz (PID $($aiProc.Id))"
    Write-Host "  - Web Shell : http://127.0.0.1:$WebPort/login (PID $($webProc.Id))"
    } catch {
        Stop-TrackedProcesses
        throw
    }
}

function Invoke-Seed {
    Set-SafeEnv -ForceMock
    Assert-Tooling
    Invoke-Checked -Label "Verifying seeded MemoryRepository & worked_example.json" -WorkDir $RepoRoot -Action {
        uv run --project $AiDir python scripts/seed/seed_data.py --mode memory --verify-only
    }
    Invoke-Checked -Label "Verifying corpus ingestion & Tenant A/B isolation" -WorkDir $RepoRoot -Action {
        uv run --project $AiDir python scripts/ingest/ingest_corpus.py --backend memory --verify-isolation
    }
}

function Invoke-TestSecurity {
    Set-SafeEnv -ForceMock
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

if ($Command -ne 'help') {
    Set-SafeEnv -ForceMock:($Command -in @('seed', 'test', 'test-security', 'eval', 'demo'))
}

switch ($Command) {
    "setup" {
        Assert-Tooling
        Ensure-EnvFile
        Invoke-Checked -Label "Syncing Python venv (services/ai/.venv) via uv" -WorkDir $RepoRoot -Action {
            uv sync --locked --project $AiDir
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
        Invoke-Checked -Label "Running backend mock pytest suite" -WorkDir $AiDir -Action {
            uv run --locked --project $AiDir pytest -v -m "not integration and not media_cpu"
        }
        Invoke-Checked -Label "Running frontend TypeScript typecheck" -WorkDir $WebDir -Action {
            pnpm run typecheck
        }
        Invoke-Checked -Label "Running frontend Vitest unit tests" -WorkDir $WebDir -Action {
            pnpm test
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
