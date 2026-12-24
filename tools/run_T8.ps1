# run_T8.ps1 - T8 solid motor on the laptop: one command that installs the new pins, re-measures what
# T8's code changes made stale (T7, and through it T5, T2 and T6), measures everything verify_T8 needs
# (including the dev-only openMotor cross-check), verifies, and pushes what it measured even if a step
# failed (PLAN 11.0 rule 3).
#
# Run from an ELEVATED PowerShell with Wi-Fi ON:
#   cd D:\rocket\rocketstudio
#   git fetch origin; git checkout task/T8-solid-engine; git pull
#   powershell -ExecutionPolicy Bypass -File tools\run_T8.ps1 -Stage all
#
# Stages (-Stage all runs them in this order; every step runs even if an earlier one failed):
#   env        engine\requirements.txt (scikit-fmm, PyYAML pinned) into D:\rocket\venv and, through
#              tools\run_T2.ps1 -Stage venv, into the build venv D:\rocket\venv-t2; versions -> results\T8\env.json
#   t3         tools\run_T3.ps1 -Stage measure, then -Stage offline (report included): the T3 hash covers
#              engine\requirements.txt, which T8 changed (two new pins)
#   t7         every stage of tools\run_T7.ps1 except verify and push: env, tables, engine, t5, build
#              (sidecar now with the solid motor), t2measure, t2offline, bench, e2e, t7e2e, capture,
#              t2report, t6report, report. T7's own laptop run has not happened yet, and T8 changed
#              core, api and propellants code, so T5, T6, T7 (and T2) results are all measured again here.
#   engine     tools\run_T8.py engine (scikit-fmm required)             -> results\T8\engine.json, golden.json
#   openmotor  dev-only cross-check: D:\rocket\venv-om (numpy, scipy, scikit-fmm, scikit-image, PyYAML, Cython),
#              openMotor checkout D:\rocket\ref\openMotor at $OpenMotorCommit (GPL-3.0: never bundled,
#              never copied into the repo; its Cython extension built in place with MSVC),
#              tools\t8\openmotor_run.py there, then run_T8.py openmotor
#                                                                      -> results\T8\openmotor.json
#   report     metrics with the code hash; results\T8\summary.md
#   verify     verify_T8, verify_T7, verify_T6, verify_T5, verify_T3, verify_T2, verify_T1, verify_all
#   push       commit results, tables and golden files, pull --rebase, push the branch
# Logs: results\T8\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('all', 'env', 't3', 't7', 'engine', 'openmotor', 'report', 'verify', 'push')]
    [string]$Stage,
    [string]$Venv = 'D:\rocket\venv',
    [string]$VenvOM = 'D:\rocket\venv-om',
    [string]$OpenMotorDir = 'D:\rocket\ref\openMotor',
    [string]$OpenMotorCommit = 'dcc7fd62045d',
    [int]$Port = 9333
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$out = Join-Path $repo 'results\T8'
$logDir = Join-Path $out 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
$env:ROCKET_PYTHON = Join-Path $Venv 'Scripts\python.exe'
$env:ROCKET_T8_SOURCE = 'laptop'
$env:ROCKET_REQUIRE_SKFMM = '1'
$py = $env:ROCKET_PYTHON
$utf8 = New-Object System.Text.UTF8Encoding($false)
$branch = 'task/T8-solid-engine'
$omMotors = @('bates_knsb.ric', 'finocyl_apcp.ric', 'moon_apcp.ric')

function Fail([string]$msg) { throw "run_T8 ${Stage}: FAIL - $msg" }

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

function Py([string]$s) { Run-Logged $s $py @('-u', 'tools\run_T8.py', $s) }

function Is-Admin { ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) }

function Base-Python {
    # the Python the engine venv was made from (pyvenv.cfg "home"), so venv-om uses the same one
    $cfg = Join-Path $Venv 'pyvenv.cfg'
    if (-not (Test-Path $cfg)) { Fail "$cfg not found (engine venv; tools\setup_env.ps1)" }
    $home_ = ((Get-Content $cfg | Where-Object { $_ -match '^\s*home\s*=' }) -replace '^\s*home\s*=\s*', '').Trim()
    $exe = Join-Path $home_ 'python.exe'
    if (-not (Test-Path $exe)) { Fail "base Python $exe not found" }
    return $exe
}

