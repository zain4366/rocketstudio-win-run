# run_T6.ps1 - T6 UI foundation on the laptop: rebuild and re-measure the T2 app (sidecar, shell,
# installer, launches, offline capture: verify_T2 K10 after the T6 sidecar/UI/shell changes), the
# chart benchmark in WebView2 (A8, ADR-008), the e2e run of the installed app over CDP (screenshots,
# keyboard, page switch, jobs, stale, coverage), the offline capture of the app as shipped touring
# itself, report, verify, push.
#
# Run from an ELEVATED PowerShell with Wi-Fi ON (the offline captures need admin; the T2 offline
# launches need the network off, which this script does by disabling the connected adapters for
# that stage only and turning them back on afterwards, also when something fails):
#   cd D:\rocket\rocketstudio
#   powershell -ExecutionPolicy Bypass -File tools\run_T6.ps1 -Stage all
#
# Stages (-Stage all runs them in this order; every step runs even if an earlier one failed, and
# whatever was measured is committed and pushed at the end - PLAN 11.0 rule 3):
#   env        versions (Python, Node, playwright-core, WebView2, GPUs)     -> results\T6\env.json
#   build      tools\run_T2.ps1 -Stage sidecar, tauri, installer (new sidecar, UI, shell)
#   t2measure  network adapters off -> tools\run_T2.ps1 -Stage measure (5 self-test launches) -> on
#   t2offline  tools\run_T2.ps1 -Stage offline (ETW capture of the T2 tour, Wi-Fi on)
#   bench      chart benchmark page in the installed app's WebView2 (repo UI via ROCKETSTUDIO_UI_DIR)
#   e2e        e2e run of the installed app over CDP (tools\t6\launch_T6.ps1 -Mode e2e)
#   capture    tools\offline_check.ps1 -Task T6 -Tour tools\t6\tour_T6.ps1: the app as shipped tours
#              itself (>= 100 s, every page) while ETW records its network events (Wi-Fi on)
#   t2report   tools\run_T2.ps1 -Stage report (results\T2\metrics.json with the new code hash)
#   report     results\T6\metrics.json, summary.md, ADR-008 measured section (python tools\run_T6.py report)
#   verify     tools\verify_T6.ps1, tools\verify_T2.ps1, tools\verify_all.ps1
#   push       commit results\T6, results\T2, ADR-008, Cargo.lock; pull --rebase; push the branch
# Logs: results\T6\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('all', 'env', 'build', 't2measure', 't2offline', 'bench', 'e2e', 'capture', 't2report', 'report', 'verify', 'push')]
    [string]$Stage,
    [string]$Venv = 'D:\rocket\venv',
    [string]$Node = '',
    [string]$PlaywrightCore = '',
    [int]$Port = 9333,
    [string]$E2EScript = '',      # T7: another e2e script through the same launcher (tools\t7\e2e_T7.cjs)
    [string]$E2EOutDir = '',      #     and its results folder (results\T7)
    [string]$E2EBrowserArgs = ''  # T28: switches for the app's web view, on a machine without a graphics card
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$out = Join-Path $repo 'results\T6'
$logDir = Join-Path $out 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
$env:ROCKET_PYTHON = Join-Path $Venv 'Scripts\python.exe'
$py = $env:ROCKET_PYTHON
$utf8 = New-Object System.Text.UTF8Encoding($false)
$branch = 'task/T6-ui-foundation'
$PW_PIN = '1.49.1'      # only if no Playwright is found in D:\flex (docs/licences.md row)

function Fail([string]$msg) { throw "run_T6 ${Stage}: FAIL - $msg" }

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

function Default-Routes { @(Get-NetRoute -DestinationPrefix '0.0.0.0/0', '::/0' -PolicyStore ActiveStore -ErrorAction SilentlyContinue | Where-Object { (Get-NetIPInterface -InterfaceIndex $_.ifIndex -AddressFamily $_.AddressFamily -ErrorAction SilentlyContinue).ConnectionState -eq 'Connected' }).Count }

