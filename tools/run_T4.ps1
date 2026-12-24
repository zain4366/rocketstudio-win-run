# run_T4.ps1 - T4 CFD spike on the laptop: GPU inventory, build the spike window, run the WebGPU
# solver on both GPUs, f64 CPU reference, pack and push the raw results.
# Usage (repo root):  powershell -ExecutionPolicy Bypass -File tools\run_T4.ps1 -Stage <name>
#
# Stages, in order (-Stage all runs them all, about 1-2 h, mostly the UHD 620 run):
#   info    dxdiag /t, display-driver registry (VRAM) and Win32_VideoController -> raw\gpu_info.json
#   build   cargo build of app\gpu-spike (reuses T2's compiled Tauri crates via CARGO_TARGET_DIR)
#   gpu     run the spike window on one GPU (-Run hp = high-performance / RX 540, lp = low-power /
#           UHD 620); samples GPU memory counters while it runs; tries Chromium switches and a
#           temporary Windows per-app GPU preference for msedgewebview2.exe (restored afterwards)
#           until WebGPU reports the wanted vendor
#   cpu     NumPy f64 run of the same Sod case (verify_T4 K3)
#   pack    gzip the raw JSON dumps (raw\<run>\*.json -> *.json.gz)
#   push    commit results\T4 (+ app\gpu-spike\Cargo.lock) and push the branch
# Logs: results\T4\logs\<stage>.log; raw results: results\T4\raw\
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('all', 'info', 'build', 'gpu', 'cpu', 'pack', 'push')]
    [string]$Stage,
    [ValidateSet('hp', 'lp')]
    [string]$Run = 'hp',
    [string]$Venv = 'D:\rocket\venv',
    [string]$Cargo = '',
    [int]$TimeoutMin = 150,
    [string]$Config = ''
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$logDir = Join-Path $repo 'results\T4\logs'
$raw = Join-Path $repo 'results\T4\raw'
New-Item -ItemType Directory -Force -Path $logDir, $raw | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
$py = Join-Path $Venv 'Scripts\python.exe'
$crate = Join-Path $repo 'app\gpu-spike'
$target = Join-Path $repo 'app\src-tauri\target'
$exe = Join-Path $target 'release\rocketstudio-gpu-spike.exe'
$utf8 = New-Object System.Text.UTF8Encoding($false)
$branch = 'task/T4-cfd-spike'

function Fail([string]$msg) { throw "run_T4 ${Stage}: FAIL - $msg" }

function Run-Logged([string]$name, [string]$file, [string[]]$argv) {
    $log = Join-Path $logDir "$name.log"
    Write-Host "== $name ==  ($file $($argv -join ' '))"
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    [IO.File]::WriteAllText($log, '')
    & $file @argv 2>&1 | ForEach-Object { $line = "$_"; Write-Host $line; [IO.File]::AppendAllText($log, $line + "`r`n") }
    $code = $LASTEXITCODE
    $ErrorActionPreference = $old
    if ($code -ne 0) { Fail "$name exited with $code (log: $log)" }
}

function Find-Cargo {
    $c = @()
    if ($Cargo) { $c += $Cargo }
    $onPath = Get-Command cargo.exe -ErrorAction SilentlyContinue
    if ($onPath) { $c += $onPath.Source }
    $c += @("$env:USERPROFILE\.cargo\bin\cargo.exe", 'D:\flex\tools\cargo\bin\cargo.exe')
    foreach ($x in $c) { if ($x -and (Test-Path $x)) { return $x } }
    $f = Get-ChildItem 'D:\flex' -Recurse -Depth 4 -Filter 'cargo.exe' -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($f) { return $f.FullName }
    Fail 'cargo.exe not found; pass -Cargo <path>'
}

