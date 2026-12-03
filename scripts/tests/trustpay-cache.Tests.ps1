$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path

Describe "trustpay.ps1 workspace cache fallback" {
    It "runs mock test commands with caches under the workspace when D: is absent" {
        $cacheRoot = Join-Path $repoRoot ".cache\trustpay-cache-test-$([guid]::NewGuid().ToString('N'))"
        $cachePrefix = [System.IO.Path]::GetFullPath((Join-Path $repoRoot ".cache") + "\")
        $cacheFullPath = [System.IO.Path]::GetFullPath($cacheRoot)
        if (-not $cacheFullPath.StartsWith($cachePrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
            throw "Refusing test cleanup outside workspace cache: $cacheFullPath"
        }

        $oldPath = $env:PATH
        $oldCache = $env:TRUSTPAY_CACHE_DIR
        $oldCapture = $env:TRUSTPAY_TEST_CAPTURE
        $oldUvCache = $env:UV_CACHE_DIR
        $oldPlaywrightCache = $env:PLAYWRIGHT_BROWSERS_PATH
        $oldPaddleCache = $env:PADDLE_PDX_CACHE_HOME
        $oldCi = $env:CI
        try {
            $shimDir = Join-Path $cacheRoot "shims"
            New-Item -ItemType Directory -Force -Path $shimDir | Out-Null
            $capture = Join-Path $cacheRoot "commands.txt"
            $shim = @'
@echo off
>>"%TRUSTPAY_TEST_CAPTURE%" echo %~nx0;%UV_CACHE_DIR%;%PLAYWRIGHT_BROWSERS_PATH%;%PADDLE_PDX_CACHE_HOME%;%APP_ENV%;%PAYMENT_MODE%;%ENABLE_LIVE_PAYMENTS%;%AI_PROVIDER_MODE%;%STORAGE_BACKEND%;%LANGSMITH_TRACING%;%ENABLE_TAVILY_SEARCH%
exit /b 0
'@
            [System.IO.File]::WriteAllText((Join-Path $shimDir "uv.cmd"), $shim, [System.Text.Encoding]::ASCII)
            [System.IO.File]::WriteAllText((Join-Path $shimDir "pnpm.cmd"), $shim, [System.Text.Encoding]::ASCII)

            $env:PATH = "$shimDir;$oldPath"
            $env:TRUSTPAY_CACHE_DIR = $cacheRoot
            $env:TRUSTPAY_TEST_CAPTURE = $capture
            $env:UV_CACHE_DIR = ""
            $env:PLAYWRIGHT_BROWSERS_PATH = ""
            $env:PADDLE_PDX_CACHE_HOME = ""
            $env:CI = "1"
            $runner = Join-Path $repoRoot "scripts\trustpay.ps1"
            $output = & powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File $runner test 2>&1 | Out-String
            $exitCode = $LASTEXITCODE

            $exitCode | Should Be 0
            $lines = @(Get-Content -LiteralPath $capture)
            $lines.Count | Should Be 4
            $expected = ";$(Join-Path $cacheRoot 'uv');$(Join-Path $cacheRoot 'ms-playwright');$(Join-Path $cacheRoot 'paddlex');development;mock;false;mock;memory;false;false"
            foreach ($line in $lines) {
                $line | Should Match ([regex]::Escape($expected))
            }
        }
        finally {
            $env:PATH = $oldPath
            $env:TRUSTPAY_CACHE_DIR = $oldCache
            $env:TRUSTPAY_TEST_CAPTURE = $oldCapture
            $env:UV_CACHE_DIR = $oldUvCache
            $env:PLAYWRIGHT_BROWSERS_PATH = $oldPlaywrightCache
            $env:PADDLE_PDX_CACHE_HOME = $oldPaddleCache
            $env:CI = $oldCi
            Remove-Item -LiteralPath $cacheRoot -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}
