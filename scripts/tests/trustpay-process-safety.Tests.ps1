$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
Describe 'TrustPay process ownership' {
    It 'never enumerates listening ports in the stop function' {
        $tokens = $null
        $errors = $null
        $tree = [System.Management.Automation.Language.Parser]::ParseFile((Join-Path $repoRoot 'scripts\trustpay.ps1'), [ref]$tokens, [ref]$errors)
        $errors.Count | Should Be 0
        $stop = $tree.Find({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Stop-TrackedProcesses' }, $true)
        $stop.Extent.Text | Should Not Match 'Get-NetTCPConnection'
        $stop.Extent.Text | Should Match 'StartTime'
    }
    It 'does not kill a reused PID with different start time' {
        $cache = Join-Path $repoRoot ('.cache\process-identity-' + [guid]::NewGuid().ToString('N'))
        $runtime = Join-Path $cache 'trustpay-runtime'
        New-Item -ItemType Directory -Force -Path $runtime | Out-Null
        $oldCache = $env:TRUSTPAY_CACHE_DIR
        $env:TRUSTPAY_CACHE_DIR = $cache
        $child = Start-Process -FilePath (Join-Path $repoRoot 'services\ai\.venv\Scripts\python.exe') -ArgumentList '-c "import time; time.sleep(60)"' -PassThru -WindowStyle Hidden
        try {
            @{ ai = @{ id = $child.Id; started_at = '2000-01-01T00:00:00.0000000Z' } } | ConvertTo-Json | Set-Content -Encoding UTF8 (Join-Path $runtime 'pids.json')
            & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $repoRoot 'scripts\trustpay.ps1') down | Out-Null
            (Get-Process -Id $child.Id -ErrorAction SilentlyContinue) | Should Not BeNullOrEmpty
        }
        finally {
            Stop-Process -Id $child.Id -Force -ErrorAction SilentlyContinue
            $env:TRUSTPAY_CACHE_DIR = $oldCache
        }
    }
}