function Stage-Info {
    $dx = Join-Path $raw 'dxdiag.txt'
    if (Test-Path $dx) { Remove-Item $dx -Force }
    Write-Host '== dxdiag /t (about 10-30 s) =='
    Start-Process -FilePath 'dxdiag.exe' -ArgumentList @('/whql:off', '/t', $dx) -Wait
    for ($k = 0; $k -lt 60 -and -not (Test-Path $dx); $k++) { Start-Sleep -Seconds 1 }
    if (-not (Test-Path $dx)) { Fail 'dxdiag did not write its report' }
    $reg = @()
    $cls = 'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}'
    Get-ChildItem $cls -ErrorAction SilentlyContinue | Where-Object { $_.PSChildName -match '^\d{4}$' } | ForEach-Object {
        $p = Get-ItemProperty $_.PSPath -ErrorAction SilentlyContinue
        $mem = $p.'HardwareInformation.qwMemorySize'
        if ($null -eq $mem) { $m2 = $p.'HardwareInformation.MemorySize'; if ($m2 -is [byte[]]) { $mem = [BitConverter]::ToUInt32($m2, 0) } else { $mem = $m2 } }
        $reg += [ordered]@{ key = $_.PSChildName; driver_desc = $p.DriverDesc; driver_version = $p.DriverVersion; qw_memory_size = $mem }
    }
    $wmi = @(Get-CimInstance Win32_VideoController | ForEach-Object {
        [ordered]@{ name = $_.Name; adapter_ram = $_.AdapterRAM; driver_version = $_.DriverVersion; pnp = $_.PNPDeviceID } })
    $cs = Get-CimInstance Win32_ComputerSystem
    $os = Get-CimInstance Win32_OperatingSystem
    $info = [ordered]@{ date = (Get-Date -Format s); registry = $reg; wmi = $wmi
                        ram_bytes = $cs.TotalPhysicalMemory; os = "$($os.Caption) $($os.Version)" }
    [IO.File]::WriteAllText((Join-Path $raw 'gpu_info_ps.json'), ($info | ConvertTo-Json -Depth 5), $utf8)
    Run-Logged 'gpuinfo' $py @('-I', 'tools\run_T4.py', 'gpuinfo')
}

function Stage-Build {
    $cargoExe = Find-Cargo
    Write-Host "cargo: $cargoExe"
    $lock = Join-Path $crate 'Cargo.lock'
    if (-not (Test-Path $lock)) { Copy-Item (Join-Path $repo 'app\src-tauri\Cargo.lock') $lock }
    $env:CARGO_TARGET_DIR = $target
    $argv = @('build', '--release', '--manifest-path', (Join-Path $crate 'Cargo.toml'), '--features', 'tauri/custom-protocol')
    $log = Join-Path $logDir 'cargo_build.log'
    Write-Host "== cargo build (offline first; reuses T2's compiled crates) =="
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    & $cargoExe @($argv + @('--offline')) 2>&1 | ForEach-Object { $l = "$_"; Write-Host $l; [IO.File]::AppendAllText($log, $l + "`r`n") }
    $code = $LASTEXITCODE
    if ($code -ne 0) {
        Write-Host 'offline build failed; retrying with crates.io access' -ForegroundColor Yellow
        & $cargoExe @argv 2>&1 | ForEach-Object { $l = "$_"; Write-Host $l; [IO.File]::AppendAllText($log, $l + "`r`n") }
        $code = $LASTEXITCODE
    }
    $ErrorActionPreference = $old
    if ($code -ne 0 -or -not (Test-Path $exe)) { Fail "cargo build failed (log: $log)" }
    Write-Host "built $exe"
}

function Webview-Pids([datetime]$since) {
    @(Get-Process msedgewebview2 -ErrorAction SilentlyContinue | Where-Object { $_.StartTime -ge $since.AddSeconds(-2) })
}

function Sample-GpuMem($pids) {
    # \GPU Process Memory(pid_<pid>_luid_<hi>_<lo>_phys_0)\Dedicated Usage and Shared Usage (bytes)
    $out = @()
    try {
        $s = Get-Counter -Counter @('\GPU Process Memory(*)\Dedicated Usage', '\GPU Process Memory(*)\Shared Usage') -ErrorAction Stop
        foreach ($c in $s.CounterSamples) {
            if ($c.InstanceName -match '^pid_(\d+)_luid_(0x[0-9a-f]+_0x[0-9a-f]+)') {
                $procId = [int]$Matches[1]
                $luid = $Matches[2]   # read before the next -match overwrites $Matches
                if ($pids -contains $procId) {
                    $kind = if ($c.Path -match 'dedicated usage$') { 'dedicated' } else { 'shared' }
                    $out += [ordered]@{ pid = $procId; luid = $luid; kind = $kind; bytes = [int64]$c.CookedValue }
                }
            }
        }
    } catch { }
    return $out
}

