# run_T1.ps1 - T1 thermochemistry: environments, measurements, report (one stage per call).
# Usage (repo root):  powershell -ExecutionPolicy Bypass -File tools\run_T1.ps1 -Stage <name>
#
# Stages, in order:
#   venv     install engine\requirements.txt (+ test tools) into D:\rocket\venv; check the cea pin is the latest
#   venvdev  create D:\rocket\venv-dev with Cantera (dev-only, never shipped)
#   measure  env + rp1311 + grid + timing in the engine venv  (about 1-3 min)
#   cantera  independent Cantera reference in the dev venv    (several minutes)
#   report   compare and write results\T1\metrics.json + summary.md tables
#   push     commit results\T1 and push the branch, so the cloud session can read them
# Single stages env | rp1311 | grid | timing also work. Logs: results\T1\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('venv', 'venvdev', 'measure', 'env', 'rp1311', 'grid', 'timing', 'cantera', 'report', 'push', 'diag_frozen', 'diag_frozen2')]
    [string]$Stage,
    [string]$Venv = 'D:\rocket\venv',
    [string]$VenvDev = 'D:\rocket\venv-dev'
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$logDir = Join-Path $repo 'results\T1\logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
# Note: Windows PowerShell 5.1 strips double quotes inside arguments to native programs,
# so inline Python below uses single-quoted strings only.
$py = Join-Path $Venv 'Scripts\python.exe'
$pyDev = Join-Path $VenvDev 'Scripts\python.exe'

function Fail([string]$msg) { Write-Host "run_T1 ${Stage}: FAIL - $msg" -ForegroundColor Red; exit 1 }

function Run-Logged([string]$name, [string]$exe, [string[]]$argv) {
    $log = Join-Path $logDir "$name.log"
    Write-Host "== $name ==  ($exe $($argv -join ' '))"
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    # Stream to the console and to a UTF-8 log (Tee-Object in PowerShell 5.1 writes UTF-16).
    [IO.File]::WriteAllText($log, '')
    & $exe @argv 2>&1 | ForEach-Object { $line = "$_"; Write-Host $line; [IO.File]::AppendAllText($log, $line + "`r`n") }
    $code = $LASTEXITCODE
    $ErrorActionPreference = $old
    if ($code -ne 0) { Fail "$name exited with $code (log: $log)" }
}

function Base-Python {
    # The real install D:\rocket\venv was made from (pyvenv.cfg 'home'), so venv-dev matches it.
    $cfg = Join-Path $Venv 'pyvenv.cfg'
    if (-not (Test-Path $cfg)) { Fail "$cfg not found; run tools\setup_env.ps1 first" }
    $baseHome = (Get-Content $cfg | Where-Object { $_ -match '^\s*home\s*=' } | Select-Object -First 1) -replace '^\s*home\s*=\s*', ''
    $exe = Join-Path $baseHome.Trim() 'python.exe'
    if (-not (Test-Path $exe)) { Fail "base Python $exe from $cfg not found" }
    return $exe
}

Push-Location $repo
try {
    switch ($Stage) {
        'venv' {
            if (-not (Test-Path $py)) { Fail "$py not found; run tools\setup_env.ps1 first" }
            Run-Logged 'venv_install' $py @('-m', 'pip', 'install', '--disable-pip-version-check', '--require-virtualenv',
                '--only-binary=:all:', '-r', 'engine\requirements.txt', '-r', 'engine\requirements-test.txt')
            Run-Logged 'venv_cea_versions' $py @('-m', 'pip', 'index', 'versions', 'cea')
            & $py -m pip freeze --all | Set-Content -Path (Join-Path $logDir 'pip_freeze_engine.txt') -Encoding UTF8
            Run-Logged 'venv_import' $py @('-c', "import cea, numpy; print('cea', cea.__version__, 'numpy', numpy.__version__)")
        }
        'venvdev' {
            $base = Base-Python
            if (-not (Test-Path $pyDev)) {
                Write-Host "Creating $VenvDev from $base"
                & $base -m venv $VenvDev
                if ($LASTEXITCODE -ne 0) { Fail 'python -m venv failed' }
            }
            Run-Logged 'venvdev_install' $pyDev @('-m', 'pip', 'install', '--disable-pip-version-check', '--require-virtualenv',
                '--only-binary=:all:', '-r', 'tools\thermo_ref\requirements-dev.txt')
            Run-Logged 'venvdev_cantera_versions' $pyDev @('-m', 'pip', 'index', 'versions', 'cantera')
            & $pyDev -m pip freeze --all | Set-Content -Path (Join-Path $logDir 'pip_freeze_dev.txt') -Encoding UTF8
            Run-Logged 'venvdev_import' $pyDev @('-c', "import cantera as ct; print('cantera', ct.__version__); gas_sp = ct.Species.list_from_file('nasa_gas.yaml'); print(len(gas_sp), 'gas species in nasa_gas.yaml (species-only file)'); print('atoms present:', [a for a in ['C', 'H', 'O', 'N', 'K'] if a in {s.name for s in gas_sp}]); names = {s.name for s in ct.Species.list_from_file('nasa_condensed.yaml')}; print(len(names), 'condensed species'); want = ['K2CO3(a)', 'K2CO3(b)', 'K2CO3(L)', 'KOH(a)', 'KOH(b)', 'KOH(c)', 'KOH(L)', 'C(gr)']; print('KNSB candidates missing:', [n for n in want if n not in names]); print('K/C condensed names present:', sorted(n for n in names if n.startswith(('K2CO3', 'KOH', 'C('))))")
        }
        'measure' {
            foreach ($s in @('env', 'rp1311', 'grid', 'timing')) { Run-Logged $s $py @('-u', 'tools\run_T1.py', $s) }
        }
        { $_ -in @('env', 'rp1311', 'grid', 'timing', 'report', 'diag_frozen', 'diag_frozen2') } {
            Run-Logged $Stage $py @('-u', 'tools\run_T1.py', $Stage)
        }
        'cantera' {
            if (-not (Test-Path $pyDev)) { Fail "$pyDev not found; run -Stage venvdev first" }
            Run-Logged 'cantera' $pyDev @('-u', 'tools\thermo_ref\cantera_ref.py')
        }
        'push' {
            git add results/T1 validation/cases
            git commit -m "T1: laptop results"
            git pull --rebase origin task/T1-thermo
            git push origin HEAD
            if ($LASTEXITCODE -ne 0) { Fail 'git push failed' }
        }
    }
    Write-Host "run_T1 ${Stage}: done" -ForegroundColor Green
} finally {
    Pop-Location
}
exit 0
