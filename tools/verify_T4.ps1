# verify_T4.ps1 - CFD spike checks (T4). See tools/verify_T4.py for the checks (standard library only).
# Usage (from the repo root):  powershell -ExecutionPolicy Bypass -File tools\verify_T4.ps1
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
# @(...) keeps a one-element result an array (else [0] is its first character)
$candidates = @(@($env:ROCKET_PYTHON, 'D:\rocket\venv\Scripts\python.exe') | Where-Object { $_ -and (Test-Path $_) })
if (-not $candidates) { Write-Host 'verify_T4: FAIL (engine venv not found; run tools\setup_env.ps1)'; exit 1 }
$env:PYTHONIOENCODING = 'utf-8'
& $candidates[0] -I (Join-Path $repo 'tools\verify_T4.py')
exit $LASTEXITCODE
