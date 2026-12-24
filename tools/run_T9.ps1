# run_T9.ps1 - T9 Solid Motor pages and nozzle designer on the laptop: one command that re-measures what
# T9's code changes made stale, measures everything verify_T9 needs (engine numbers through the real
# sidecar and NASA CEA; the pages in the installed app over CDP), verifies T9 and everything before it,
# and pushes what it measured even if a step failed (PLAN 11.0 rule 3).
#
# Run from an ELEVATED PowerShell with Wi-Fi ON, on mains power, Power mode "Best performance":
#   cd D:\rocket\rocketstudio
#   git fetch origin; git checkout task/T9-solid-ui-nozzle; git pull
#   powershell -ExecutionPolicy Bypass -File tools\run_T9.ps1 -Stage all
#
# What T9 made stale (and why it is measured again here):
#   T5, T7  core, api and solid code changed (nozzle module, job kinds, routes); their hashes cover core and api
#   T2, T6  the UI (new pages, components, CSS) and the sidecar changed: the app is built again, launched,
#           its e2e runs and the offline captures are repeated
#   T8      solid code changed (stored burnback fronts, shared separation call): engine, openMotor
#           cross-check and report again
#   T3 and T1 are untouched (flight code, requirements.txt and the T1 thermo files are not changed).
#
# Stages (-Stage all runs them in this order; every step runs even if an earlier one failed):
#   env      engine\requirements.txt into D:\rocket\venv (no new pins in T9: ADR-009, own DXF writer); versions
#   t7       every stage of tools\run_T7.ps1 except verify and push (env, tables, engine, t5, build,
#            t2measure, t2offline, bench, e2e, t7e2e, capture, t2report, t6report, report)
#   t8       tools\run_T8.ps1 -Stage engine, openmotor, report
#   engine   tools\run_T9.py engine: nozzle and burnback numbers, jobs, stale graph, labels and exports
#            through the real sidecar with NASA CEA; V-NOZ golden cases    -> results\T9\engine.json, golden.json
#   e2e      the installed app over CDP: tools\t9\e2e_T9.cjs (Solid Motor and Nozzle pages, burnback fps on
#            the UHD 620, page switches during a job, UI cancel, stale test, 12 screenshots) -> results\T9\ui
#   report   metrics with the code hash; results\T9\summary.md
#   verify   verify_T9, verify_T8, verify_T7, verify_T6, verify_T5, verify_T3, verify_T2, verify_T1, verify_all
#   push     commit results and golden files, pull --rebase, push the branch
# Timed stages (t7's launches, engine cancels, e2e fps and switches) wait for a quiet CPU first and log
# the machine state (power source, power mode, load, busiest processes) in results\T9\logs\machine_state.jsonl.
# Logs: results\T9\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('all', 'env', 't7', 't8', 'engine', 'e2e', 'report', 'verify', 'push')]
    [string]$Stage,
    [string]$Venv = 'D:\rocket\venv',
    [int]$Port = 9333
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$out = Join-Path $repo 'results\T9'
$logDir = Join-Path $out 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
$env:ROCKET_PYTHON = Join-Path $Venv 'Scripts\python.exe'
$env:ROCKET_T9_SOURCE = 'laptop'
$env:ROCKET_REQUIRE_SKFMM = '1'
$py = $env:ROCKET_PYTHON
$utf8 = New-Object System.Text.UTF8Encoding($false)
$branch = 'task/T9-solid-ui-nozzle'

function Fail([string]$msg) { throw "run_T9 ${Stage}: FAIL - $msg" }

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

function Py([string]$s) { Run-Logged $s $py @('-u', 'tools\run_T9.py', $s) }

function Stage-Env {
    Run-Logged 'pip_engine' $py @('-m', 'pip', 'install', '--disable-pip-version-check', '--require-virtualenv', '--only-binary=:all:',
        '-r', 'engine\requirements.txt')
    & $py -m pip freeze --all | Set-Content -Path (Join-Path $logDir 'pip_freeze_engine.txt') -Encoding UTF8
    Py 'env'
}