function Restore-Vendor {
    $v = Join-Path $repo 'app\ui\shell\vendor'
    Get-ChildItem $v -Recurse -File | Where-Object { $_.Name -ne 'manifest.json' } | Remove-Item -Force
    git checkout -- app/ui/shell/vendor
    if ($LASTEXITCODE -ne 0) { Fail 'git checkout of app/ui/shell/vendor failed' }
}

function Stage-Env {
    Run-Logged 'pip_engine' $py @('-m', 'pip', 'install', '--disable-pip-version-check', '--require-virtualenv', '--only-binary=:all:',
        '-r', 'engine\requirements.txt')
    & $py -m pip freeze --all | Set-Content -Path (Join-Path $logDir 'pip_freeze_engine.txt') -Encoding UTF8
    PS-File 't2_venv' 'tools\run_T2.ps1' @('-Stage', 'venv')
    Py 'env'
}

function Machine-State([string]$when) {
    # Power source, power plan and CPU load next to the T2 launch timings (verify_T2 K1). Round 2:
    # every part of the launch (sidecar, WebView2 window, page parse) was 1.5-2x slower than in the
    # T6 round on unchanged shell code, which points at the machine rather than the app.
    $bat = @(Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue)
    $ac = if ($bat.Count -eq 0) { 'no battery' } elseif ($bat[0].BatteryStatus -eq 2) { 'AC' } else { "battery (status $($bat[0].BatteryStatus), $($bat[0].EstimatedChargeRemaining) %)" }
    $plan = ((powercfg /getactivescheme) 2>$null | Out-String).Trim()
    $cpu = @(Get-CimInstance Win32_Processor -ErrorAction SilentlyContinue)
    $load = ($cpu | Measure-Object -Property LoadPercentage -Average).Average
    $mhz = ($cpu | Select-Object -First 1).CurrentClockSpeed
    $max = ($cpu | Select-Object -First 1).MaxClockSpeed
    # Round 3: 23-29 % CPU load never settled in 120 s. Name the processes using it (CPU seconds
    # over 5 s, all cores; 100 % of one core = 5 s), so the log says what was running.
    $a = @{}; Get-Process -ErrorAction SilentlyContinue | ForEach-Object { try { $a[$_.Id] = $_.TotalProcessorTime.TotalSeconds } catch {} }
    Start-Sleep -Seconds 5
    $top = @(Get-Process -ErrorAction SilentlyContinue | ForEach-Object {
        try { if ($a.ContainsKey($_.Id)) { [pscustomobject]@{ name = $_.ProcessName; pid = $_.Id; cpu_s = [math]::Round($_.TotalProcessorTime.TotalSeconds - $a[$_.Id], 2) } } } catch {}
    } | Where-Object { $_.name -ne 'Idle' -and $_.cpu_s -gt 0.05 } | Sort-Object cpu_s -Descending | Select-Object -First 8)
    # Windows 10/11 power mode slider (an overlay on the Balanced plan): registry, AC value
    $ov = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Power\User\PowerSchemes' -ErrorAction SilentlyContinue).ActiveOverlayAcPowerScheme
    $modes = @{ 'ded574b5-45a0-4f42-8737-46345c09c238' = 'best performance'; '961cc777-2547-4f9d-8174-7d86181b8a7a' = 'best power efficiency'; '00000000-0000-0000-0000-000000000000' = 'balanced' }
    $mode = if ($ov -and $modes.ContainsKey("$ov")) { $modes["$ov"] } elseif ($ov) { "overlay $ov" } else { 'balanced (no overlay set)' }
    $topText = ($top | ForEach-Object { "$($_.name) $($_.cpu_s) s" }) -join ', '
    $row = [ordered]@{ when = $when; date = (Get-Date -Format s); power = $ac; plan = $plan; power_mode = $mode; cpu_load_pct = $load; clock_MHz = $mhz; max_clock_MHz = $max;
                       top_cpu_5s = $top; logical_cpus = [Environment]::ProcessorCount }
    $line = ($row | ConvertTo-Json -Compress)
    [IO.File]::AppendAllText((Join-Path $logDir 'machine_state.jsonl'), $line + "`r`n")
    Write-Host "machine: $when, power $ac, mode $mode, CPU $load % at $mhz/$max MHz; busiest over 5 s: $topText" -ForegroundColor Cyan
    if ($row.power_mode -ne 'best performance') { Write-Host "NOTE: power mode is $($row.power_mode). The timing checks (verify_T2 K1/K2, verify_T3 F8, cancel times) were met on this laptop before; set Settings > System > Power > Power mode: Best performance." -ForegroundColor Yellow }
    if ($ac -like 'battery*') { Write-Host 'NOTE: on battery. The T2 launch timings (verify_T2 K1) are measured on mains power; plug the charger in.' -ForegroundColor Yellow }
    return $row
}