function Find-Node {
    $c = @()
    if ($Node) { $c += $Node }
    $c += 'D:\flex\tools\node22\node.exe'
    $g = Get-Command node.exe -ErrorAction SilentlyContinue
    if ($g) { $c += $g.Source }
    foreach ($x in $c) { if ($x -and (Test-Path $x)) { return (Resolve-Path $x).Path } }
    Fail 'node.exe not found; pass -Node <path>'
}

function Find-PlaywrightCore([string]$nodeExe) {
    $c = @()
    if ($PlaywrightCore) { $c += $PlaywrightCore }
    if ($env:PLAYWRIGHT_CORE) { $c += $env:PLAYWRIGHT_CORE }
    $nodeDir = Split-Path $nodeExe
    $c += @((Join-Path $nodeDir 'node_modules\playwright-core'), (Join-Path $nodeDir 'node_modules\playwright\node_modules\playwright-core'),
            'D:\flex\node_modules\playwright-core', 'D:\rocket\t6-tools\node_modules\playwright-core')
    foreach ($x in $c) { if ($x -and (Test-Path (Join-Path $x 'package.json'))) { return (Resolve-Path $x).Path } }
    Write-Host 'searching D:\flex for playwright-core (one time, may take a minute)'
    $f = Get-ChildItem 'D:\flex' -Directory -Recurse -Depth 7 -Filter 'playwright-core' -ErrorAction SilentlyContinue |
        Where-Object { Test-Path (Join-Path $_.FullName 'package.json') } | Select-Object -First 1
    if ($f) { return $f.FullName }
    # last resort: the pinned version into a tools folder outside the repo (dev/test tool, not shipped)
    $npm = Join-Path $nodeDir 'npm.cmd'
    if (Test-Path $npm) {
        New-Item -ItemType Directory -Force -Path 'D:\rocket\t6-tools' | Out-Null
        & $npm install --no-save --prefix 'D:\rocket\t6-tools' "playwright-core@$PW_PIN" 2>&1 | Out-Host
        $p = 'D:\rocket\t6-tools\node_modules\playwright-core'
        if (Test-Path (Join-Path $p 'package.json')) { return $p }
    }
    Fail 'playwright-core not found; pass -PlaywrightCore <folder>'
}

function Tools-Env {
    $env:RS_T6_NODE = Find-Node
    $env:PLAYWRIGHT_CORE = Find-PlaywrightCore $env:RS_T6_NODE
    Write-Host "node: $($env:RS_T6_NODE); playwright-core: $($env:PLAYWRIGHT_CORE)"
}

function Stage-Env {
    Tools-Env
    $wv = ''
    foreach ($k in @('HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'HKCU:\Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}')) {
        $v = (Get-ItemProperty $k -ErrorAction SilentlyContinue).pv
        if ($v) { $wv = $v; break }
    }
    $gpus = @(Get-CimInstance Win32_VideoController | ForEach-Object { [ordered]@{ name = $_.Name; driver = $_.DriverVersion } })
    $nodeV = (& $env:RS_T6_NODE --version)
    $pwV = (Get-Content (Join-Path $env:PLAYWRIGHT_CORE 'package.json') -Raw | ConvertFrom-Json).version
    $os = Get-CimInstance Win32_OperatingSystem
    $scale = (Get-ItemProperty 'HKCU:\Control Panel\Desktop\WindowMetrics' -ErrorAction SilentlyContinue).AppliedDPI
    $info = [ordered]@{ date = (Get-Date -Format s); node = $nodeV; playwright_core = $pwV; playwright_core_path = $env:PLAYWRIGHT_CORE
                        webview2_runtime = $wv; gpus = $gpus; os = "$($os.Caption) $($os.Version)"; applied_dpi = $scale; admin = (Is-Admin)
                        default_routes = (Default-Routes) }
    [IO.File]::WriteAllText((Join-Path $logDir 'env_ps.json'), ($info | ConvertTo-Json -Depth 4), $utf8)
    Run-Logged 'env' $py @('-u', 'tools\run_T6.py', 'env')
}

