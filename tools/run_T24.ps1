# run_T24.ps1 - T24 Designer 3-D and build outputs on the laptop (ADR-024). The owner asked for the tests in the cloud or on GitHub Actions, so
# nothing here is needed before the merge except the two checks that only his hands and his laptop can make:
#   -Stage printed -Mm 100.0   what a ruler says about the 100 mm bar of one template printed at 100 %   -> results\T24\print.json      (P2)
#   -Stage laptopfps           the 3-D view's frame rate with 200 parts, in the installed app             -> results\T24\laptop_fps.json (G2)
# The other stages repeat here what the cloud and GitHub's machines measured:
#   env        versions                                                                                  -> results\T24\env.json
#   engine     tools\run_T24.py engine: every measured engine part, about half a minute                  -> results\T24\engine.json
#   app        the installer of this code, built and installed into D:\rocket\install\T2 (run_T2's stages; about 20 minutes). Needs an engine
#              venv and a build venv, as every task since T2
#   e2e        the page run in the installed app over CDP (run_T6's launcher)                             -> results\T24\ui.json, ui\*.png
#   report     metrics.json with the code hash; summary.md
#   verify     verify_T24
#   push       commit results\T24 and push
#   t24        env, engine, app, e2e, laptopfps, report, verify, push: a full round of T24's own checks
# Everything before T24 is measured by run_T23.ps1. Close other programs before laptopfps and e2e (timings).
# Usage (repo root):  powershell -ExecutionPolicy Bypass -File tools\run_T24.ps1 -Stage t24
# Logs: results\T24\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('env', 'engine', 'app', 'e2e', 'laptopfps', 'printed', 'report', 'verify', 'push', 't24')]
    [string]$Stage,
    [double]$Mm = 0,
    [string]$Paper = 'A4',
    [string]$Venv = 'D:\rocket\venv',
    [string]$BuildVenv = 'D:\rocket\venv-t2',
    [string]$InstallDir = 'D:\rocket\install\T2',
    [int]$Port = 9333
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$out = Join-Path $repo 'results\T24'
$logDir = Join-Path $out 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
$env:MPLBACKEND = 'Agg'
$env:ROCKET_PYTHON = Join-Path $Venv 'Scripts\python.exe'
$env:ROCKET_T24_SOURCE = 'laptop'
$py = $env:ROCKET_PYTHON
$branch = 'task/T24-designer-3d-build'
if (-not $env:PLAYWRIGHT_CORE) {
    $pwc = @('D:\flex\node_modules\playwright-core', 'D:\flex\playwright-core', 'D:\flex\foilstudio\node_modules\playwright-core') | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($pwc) { $env:PLAYWRIGHT_CORE = $pwc }
}

function Fail([string]$msg) { throw "run_T24 ${Stage}: FAIL - $msg" }

function Run-Logged([string]$name, [string]$file, [string[]]$argv) {
    $log = Join-Path $logDir "$name.log"
    Write-Host "== $name ==  ($file $($argv -join ' '))" -ForegroundColor Cyan
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    [IO.File]::WriteAllText($log, '')
    & $file @argv 2>&1 | ForEach-Object { $line = "$_"; Write-Host $line; [IO.File]::AppendAllText($log, $line + "`r`n") }
    $code = $LASTEXITCODE
    $ErrorActionPreference = $old
    if ($code -ne 0) { Fail "$name exited with $code (log: $log)" }
}

function PS-File([string]$name, [string]$script, [string[]]$more) {
    Run-Logged $name 'powershell' (@('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $repo $script)) + $more)
}

function Py([string]$s, [string[]]$more = @()) { Run-Logged "t24_$s" $py (@('-u', 'tools\run_T24.py', $s) + $more) }

function Stage-App {
    foreach ($s in @('venv', 'sidecar', 'tauri', 'installer')) { PS-File "app_$s" 'tools\run_T2.ps1' @('-Stage', $s, '-Venv', $Venv, '-VenvT2', $BuildVenv, '-InstallDir', $InstallDir) }
}

function Page-Run([string]$name) {
    Py 'e2edata'                                  # the designs and files the page run reads (logs\e2e_inputs.json)
    PS-File $name 'tools\run_T6.ps1' @('-Stage', 'e2e', '-Venv', $Venv, '-Port', "$Port", '-E2EScript', 'tools\t24\e2e_T24.cjs', '-E2EOutDir', 'results\T24')
}

function Stage-Fps {
    $env:ROCKET_T24_FPS = '1'
    try { Page-Run 'laptopfps' } finally { Remove-Item Env:\ROCKET_T24_FPS }
}

function Stage-Printed {
    if ($Mm -le 0) { Fail 'measure the 100 mm bar on the printed page with a ruler or a caliper, then: tools\run_T24.ps1 -Stage printed -Mm <what it says>' }
    Py 'printed' @('--mm', $Mm.ToString([Globalization.CultureInfo]::InvariantCulture), '--paper', $Paper)
}

function Stage-Push {
    $now = (git rev-parse --abbrev-ref HEAD)
    if ($now -ne $branch) { Fail "push: on branch $now, not $branch" }
    git add -- results/T24
    if (@(git diff --cached --name-only).Count -gt 0) {
        git commit -q -m 'T24: laptop results (UX-RD4, STR-07)'
        if ($LASTEXITCODE -ne 0) { Fail 'push: git commit failed' }
    }
    Run-Logged 'pull' 'git' @('pull', '--no-rebase', '--no-edit', 'origin', $branch)
    Run-Logged 'push' 'git' @('push', 'origin', "HEAD:$branch")
}

Push-Location $repo
try {
    if (-not (Test-Path $py)) { Fail "$py not found (engine venv; tools\setup_env.ps1)" }
    $steps = [ordered]@{
        'env' = { Py 'env' }; 'engine' = { Py 'engine' }; 'app' = { Stage-App }; 'e2e' = { Page-Run 'e2e' }; 'laptopfps' = { Stage-Fps }
        'report' = { Py 'report' }; 'verify' = { PS-File 'verify_T24' 'tools\verify_T24.ps1' @() }; 'push' = { Stage-Push }
    }
    if ($Stage -eq 'printed') { Stage-Printed; Py 'report' }
    elseif ($Stage -ne 't24') { & $steps[$Stage]; if ($Stage -eq 'laptopfps') { Py 'report' } }
    else {
        $failed = @()
        foreach ($k in $steps.Keys) { try { & $steps[$k] } catch { Write-Host "$_" -ForegroundColor Red; $failed += $k } }
        if ($failed) { Fail ("steps failed: " + ($failed -join ', ')) }
    }
    Write-Host "run_T24 ${Stage}: done" -ForegroundColor Green
} finally { Pop-Location }