function Cpu-Load {
    # Total CPU % from the performance counter (PDH); WMI only as a fallback: polling WMI every
    # second keeps WmiPrvSE busy (round 4 listed it among the busiest processes).
    try { return [math]::Round((Get-Counter '\Processor(_Total)\% Processor Time' -SampleInterval 1 -MaxSamples 1 -ErrorAction Stop).CounterSamples[0].CookedValue, 1) }
    catch { Start-Sleep -Seconds 1; return (Get-CimInstance Win32_Processor -ErrorAction SilentlyContinue | Measure-Object -Property LoadPercentage -Average).Average }
}

function Wait-Quiet([string]$before, [int]$maxS = 120, [double]$below = 15, [int]$needS = 5) {
    # Timed measurements (T2 launches, T3 3-DOF and RocketPy timings) should not share the CPU
    # with background work: wait until the load stays below $below % for $needS s, at most
    # $maxS s. The wait and the load are logged in machine_state.jsonl; nothing is skipped.
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $quiet = 0
    $last = $null
    while ($sw.Elapsed.TotalSeconds -lt $maxS -and $quiet -lt $needS) {
        $last = Cpu-Load
        if ($null -ne $last -and $last -lt $below) { $quiet++ } else { $quiet = 0 }
    }
    $settled = if ($quiet -ge $needS) { "settled below $below %" } else { "did NOT settle below $below % (last $last %)" }
    Machine-State ("before $before, waited {0:N0} s, {1}" -f $sw.Elapsed.TotalSeconds, $settled) | Out-Null
}

function Stage-T7 {
    $bad = @()
    foreach ($s in @('env', 'tables', 'engine', 't5', 'build', 't2measure', 't2offline', 'bench', 'e2e', 't7e2e', 'capture',
                     't2report', 't6report', 'report')) {
        if ($s -eq 't2measure') { try { Wait-Quiet 't2measure' } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow } }
        try { PS-File "t7_$s" 'tools\run_T7.ps1' @('-Stage', $s, '-Venv', $Venv, '-Port', "$Port") }
        catch { Write-Host "$_" -ForegroundColor Red; $bad += $s }
    }
    if ($bad) { Fail ("T7 stages failed: " + ($bad -join ', ')) }
}

function Stage-T3 {
    # Round 4: the T3 set ran minutes after a restart while Defender and telemetry were busy;
    # 3-DOF and RocketPy times in it were up to 1.8x those of the timing stage 10 min later.
    # Wait for a quiet machine first (up to 5 min, < 10 % for 10 s).
    try { Wait-Quiet 't3 measure' 300 10 10 } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow }
    $bad = @()
    foreach ($s in @('measure', 'offline')) {
        try { PS-File "t3_$s" 'tools\run_T3.ps1' @('-Stage', $s, '-Venv', $Venv) } catch { Write-Host "$_" -ForegroundColor Red; $bad += $s }
    }
    if ($bad) { Fail ("T3 stages failed: " + ($bad -join ', ')) }
}

