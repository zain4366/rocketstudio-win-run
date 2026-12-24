# run_T3.ps1 - T3 flight baseline: venv, measurements, offline capture, report, verify, push (one stage per call).
# Usage (repo root):  powershell -ExecutionPolicy Bypass -File tools\run_T3.ps1 -Stage <name>
#
# Stages, in order:
#   venv      install engine\requirements.txt (+ test tools) into D:\rocket\venv; list PyPI rocketpy versions;
#             copy simplekml's licence file into results\T3\logs (docs/licences.md)
#   measure   env + analytic + validation + set + timing + report   (several minutes; timing is the long part)
#   offline   pktmon capture: a baseline with no workload, then the RocketPy tour (ELEVATED PowerShell)
#   timing-resume  redo only the process pools that are missing or failed, keep the saved serial run
#   report    rebuild results\T3\metrics.json, summary tables and the scaling plot (also picks up pktmon)
#   verify    tools\verify_T3.ps1, then tools\verify_all.ps1
#   push      commit results\T3 and push the branch so the cloud session can read them
# Single stages env | analytic | validation | set | timing also work. Logs: results\T3\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('venv', 'measure', 'env', 'analytic', 'validation', 'set', 'timing', 'timing-resume', 'report', 'offline', 'verify', 'push')]
    [string]$Stage,
    [string]$Venv = 'D:\rocket\venv',
    [int]$BaselineSeconds = 60
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$logDir = Join-Path $repo 'results\T3\logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
$env:MPLBACKEND = 'Agg'
# Windows PowerShell 5.1 strips double quotes inside arguments to native programs: inline Python uses single quotes.
$py = Join-Path $Venv 'Scripts\python.exe'

function Fail([string]$msg) { Write-Host "run_T3 ${Stage}: FAIL - $msg" -ForegroundColor Red; exit 1 }

function Run-Logged([string]$name, [string]$exe, [string[]]$argv) {
    $log = Join-Path $logDir "$name.log"
    Write-Host "== $name ==  ($exe $($argv -join ' '))"
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    [IO.File]::WriteAllText($log, '')
    & $exe @argv 2>&1 | ForEach-Object { $line = "$_"; Write-Host $line; [IO.File]::AppendAllText($log, $line + "`r`n") }
    $code = $LASTEXITCODE
    $ErrorActionPreference = $old
    if ($code -ne 0) { Fail "$name exited with $code (log: $log)" }
}

if (-not (Test-Path $py) -and $Stage -ne 'push') { Fail "$py not found; run tools\setup_env.ps1 first" }

Push-Location $repo
try {
    switch ($Stage) {
        'venv' {
            Run-Logged 'venv_install' $py @('-m', 'pip', 'install', '--disable-pip-version-check', '--require-virtualenv',
                '--only-binary=:all:', '-r', 'engine\requirements.txt', '-r', 'engine\requirements-test.txt')
            Run-Logged 'venv_rocketpy_versions' $py @('-m', 'pip', 'index', 'versions', 'rocketpy')
            & $py -m pip freeze --all | Set-Content -Path (Join-Path $logDir 'pip_freeze_engine.txt') -Encoding UTF8
            Run-Logged 'venv_simplekml_licence' $py @('-c', "import importlib.metadata as m, pathlib, shutil; d = m.distribution('simplekml'); fs = [f for f in (d.files or []) if 'licen' in str(f).lower() or 'copying' in str(f).lower()]; print('licence files:', [str(f) for f in fs]); [shutil.copy(f.locate(), pathlib.Path('results/T3/logs') / ('simplekml_' + pathlib.Path(str(f)).name)) for f in fs]; print('classifiers:', [c for c in (d.metadata.get_all('Classifier') or []) if 'License' in c])")
            Run-Logged 'venv_import' $py @('-c', "import rocketpy, numpy, scipy, matplotlib; from importlib.metadata import version; print('rocketpy', version('rocketpy'), 'numpy', numpy.__version__, 'scipy', scipy.__version__, 'matplotlib', matplotlib.__version__)")
        }
        'measure' {
            foreach ($s in @('env', 'analytic', 'validation', 'set', 'timing', 'report')) { Run-Logged $s $py @('-u', 'tools\run_T3.py', $s) }
        }
        { $_ -in @('env', 'analytic', 'validation', 'set', 'timing', 'report') } {
            Run-Logged $Stage $py @('-u', 'tools\run_T3.py', $Stage)
        }
        'timing-resume' {
            Run-Logged 'timing_resume' $py @('-u', 'tools\run_T3.py', 'timing', 'resume')
        }
        'offline' {
            $off = Join-Path $PSScriptRoot 'offline_check.ps1'
            Write-Host "== offline: baseline ($BaselineSeconds s, no workload) =="
            & powershell -NoProfile -ExecutionPolicy Bypass -File $off -Task T3 -Seconds $BaselineSeconds -Baseline
            if ($LASTEXITCODE -ne 0) { Fail 'baseline capture failed (elevated PowerShell needed for pktmon)' }
            Write-Host '== offline: RocketPy tour =='
            & powershell -NoProfile -ExecutionPolicy Bypass -File $off -Task T3 -Tour (Join-Path $PSScriptRoot 'T3_offline_tour.ps1')
            Write-Host "offline_check exit code $LASTEXITCODE (whole-machine capture; attribution is a T2 TODO, so background traffic can make it non-zero)"
            Run-Logged 'report' $py @('-u', 'tools\run_T3.py', 'report')
        }
        'verify' {
            & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'verify_T3.ps1') 2>&1 | Tee-Object -Variable v3 | Out-Host
            ($v3 | Out-String) | Set-Content -Path (Join-Path $logDir 'verify_T3.txt') -Encoding UTF8
            & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'verify_all.ps1') 2>&1 | Tee-Object -Variable va | Out-Host
            ($va | Out-String) | Set-Content -Path (Join-Path $logDir 'verify_all.txt') -Encoding UTF8
        }
        'push' {
            git add results/T3
            git commit -m "T3: laptop results"
            git pull --rebase --autostash origin task/T3-flight-baseline
            git push origin HEAD
            if ($LASTEXITCODE -ne 0) { Fail 'git push failed' }
        }
    }
    Write-Host "run_T3 ${Stage}: done" -ForegroundColor Green
} finally {
    Pop-Location
}
exit 0