function Restore-Vendor {
    # .gitattributes keeps the pinned vendor bytes (-text); files checked out before that rule may
    # carry CRLF. Re-checkout them so their SHA-256 matches the manifest (verify_T6 V1).
    $v = Join-Path $repo 'app\ui\shell\vendor'
    Get-ChildItem $v -Recurse -File | Where-Object { $_.Name -ne 'manifest.json' } | Remove-Item -Force
    git checkout -- app/ui/shell/vendor
    if ($LASTEXITCODE -ne 0) { Fail 'git checkout of app/ui/shell/vendor failed' }
    Write-Host 'vendor files re-checked out with their pinned bytes'
}

function Stage-Build {
    # A new build makes every earlier T2 launch and capture stale: remove them, so verify_T2 can only
    # pass on numbers measured with this build (the first T6 laptop run reused G1's launches).
    $t2 = Join-Path $repo 'results\T2\logs'
    Get-ChildItem $t2 -Filter 'launch_*' -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force
    Remove-Item (Join-Path $t2 'offline\offline_check_app.json') -Force -ErrorAction SilentlyContinue
    foreach ($s in @('sidecar', 'tauri', 'installer')) { PS-File "t2_$s" 'tools\run_T2.ps1' @('-Stage', $s) }
}

function Stage-T2Measure {
    if (-not (Is-Admin)) { Fail 'needs an elevated PowerShell (turns the network adapters off for the offline launches)' }
    # Every enabled physical adapter goes off, connected or not: with a wired or USB adapter up, Windows keeps Wi-Fi
    # disconnected and reconnects it as soon as the wired one goes (T16 laptop run, 2026-11-18: only "Ethernet 4" was Up,
    # Wi-Fi came back and all 5 launches had a default route, so verify_T2 K5a had no offline launch). The launches start
    # only after the machine has stayed without a default route for 10 s; otherwise the stage stops before measuring.
    $up = @(Get-NetAdapter -Physical -ErrorAction SilentlyContinue | Where-Object { $_.Status -in @('Up', 'Disconnected') })
    $names = @($up | ForEach-Object { $_.Name })
    [IO.File]::WriteAllText((Join-Path $logDir 'adapters_disabled.json'),
        (@{ adapters = $names; status = @($up | ForEach-Object { "$($_.Name): $($_.Status)" }); date = (Get-Date -Format s) } | ConvertTo-Json), $utf8)
    try {
        foreach ($a in $names) { Write-Host "network adapter off: $a"; Disable-NetAdapter -Name $a -Confirm:$false }
        for ($k = 0; $k -lt 30 -and (Default-Routes) -gt 0; $k++) { Start-Sleep -Seconds 1 }
        Start-Sleep -Seconds 10
        $left = Default-Routes
        Write-Host "default routes now: $left"
        if ($left -gt 0) {
            $via = @(Get-NetRoute -DestinationPrefix '0.0.0.0/0', '::/0' -PolicyStore ActiveStore -ErrorAction SilentlyContinue | ForEach-Object { $_.InterfaceAlias } | Sort-Object -Unique)
            Fail ("a default route is still up after the adapters went off (via: " + ($via -join ', ') + "); switch that connection off and run this stage again. Nothing was measured")
        }
        PS-File 't2_measure' 'tools\run_T2.ps1' @('-Stage', 'measure')
    } finally {
        foreach ($a in $names) { Write-Host "network adapter on: $a"; Enable-NetAdapter -Name $a -Confirm:$false -ErrorAction SilentlyContinue }
        for ($k = 0; $k -lt 120 -and (Default-Routes) -eq 0; $k++) { Start-Sleep -Seconds 1 }
        Write-Host "default routes after: $(Default-Routes)"
        Start-Sleep -Seconds 5
    }
}

function Wait-Online {
    for ($k = 0; $k -lt 120 -and (Default-Routes) -eq 0; $k++) { Start-Sleep -Seconds 1 }
    if ((Default-Routes) -eq 0) { Fail 'no default route: turn Wi-Fi on (the capture must see a working network)' }
}