function Stage-OpenMotor {
    $base = Base-Python
    $pyOM = Join-Path $VenvOM 'Scripts\python.exe'
    if (-not (Test-Path $pyOM)) {
        Run-Logged 'om_venv' $base @('-m', 'venv', $VenvOM)
    }
    Run-Logged 'om_pip' $pyOM @('-m', 'pip', 'install', '--disable-pip-version-check', '--require-virtualenv', '--prefer-binary',
        'numpy', 'scipy', 'scikit-fmm', 'scikit-image', 'PyYAML', 'cython', 'setuptools')
    & $pyOM -m pip freeze --all | Set-Content -Path (Join-Path $logDir 'pip_freeze_openmotor.txt') -Encoding UTF8
    if (-not (Test-Path (Join-Path $OpenMotorDir '.git'))) {
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $OpenMotorDir) | Out-Null
        Run-Logged 'om_clone' 'git' @('clone', 'https://github.com/reilleya/openMotor', $OpenMotorDir)
    }
    Run-Logged 'om_fetch' 'git' @('-C', $OpenMotorDir, 'fetch', 'origin')
    Run-Logged 'om_checkout' 'git' @('-C', $OpenMotorDir, 'checkout', '--detach', $OpenMotorCommit)
    # motorlib needs openMotor's small Cython extension (mathlib._find_perimeter_cy), built in place with
    # the MSVC build tools that the Tauri build already needs. If this fails, X1 stays FAIL: openMotor is
    # never run with a substitute for its own code.
    Push-Location $OpenMotorDir
    try { Run-Logged 'om_build_ext' $pyOM @('setup.py', 'build_ext', '--inplace') } finally { Pop-Location }
    $files = $omMotors | ForEach-Object { Join-Path $repo "engine\tests\data\ric\$_" }
    Run-Logged 'om_run' $pyOM (@('-u', (Join-Path $repo 'tools\t8\openmotor_run.py'), $OpenMotorDir, (Join-Path $logDir 'openmotor_raw.json')) + $files)
    Py 'openmotor'
}

function Stage-Verify {
    $bad = @()
    foreach ($v in @('verify_T8', 'verify_T7', 'verify_T6', 'verify_T5', 'verify_T3', 'verify_T2', 'verify_T1', 'verify_all')) {
        try { PS-File $v "tools\$v.ps1" @() } catch { Write-Host "$_" -ForegroundColor Red; $bad += $v }
        Copy-Item (Join-Path $logDir "$v.log") (Join-Path $logDir "$v.txt") -Force -ErrorAction SilentlyContinue
    }
    if ($bad) { Fail ("failed: " + ($bad -join ', ')) }
}

function Stage-Push {
    # Each step says what went wrong; -Stage push can be run on its own after a measurement run.
    # git writes progress ("To https://github.com/...") to stderr. In Windows PowerShell 5.1 that
    # stderr, redirected under ErrorActionPreference 'Stop', became a terminating error after the
    # push had already landed (round 2: "push failed" while 27c1653 was on GitHub). Exit codes and
    # the ls-remote comparison below decide success; this function's preference only.
    $ErrorActionPreference = 'Continue'
    $log = Join-Path $logDir 'push.log'
    function Say([string]$m) { Write-Host $m; [IO.File]::AppendAllText($log, $m + "`r`n") }
    [IO.File]::WriteAllText($log, '')
    $now = (git rev-parse --abbrev-ref HEAD)
    if ($now -ne $branch) { Fail "push: on branch $now, not $branch" }
    # the T7/T2 offline stages turn the network adapters off; make sure they are back on
    Get-NetAdapter -Physical -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq 'Disabled' } | ForEach-Object {
        Say "push: enabling network adapter $($_.Name)"; Enable-NetAdapter -Name $_.Name -Confirm:$false -ErrorAction SilentlyContinue }
    $online = $false
    for ($k = 0; $k -lt 300; $k++) {
        if (@(Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue).Count -gt 0) {
            git ls-remote --heads origin $branch *> $null
            if ($LASTEXITCODE -eq 0) { $online = $true; break }
        }
        Start-Sleep -Seconds 1
    }
    if (-not $online) { Fail 'push: GitHub not reachable after 5 min (Wi-Fi off?). Results are on disk; turn Wi-Fi on and run: tools\run_T8.ps1 -Stage push' }
    $paths = @('results/T8', 'results/T7', 'results/T6', 'results/T5', 'results/T3', 'results/T2', 'results/T1', 'data/propellants/tables', 'engine/tests/golden',
               'docs/adr/ADR-008-chart-library.md', 'app/src-tauri/Cargo.lock') | Where-Object { Test-Path $_ }
    Say ("push: adding " + ($paths -join ', '))
    git add -- @paths
    if ($LASTEXITCODE -ne 0) { Fail "push: git add failed (exit $LASTEXITCODE)" }
    $staged = @(git diff --cached --name-only)
    Say "push: $($staged.Count) files staged"
    if ($staged.Count -gt 0) {
        git commit -q -m "T8: laptop results"
        if ($LASTEXITCODE -ne 0) { Fail "push: git commit failed (exit $LASTEXITCODE)" }
    }
    $ahead = [int](git rev-list --count "origin/$branch..HEAD" 2>$null)
    git fetch -q origin $branch 2>&1 | ForEach-Object { Say "$_" }
    if ($LASTEXITCODE -ne 0) { Fail "push: git fetch failed (exit $LASTEXITCODE, see $log)" }
    git rebase --autostash "origin/$branch" 2>&1 | ForEach-Object { Say "$_" }
    if ($LASTEXITCODE -ne 0) { git rebase --abort 2>&1 | Out-Null; Fail 'push: rebase on the remote branch failed (conflict); nothing was pushed, local commit kept' }
    $ahead = [int](git rev-list --count "origin/$branch..HEAD")
    if ($ahead -eq 0) { Fail 'push: nothing to push (no measured results were found under results/T8 or the other result folders)' }
    $ok = $false
    for ($k = 1; $k -le 3 -and -not $ok; $k++) {
        git push origin "HEAD:$branch" 2>&1 | ForEach-Object { Say "$_" }
        $ok = ($LASTEXITCODE -eq 0)
        if (-not $ok) { Say "push: attempt $k failed"; Start-Sleep -Seconds 10 }
    }
    if (-not $ok) { Fail "push: git push failed 3 times (see $log)" }
    $remote = ((git ls-remote --heads origin $branch) -split '\s+')[0]
    $local = (git rev-parse HEAD)
    if ($remote -ne $local) { Fail "push: the remote branch is at $remote, not $local" }
    Say "push: done, $ahead commit(s), remote at $($local.Substring(0, 7))"
}