function Stage-T7 {
    $bad = @()
    foreach ($s in @('env', 'tables', 'engine', 't5', 'build', 't2measure', 't2offline', 'bench', 'e2e', 't7e2e', 'capture',
                     't2report', 't6report', 'report')) {
        if ($s -in @('t2measure', 'bench', 'e2e')) { try { Wait-Quiet "t7 $s" } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow } }
        try { PS-File "t7_$s" 'tools\run_T7.ps1' @('-Stage', $s, '-Venv', $Venv, '-Port', "$Port") }
        catch { Write-Host "$_" -ForegroundColor Red; $bad += $s }
    }
    if ($bad) { Fail ("T7 stages failed: " + ($bad -join ', ')) }
}

function Stage-T8 {
    $bad = @()
    foreach ($s in @('engine', 'openmotor', 'report')) {
        if ($s -eq 'engine') { try { Wait-Quiet 't8 engine' } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow } }
        try { PS-File "t8_$s" 'tools\run_T8.ps1' @('-Stage', $s, '-Venv', $Venv, '-Port', "$Port") }
        catch { Write-Host "$_" -ForegroundColor Red; $bad += $s }
    }
    if ($bad) { Fail ("T8 stages failed: " + ($bad -join ', ')) }
}

function Stage-Engine {
    try { Wait-Quiet 't9 engine' } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow }
    Py 'engine'
}

function Stage-E2E {
    # the installed app (built by the t7 stage) launched by the T6 launcher, driven over CDP
    try { Wait-Quiet 't9 e2e' 300 10 10 } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow }
    PS-File 't9e2e' 'tools\run_T6.ps1' @('-Stage', 'e2e', '-Venv', $Venv, '-Port', "$Port", '-E2EScript', 'tools\t9\e2e_T9.cjs', '-E2EOutDir', 'results\T9')
}

function Stage-Verify {
    $bad = @()
    foreach ($v in @('verify_T9', 'verify_T8', 'verify_T7', 'verify_T6', 'verify_T5', 'verify_T3', 'verify_T2', 'verify_T1', 'verify_all')) {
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
    if (-not $online) { Fail 'push: GitHub not reachable after 5 min (Wi-Fi off?). Results are on disk; turn Wi-Fi on and run: tools\run_T9.ps1 -Stage push' }
    $paths = @('results/T9', 'results/T8', 'results/T7', 'results/T6', 'results/T5', 'results/T3', 'results/T2', 'results/T1', 'data/propellants/tables', 'engine/tests/golden',
               'docs/adr/ADR-008-chart-library.md', 'app/src-tauri/Cargo.lock') | Where-Object { Test-Path $_ }
    Say ("push: adding " + ($paths -join ', '))
    git add -- @paths
    if ($LASTEXITCODE -ne 0) { Fail "push: git add failed (exit $LASTEXITCODE)" }
    $staged = @(git diff --cached --name-only)
    Say "push: $($staged.Count) files staged"
    if ($staged.Count -gt 0) {
        git commit -q -m "T9: laptop results"
        if ($LASTEXITCODE -ne 0) { Fail "push: git commit failed (exit $LASTEXITCODE)" }
    }
    $ahead = [int](git rev-list --count "origin/$branch..HEAD" 2>$null)
    git fetch -q origin $branch 2>&1 | ForEach-Object { Say "$_" }
    if ($LASTEXITCODE -ne 0) { Fail "push: git fetch failed (exit $LASTEXITCODE, see $log)" }
    git rebase --autostash "origin/$branch" 2>&1 | ForEach-Object { Say "$_" }
    if ($LASTEXITCODE -ne 0) { git rebase --abort 2>&1 | Out-Null; Fail 'push: rebase on the remote branch failed (conflict); nothing was pushed, local commit kept' }
    $ahead = [int](git rev-list --count "origin/$branch..HEAD")
    if ($ahead -eq 0) { Fail 'push: nothing to push (no measured results were found under results/T9 or the other result folders)' }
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
        'env'    = { Stage-Env }
        't7'     = { Stage-T7 }
        't8'     = { Stage-T8 }
        'engine' = { Stage-Engine }
        'e2e'    = { Stage-E2E }
        'report' = { Py 'report' }
        'verify' = { Stage-Verify }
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
        try { Machine-State 'start of run_T9' | Out-Null } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow }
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
        if ($failed) { Fail ("steps failed: " + ($failed -join ', ') + $(if ($failed -contains 'push') { ' (results are on disk, NOT pushed: run tools\run_T9.ps1 -Stage push)' } else { ' (results so far were pushed)' })) }
    }
    Write-Host "run_T9 ${Stage}: done" -ForegroundColor Green
} finally { Pop-Location }
