# setup_env.ps1 - create the engine virtual environment (T0).
# Creates D:\rocket\venv from Python 3.12.10 and installs engine\requirements.txt (exact pins, wheels only).
# -BasePython may be a plain install or another venv's python.exe (default: the FoilStudio venv in D:\flex);
# for a venv the script resolves the real install it was made from (sys.base_prefix), so the new venv
# never depends on D:\flex\.venv.
# Safe to re-run: an existing venv with the right Python version is reused.
# Usage (repo root):  powershell -ExecutionPolicy Bypass -File tools\setup_env.ps1
param(
    [string]$BasePython = 'D:\flex\.venv\Scripts\python.exe',
    [string]$Venv = 'D:\rocket\venv',
    [string]$RequiredVersion = '3.12.10'
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$logDir = Join-Path $repo 'results\T0\logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir 'setup_env.log'
Start-Transcript -Path $log -Force | Out-Null

function Fail([string]$msg) { Write-Host "setup_env: FAIL - $msg" -ForegroundColor Red; Stop-Transcript | Out-Null; exit 1 }
function Get-PyVersion([string]$exe) { (& $exe -c "import platform; print(platform.python_version())").Trim() }

try {
    if (-not (Test-Path $BasePython)) { Fail "base Python not found at $BasePython (pass -BasePython <path to python.exe>)" }
    $isVenv = (& $BasePython -c "import sys; print(sys.prefix != sys.base_prefix)").Trim()
    if ($isVenv -eq 'True') {
        $real = (& $BasePython -c "import sys, os; print(os.path.join(sys.base_prefix, 'python.exe'))").Trim()
        if (-not (Test-Path $real)) { Fail "$BasePython is a venv but its base install $real is missing" }
        Write-Host "$BasePython is a venv; using its base install $real"
        $BasePython = $real
    }
    $baseVer = Get-PyVersion $BasePython
    if ($baseVer -ne $RequiredVersion) { Fail "base Python is $baseVer, expected $RequiredVersion ($BasePython)" }
    Write-Host "Base Python $baseVer at $BasePython"

    $venvPy = Join-Path $Venv 'Scripts\python.exe'
    if (Test-Path $venvPy) {
        $venvVer = Get-PyVersion $venvPy
        if ($venvVer -ne $RequiredVersion) { Fail "existing venv uses Python $venvVer; delete $Venv and re-run" }
        Write-Host "Reusing venv $Venv (Python $venvVer)"
    } else {
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Venv) | Out-Null
        Write-Host "Creating venv $Venv"
        & $BasePython -m venv $Venv
        if ($LASTEXITCODE -ne 0) { Fail 'python -m venv failed' }
    }

    $req = Join-Path $repo 'engine\requirements.txt'
    Write-Host "Installing $req (wheels only, exact pins)"
    & $venvPy -m pip install --disable-pip-version-check --require-virtualenv --only-binary=:all: -r $req
    if ($LASTEXITCODE -ne 0) { Fail 'pip install failed (see log); a pinned wheel may not exist for this Python/platform' }

    $freeze = Join-Path $logDir 'pip_freeze.txt'
    & $venvPy -m pip freeze --all | Set-Content -Path $freeze -Encoding UTF8
    & $venvPy -c "import numpy, scipy, netCDF4, pydantic; print('imports ok:', numpy.__version__, scipy.__version__, netCDF4.__version__, pydantic.VERSION)"
    if ($LASTEXITCODE -ne 0) { Fail 'import check failed' }

    Write-Host "setup_env: PASS (log: $log, freeze: $freeze)" -ForegroundColor Green
    Stop-Transcript | Out-Null
    exit 0
} catch {
    Fail $_.Exception.Message
}