function Webview-Exe {
    $roots = @("${env:ProgramFiles(x86)}\Microsoft\EdgeWebView\Application", "$env:ProgramFiles\Microsoft\EdgeWebView\Application")
    $c = @()
    foreach ($r in $roots) { if (Test-Path $r) { $c += Get-ChildItem $r -Directory | Where-Object { Test-Path (Join-Path $_.FullName 'msedgewebview2.exe') } } }
    $best = $c | Sort-Object { try { [version]$_.Name } catch { [version]'0.0' } } -Descending | Select-Object -First 1
    if ($best) { return (Join-Path $best.FullName 'msedgewebview2.exe') }
    return ''
}

function Stage-Bench {
    Tools-Env
    $ui = Join-Path $repo 'app\ui\shell'
    $bench = Join-Path $out 'bench\bench.json'
    PS-File 'bench' 'tools\t6\launch_T6.ps1' @('-Mode', 'bench', '-Port', "$Port", '-UiDir', $ui)
    $r = if (Test-Path $bench) { (Get-Content $bench -Raw | ConvertFrom-Json).gpu_renderer } else { '' }
    Write-Host "bench renderer: $r"
    if ($r -notmatch 'UHD|Intel') {
        # A8 measures on the Intel UHD 620: ask Windows for the power-saving GPU for WebView2 for this
        # run only (the T4 route), then restore the previous preference
        $wv = Webview-Exe
        $key = 'HKCU:\Software\Microsoft\DirectX\UserGpuPreferences'
        if (-not (Test-Path $key)) { New-Item -Path $key -Force | Out-Null }
        $old = (Get-ItemProperty $key -ErrorAction SilentlyContinue).$wv
        try {
            Set-ItemProperty -Path $key -Name $wv -Value 'GpuPreference=1;'
            Write-Host "re-running the benchmark with the power-saving GPU preference for $wv"
            PS-File 'bench_lowpower' 'tools\t6\launch_T6.ps1' @('-Mode', 'bench', '-Port', "$Port", '-UiDir', $ui, '-ExtraArgs', '--use-webgpu-power-preference=force-low-power')
        } finally {
            if ($null -eq $old) { Remove-ItemProperty -Path $key -Name $wv -ErrorAction SilentlyContinue } else { Set-ItemProperty -Path $key -Name $wv -Value $old }
        }
    }
}

function Stage-E2E {
    # UI run over CDP (screenshots, keyboard, page switch, jobs, stale, coverage, in-page request log)
    Tools-Env
    $more = @('-Mode', 'e2e', '-Port', "$Port")
    $name = 'e2e'
    if ($E2EScript) { $more += @('-Script', (Join-Path $repo $E2EScript), '-OutDir', (Join-Path $repo $E2EOutDir)); $name = 'e2e_' + [IO.Path]::GetFileNameWithoutExtension($E2EScript) }
    if ($E2EBrowserArgs) { $more += @('-ExtraArgs', $E2EBrowserArgs) }
    PS-File $name 'tools\t6\launch_T6.ps1' $more
}

function Stage-Capture {
    # verify_T6 O1 (b): ETW capture of the app as shipped (no remote-debugging port), Wi-Fi on,
    # while the UI tours itself through every page for at least 100 s (tools\t6\tour_T6.ps1)
    if (-not (Is-Admin)) { Fail 'needs an elevated PowerShell (ETW capture)' }
    Remove-Item (Join-Path $logDir 'offline\offline_check_app.json') -Force -ErrorAction SilentlyContinue
    Wait-Online
    PS-File 'capture' 'tools\offline_check.ps1' @('-Task', 'T6', '-Tour', 'tools\t6\tour_T6.ps1')
}

function Stage-Verify {
    $bad = @()
    foreach ($v in @('verify_T6', 'verify_T2', 'verify_all')) {
        try { PS-File $v "tools\$v.ps1" @() } catch { Write-Host "$_" -ForegroundColor Red; $bad += $v }
        Copy-Item (Join-Path $logDir "$v.log") (Join-Path $logDir "$v.txt") -Force -ErrorAction SilentlyContinue
    }
    if ($bad) { Fail ("failed: " + ($bad -join ', ')) }
}