Push-Location $repo
try {
    if (-not (Test-Path $py)) { Fail "$py not found (engine venv; tools\setup_env.ps1)" }
    $steps = [ordered]@{
        'env'       = { Stage-Env }
        't3'        = { Stage-T3 }
        't7'        = { Stage-T7 }
        'engine'    = { Py 'engine' }
        'openmotor' = { Stage-OpenMotor }
        'report'    = { Py 'report' }
        'verify'    = { Stage-Verify }
    }
    if ($Stage -eq 'push') { Stage-Push }
    elseif ($Stage -ne 'all') { & $steps[$Stage] }
    else {
        $sw = [Diagnostics.Stopwatch]::StartNew()
        if (-not (Is-Admin)) {
            Fail ('not elevated. Open PowerShell with "Run as administrator" (Start menu: right-click Windows PowerShell), ' +
                  'then run the same command again. The T7/T2 offline launches and captures need it; nothing was changed.')
        }
        $now = (git rev-parse --abbrev-ref HEAD)
        if ($now -ne $branch) { Fail "on branch $now; run: git fetch origin; git checkout $branch; git pull   (nothing was changed)" }
        Restore-Vendor
        try { Machine-State 'start of run_T8' | Out-Null } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow }
        $failed = @()
        $times = [ordered]@{}
        foreach ($k in $steps.Keys) {
            $t = [Diagnostics.Stopwatch]::StartNew()
            try { & $steps[$k] } catch { Write-Host "$_" -ForegroundColor Red; $failed += $k }
            $times[$k] = [math]::Round($t.Elapsed.TotalMinutes, 2)
            Write-Host ("-- {0}: {1:N1} min{2}" -f $k, $t.Elapsed.TotalMinutes, $(if ($failed -contains $k) { ' (FAILED)' } else { '' }))
        }
        [IO.File]::WriteAllText((Join-Path $logDir 'all.json'), ([ordered]@{ failed = $failed; minutes = $sw.Elapsed.TotalMinutes; stage_minutes = $times
            date = (Get-Date -Format s); admin = (Is-Admin); branch = $now; commit = (git rev-parse --short HEAD) } | ConvertTo-Json -Depth 3), $utf8)
        try { Stage-Push } catch { Write-Host "$_" -ForegroundColor Red; $failed += 'push' }
        Write-Host ("all stages took {0:N1} min" -f $sw.Elapsed.TotalMinutes)
        if ($failed) { Fail ("steps failed: " + ($failed -join ', ') + $(if ($failed -contains 'push') { ' (results are on disk, NOT pushed: run tools\run_T8.ps1 -Stage push)' } else { ' (results so far were pushed)' })) }
    }
    Write-Host "run_T8 ${Stage}: done" -ForegroundColor Green
} finally { Pop-Location }