function Run-Spike([string]$run, [string]$tag, [string]$extra = '', [string]$want = '') {
    if (-not (Test-Path $exe)) { Fail "$exe not built; run -Stage build first" }
    $dir = Join-Path $raw $run
    if (Test-Path $dir) { Remove-Item $dir -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    while (Get-Process rocketstudio-gpu-spike -ErrorAction SilentlyContinue) { Start-Sleep -Seconds 1 }
    $cfg = if ($Config) { $Config | ConvertFrom-Json } else { [pscustomobject]@{} }
    if ($want) { $cfg | Add-Member -NotePropertyName requireVendor -NotePropertyValue $want -Force }
    $env:RS_T4_OUT = $dir; $env:RS_T4_RUN = $run; $env:RS_T4_CONFIG = ($cfg | ConvertTo-Json -Compress)
    $env:RS_T4_BROWSER_EXTRA = $extra
    $t0 = Get-Date
    $p = Start-Process -FilePath $exe -PassThru
    Write-Host "== spike window ($run$tag) started, pid $($p.Id); progress follows =="
    $progress = Join-Path $dir 'progress.log'
    $seen = 0; $samples = @(); $paths = @{}
    while (-not $p.HasExited) {
        Start-Sleep -Seconds 3
        if (Test-Path $progress) {
            $lines = @(Get-Content $progress -Encoding UTF8)
            for ($k = $seen; $k -lt $lines.Count; $k++) { Write-Host $lines[$k] }
            $seen = $lines.Count
        }
        $wv = Webview-Pids $t0
        foreach ($w in $wv) { if ($w.Path) { $paths[$w.Path] = $true } }
        $ms = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
        foreach ($s in (Sample-GpuMem @($wv | ForEach-Object { $_.Id }))) { $s['t_ms'] = $ms; $samples += $s }
        if (((Get-Date) - $t0).TotalMinutes -gt $TimeoutMin) {
            Write-Host "timeout after $TimeoutMin min; stopping the spike window" -ForegroundColor Yellow
            Stop-Process -Id $p.Id -Force; break
        }
    }
    if (Test-Path $progress) { $lines = @(Get-Content $progress -Encoding UTF8); for ($k = $seen; $k -lt $lines.Count; $k++) { Write-Host $lines[$k] } }
    $mem = [ordered]@{ run = $run; webview_paths = @($paths.Keys); samples = $samples }
    [IO.File]::WriteAllText((Join-Path $dir 'gpu_mem.json'), ($mem | ConvertTo-Json -Depth 5), $utf8)
    $fin = Join-Path $dir 'finished.json'
    if (-not (Test-Path $fin)) { Write-Host "spike window ended without finishing (see $progress)" -ForegroundColor Yellow }
    Start-Sleep -Seconds 3
    return @($paths.Keys)
}

function Adapter-Vendor([string]$run) {
    $f = Join-Path $raw "$run\${run}_adapters.json"
    if (-not (Test-Path $f)) { return '' }
    $v = (Get-Content $f -Raw | ConvertFrom-Json).chosen.vendor
    if (-not $v) { return '' }
    return "$v".ToLower()
}

function Webview-Exe {
    $roots = @("${env:ProgramFiles(x86)}\Microsoft\EdgeWebView\Application", "$env:ProgramFiles\Microsoft\EdgeWebView\Application")
    $c = @()
    foreach ($r in $roots) { if (Test-Path $r) { $c += Get-ChildItem $r -Directory | Where-Object { Test-Path (Join-Path $_.FullName 'msedgewebview2.exe') } } }
    $best = $c | Sort-Object { try { [version]$_.Name } catch { [version]'0.0' } } -Descending | Select-Object -First 1
    if ($best) { return (Join-Path $best.FullName 'msedgewebview2.exe') }
    return ''
}

# GPU choice, tried in order until the page reports the wanted vendor (a wrong adapter stops the page
# at once, so a failed attempt costs seconds). On this laptop's first run, Chromium's
# force-high-performance switch gave no WebGPU adapter at all, while force-low-power gave the Intel.
#   pref: temporary Windows per-app GPU preference for msedgewebview2.exe (HKCU, restored afterwards;
#         2 = high performance, 1 = power saving). extra: Chromium switch.
function Stage-Gpu([string]$run) {
    $want = if ($run -eq 'hp') { 'amd' } else { 'intel' }
    $attempts = if ($run -eq 'hp') {
        @(@{ pref = ''; extra = '' },
          @{ pref = 'GpuPreference=2;'; extra = '' },
          @{ pref = 'GpuPreference=2;'; extra = '--use-webgpu-power-preference=force-high-performance' })
    } else {
        @(@{ pref = ''; extra = '--use-webgpu-power-preference=force-low-power' },
          @{ pref = 'GpuPreference=1;'; extra = '' })
    }
    $wv = Webview-Exe
    $key = 'HKCU:\Software\Microsoft\DirectX\UserGpuPreferences'
    $log = @()
    foreach ($a in $attempts) {
        if ($a.pref -and -not $wv) { $log += @{ pref = $a.pref; extra = $a.extra; got = 'skipped: msedgewebview2.exe not found' }; continue }
        $saved = $null; $had = $false
        if ($a.pref) {
            if (-not (Test-Path $key)) { New-Item -Path $key -Force | Out-Null }
            $prop = Get-ItemProperty -Path $key -Name $wv -ErrorAction SilentlyContinue
            if ($prop) { $had = $true; $saved = $prop.$wv }
            Set-ItemProperty -Path $key -Name $wv -Value $a.pref
            Write-Host "temporary Windows GPU preference '$($a.pref)' for $wv"
        }
        try { $null = Run-Spike $run " (GPU choice: pref '$($a.pref)', switch '$($a.extra)')" $a.extra $want }
        finally {
            if ($a.pref) {
                if ($had) { Set-ItemProperty -Path $key -Name $wv -Value $saved } else { Remove-ItemProperty -Path $key -Name $wv -ErrorAction SilentlyContinue }
                Write-Host 'Windows GPU preference restored'
            }
        }
        $got = Adapter-Vendor $run
        Write-Host "adapter vendor for ${run}: '$got' (wanted $want)"
        $log += @{ pref = $a.pref; extra = $a.extra; got = $got }
        if ($got -eq $want) {
            $fin = Join-Path $raw "$run\finished.json"
            [IO.File]::WriteAllText((Join-Path $raw "$run\gpu_select.json"), (@{ wanted = $want; webview = $wv; attempts = $log } | ConvertTo-Json -Depth 4), $utf8)
            if (-not (Test-Path $fin)) { Fail "run $run on $want did not finish (see raw\$run\progress.log)" }
            return
        }
    }
    New-Item -ItemType Directory -Force -Path (Join-Path $raw $run) | Out-Null
    [IO.File]::WriteAllText((Join-Path $raw "$run\gpu_select.json"), (@{ wanted = $want; webview = $wv; attempts = $log } | ConvertTo-Json -Depth 4), $utf8)
    Fail "no attempt gave a $want WebGPU adapter for run $run (raw\$run\gpu_select.json)"
}

Push-Location $repo
try {
    if (-not (Test-Path $py)) { Fail "$py not found (engine venv)" }
    switch ($Stage) {
        'info' { Stage-Info }
        'build' { Stage-Build }
        'gpu' { Stage-Gpu $Run }
        'cpu' { Run-Logged 'cpu_ref' $py @('-I', 'tools\run_T4.py', 'cpuref') }
        'pack' { Run-Logged 'pack' $py @('-I', 'tools\run_T4.py', 'pack') }
        'push' {
            git add results/T4
            if (Test-Path (Join-Path $crate 'Cargo.lock')) { git add app/gpu-spike/Cargo.lock }
            git commit -m "T4: laptop results"
            git pull --rebase origin $branch
            git push origin HEAD
            if ($LASTEXITCODE -ne 0) { Fail 'git push failed' }
        }
        'all' {
            # Every step runs even if an earlier one failed, so whatever was measured gets pushed.
            $sw = [Diagnostics.Stopwatch]::StartNew()
            $failed = @()
            $steps = [ordered]@{ info = { Stage-Info }; build = { Stage-Build }; gpu_hp = { Stage-Gpu 'hp' }; gpu_lp = { Stage-Gpu 'lp' }
                                 cpu = { Run-Logged 'cpu_ref' $py @('-I', 'tools\run_T4.py', 'cpuref') }
                                 pack = { Run-Logged 'pack' $py @('-I', 'tools\run_T4.py', 'pack') } }
            foreach ($name in $steps.Keys) {
                if ($name -like 'gpu_*' -and $failed -contains 'build') { $failed += $name; continue }
                try { & $steps[$name] } catch { Write-Host "$_" -ForegroundColor Red; $failed += $name }
            }
            [IO.File]::WriteAllText((Join-Path $logDir 'all.json'), (@{ failed = $failed; minutes = $sw.Elapsed.TotalMinutes; date = (Get-Date -Format s) } | ConvertTo-Json), $utf8)
            git add results/T4
            if (Test-Path (Join-Path $crate 'Cargo.lock')) { git add app/gpu-spike/Cargo.lock }
            git commit -m "T4: laptop results"
            git pull --rebase origin $branch
            git push origin HEAD
            if ($LASTEXITCODE -ne 0) { Fail 'git push failed' }
            Write-Host ("all stages took {0:N1} min" -f $sw.Elapsed.TotalMinutes)
            if ($failed) { Fail ("steps failed: " + ($failed -join ', ') + " (results so far were pushed)") }
        }
    }
    Write-Host "run_T4 ${Stage}: done" -ForegroundColor Green
} catch {
    Write-Host "$_" -ForegroundColor Red
    exit 1
} finally {
    Pop-Location
}
exit 0