function Stage-Push {
    # large capture files stay local (.gitignore); their JSON summaries are committed
    git add results/T6 results/T2 docs/adr/ADR-008-chart-library.md
    if (Test-Path 'app\src-tauri\Cargo.lock') { git add app/src-tauri/Cargo.lock }
    git commit -m "T6: laptop results"
    git pull --rebase --autostash origin $branch
    git push origin HEAD
    if ($LASTEXITCODE -ne 0) { Fail 'git push failed' }
}

Push-Location $repo
try {
    if (-not (Test-Path $py)) { Fail "$py not found (engine venv; tools\setup_env.ps1)" }
    switch ($Stage) {
        'env' { Stage-Env }
        'build' { Stage-Build }
        't2measure' { Stage-T2Measure }
        't2offline' { Wait-Online; PS-File 't2_offline' 'tools\run_T2.ps1' @('-Stage', 'offline') }
        'bench' { Stage-Bench }
        'e2e' { Stage-E2E }
        'capture' { Stage-Capture }
        't2report' { PS-File 't2_report' 'tools\run_T2.ps1' @('-Stage', 'report') }
        'report' { Run-Logged 'report' $py @('-u', 'tools\run_T6.py', 'report') }
        'verify' { Stage-Verify }
        'push' { Stage-Push }
        'all' {
            $sw = [Diagnostics.Stopwatch]::StartNew()
            if (-not (Is-Admin)) {
                Fail ('not elevated. Open PowerShell with "Run as administrator" (Start menu: right-click Windows PowerShell), ' +
                      'then run the same command again. The T2 offline launches and both offline captures need it; nothing was changed.')
            }
            Restore-Vendor
            $failed = @()
            $steps = [ordered]@{
                'env' = { Stage-Env }; 'build' = { Stage-Build }; 't2measure' = { Stage-T2Measure }
                't2offline' = { Wait-Online; PS-File 't2_offline' 'tools\run_T2.ps1' @('-Stage', 'offline') }
                'bench' = { Stage-Bench }; 'e2e' = { Stage-E2E }; 'capture' = { Stage-Capture }
                't2report' = { PS-File 't2_report' 'tools\run_T2.ps1' @('-Stage', 'report') }
                'report' = { Run-Logged 'report' $py @('-u', 'tools\run_T6.py', 'report') }
                'verify' = { Stage-Verify }
            }
            $times = [ordered]@{}
            foreach ($k in $steps.Keys) {
                $t = [Diagnostics.Stopwatch]::StartNew()
                try { & $steps[$k] } catch { Write-Host "$_" -ForegroundColor Red; $failed += $k }
                $times[$k] = [math]::Round($t.Elapsed.TotalMinutes, 2)
                Write-Host ("-- {0}: {1:N1} min{2}" -f $k, $t.Elapsed.TotalMinutes, $(if ($failed -contains $k) { ' (FAILED)' } else { '' }))
            }
            [IO.File]::WriteAllText((Join-Path $logDir 'all.json'), ([ordered]@{ failed = $failed; minutes = $sw.Elapsed.TotalMinutes; stage_minutes = $times
                date = (Get-Date -Format s); admin = (Is-Admin); branch = (git rev-parse --abbrev-ref HEAD); commit = (git rev-parse --short HEAD) } | ConvertTo-Json -Depth 3), $utf8)
            try { Wait-Online } catch { Write-Host "$_" -ForegroundColor Red }
            Stage-Push
            Write-Host ("all stages took {0:N1} min" -f $sw.Elapsed.TotalMinutes)
            if ($failed) { Fail ("steps failed: " + ($failed -join ', ') + " (results so far were pushed)") }
        }
    }
    Write-Host "run_T6 ${Stage}: done" -ForegroundColor Green
} finally { Pop-Location }
