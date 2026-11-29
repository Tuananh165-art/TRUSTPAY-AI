param (
    [switch]$DeepSeekOnly,
    [switch]$GeminiOnly
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path "$PSScriptRoot\..").Path
Set-Location $RepoRoot

# Find appropriate Python executable
$PythonPath = ""
$VenvPython1 = "$RepoRoot\services\ai\.venv\Scripts\python.exe"
$VenvPython2 = "$RepoRoot\env\Scripts\python.exe"

if (Test-Path $VenvPython1) {
    $PythonPath = $VenvPython1
} elseif (Test-Path $VenvPython2) {
    $PythonPath = $VenvPython2
} else {
    $PythonCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($PythonCmd) {
        $PythonPath = $PythonCmd.Source
    }
}

if (-not $PythonPath) {
    Write-Error "Không tìm thấy môi trường Python. Hãy đảm bảo đã kích hoạt env hoặc cài đặt services/ai/.venv."
    exit 1
}

Write-Host "Sử dụng Python: $PythonPath" -ForegroundColor Cyan

if ($DeepSeekOnly) {
    & $PythonPath "$RepoRoot\tests\test_deepseek.py"
} elseif ($GeminiOnly) {
    & $PythonPath "$RepoRoot\tests\test_gemini.py"
} else {
    & $PythonPath "$RepoRoot\tests\test_all_keys.py"
}

exit $LASTEXITCODE
