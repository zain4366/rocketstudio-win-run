# verify_T0.ps1 - repository bootstrap checks (T0). See tools/verify_T0.py for the checks.
# Usage (from the repo root):  powershell -ExecutionPolicy Bypass -File tools\verify_T0.ps1
# Python search order: $env:ROCKET_PYTHON, D:\rocket\venv, D:\flex\.venv, then py / python on PATH.
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot

# @(...) keeps a one-element result an array (else [0] is its first character)
$candidates = @(@($env:ROCKET_PYTHON, 'D:\rocket\venv\Scripts\python.exe', 'D:\flex\.venv\Scripts\python.exe') |
    Where-Object { $_ -and (Test-Path $_) })
if ($candidates) { $py = $candidates[0]; $pyArgs = @() }
elseif (Get-Command py -ErrorAction SilentlyContinue) { $py = 'py'; $pyArgs = @('-3') }
elseif (Get-Command python -ErrorAction SilentlyContinue) { $py = 'python'; $pyArgs = @() }
else { Write-Host 'verify_T0: FAIL (no Python found; set ROCKET_PYTHON)'; exit 1 }

& $py @pyArgs -I (Join-Path $repo 'tools\verify_T0.py')
exit $LASTEXITCODE
