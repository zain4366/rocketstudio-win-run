# verify_T9.ps1 - Solid Motor pages and nozzle designer checks (T9). See tools/verify_T9.py for the checks.
# Usage (from the repo root):  powershell -ExecutionPolicy Bypass -File tools\verify_T9.ps1
# Needs the engine venv (pydantic, pytest, scikit-fmm, PyYAML): $env:ROCKET_PYTHON or D:\rocket\venv.
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
# @(...) keeps a one-element result an array (else [0] is its first character)
$candidates = @(@($env:ROCKET_PYTHON, 'D:\rocket\venv\Scripts\python.exe') | Where-Object { $_ -and (Test-Path $_) })
if (-not $candidates) { Write-Host 'verify_T9: FAIL (engine venv not found; run tools\setup_env.ps1)'; exit 1 }
$env:PYTHONIOENCODING = 'utf-8'
Push-Location $repo
try {
    & $candidates[0] -I (Join-Path $repo 'tools\verify_T9.py')
    $code = $LASTEXITCODE
} finally { Pop-Location }
exit $code
