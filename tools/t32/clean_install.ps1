# clean_install.ps1 - version 1.0 on a computer that never had the app (verify_T32 I1): installed without a question into the folder that the installer itself chooses, started, the ten example
# projects solved in the installed app and compared with their stored results, started again, removed, and looked for what is left. On GitHub's Windows machines (tools\ci\win_check.py clean32),
# or in a new Windows account of your own: it stops when the app or its data are already there.
# What the user made stays when the app is removed; that is what an update relies on. The folder of the program and the folder of the user's settings and runs are one and the same on Windows, whose names know no
# capitals: whatever lies there afterwards counts as left behind, but for the two files the app writes for the user ($own). The record names them (kept_files).
# Usage: powershell -ExecutionPolicy Bypass -File tools\t32\clean_install.ps1 [-Setup <installer>] [-Out <json>] [-Port 9336]
# Then:  python tools\run_T32.py clean <json>
param([string]$Setup = '', [string]$Out = '', [int]$Port = 9336)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if (-not $Out) { $Out = Join-Path $repo 'results\T32\logs\clean.json' }
New-Item -ItemType Directory -Force -Path (Split-Path $Out) | Out-Null
if (-not $Setup) { $Setup = (Get-ChildItem (Join-Path $repo 'build\T2\installer') -Filter '*-setup.exe' | Select-Object -First 1).FullName }
$name = (Get-Content (Join-Path $repo 'shared\constants.json') -Raw | ConvertFrom-Json).APP_NAME
$want = (Get-Content (Join-Path $repo 'shared\constants.json') -Raw | ConvertFrom-Json).APP_VERSION
$key = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$name"
$data = @((Join-Path $env:LOCALAPPDATA 'dev.rocketstudio.desktop'), (Join-Path $env:LOCALAPPDATA 'rocketstudio'))
$own = @('runs.sqlite', 'ui_prefs.json')
$script:log = @()
function Say([string]$m) { $m = Plain $m; Write-Host $m; $script:log += $m }
function Plain([string]$s) { $s.Replace($env:LOCALAPPDATA, '%LOCALAPPDATA%').Replace($env:USERPROFILE, '%USERPROFILE%').Replace($name, '<APP_NAME>') }
function Now-Ms { [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() }
function App-Processes([string]$folder) {
    @(Get-CimInstance Win32_Process | Where-Object { ($_.ExecutablePath -and $_.ExecutablePath.StartsWith($folder, [StringComparison]::OrdinalIgnoreCase)) -or ("$($_.CommandLine)" -match 'dev\.rocketstudio\.desktop') })
}
function Node-Path {
    $c = @('D:\flex\tools\node22\node.exe', (Get-Command node.exe -ErrorAction SilentlyContinue).Source) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
    if (-not $c) { throw 'node.exe not found' }
    return $c
}
if ((Test-Path $key) -or @($data | Where-Object { Test-Path $_ })) { throw 'the app or its data are on this computer already: this check needs one that never had it (a new Windows account)' }
$s = [ordered]@{ installed_silently = $false; started = $false; version_shown = $false; tour_offered = $false; removed = $false; shell_visible_s = $null; shell_visible_again_s = $null; examples = @(); processes_left = $null; files_left = $null }
$node = Node-Path
$raw = Join-Path (Split-Path $Out) 'clean'
New-Item -ItemType Directory -Force -Path $raw | Out-Null

# 1. install: no window, no question
$w = [Diagnostics.Stopwatch]::StartNew(); $windows = 0
$p = Start-Process -FilePath $Setup -ArgumentList '/S' -PassThru
$null = $p.Handle
while (-not $p.WaitForExit(250)) { $p.Refresh(); if ($p.MainWindowHandle -ne 0) { $windows++ }; if ($w.Elapsed.TotalMinutes -gt 10) { $p.Kill(); throw 'the installer did not end in 10 minutes' } }
$s.install_seconds = [math]::Round($w.Elapsed.TotalSeconds, 1)
if (-not (Test-Path $key)) { throw "the installer left no entry in Windows' list of apps (exit $($p.ExitCode))" }
$entry = Get-ItemProperty $key
$dest = "$($entry.InstallLocation)".Trim('"')
$exe = Get-ChildItem $dest -Filter '*.exe' | Where-Object { $_.Name -notmatch 'uninstall' } | Select-Object -First 1 -ExpandProperty FullName
$s.installed_silently = ($p.ExitCode -eq 0) -and ($windows -eq 0) -and [bool]$exe
$s.version_in_windows = "$($entry.DisplayVersion)"
Say "installed into $dest in $($s.install_seconds) s, exit $($p.ExitCode), windows shown $windows, version in Windows' list $($entry.DisplayVersion)"

function Start-And-Check([string]$mode, [int]$minutes) {
    $file = Join-Path $raw "$mode.json"
    $env:ROCKETSTUDIO_EXTRA_BROWSER_ARGS = "--remote-debugging-port=$Port"
    $t0 = Now-Ms
    $app = Start-Process -FilePath $exe -PassThru
    Remove-Item Env:ROCKETSTUDIO_EXTRA_BROWSER_ARGS
    $null = $app.Handle
    $c = Start-Process $node -PassThru -NoNewWindow -RedirectStandardOutput (Join-Path $raw "$mode.log") -ArgumentList @("`"$(Join-Path $PSScriptRoot 'clean_check.cjs')`"", '--cdp', "$Port", '--mode', $mode, '--t0', "$t0",
        '--goldens', "`"$(Join-Path $repo 'examples\goldens')`"", '--install', "`"$dest`"", '--out', "`"$file`"")
    $null = $c.Handle
    if (-not $c.WaitForExit($minutes * 60000)) { $c.Kill(); Say "${mode}: stopped after $minutes minutes" }
    Get-Content (Join-Path $raw "$mode.log") -ErrorAction SilentlyContinue | ForEach-Object { Say "  $_" }
    # closed as a user closes it: with the cross of its window
    $app.Refresh(); $asked = $app.CloseMainWindow(); $gone = $app.WaitForExit(20000)
    Say "${mode}: window asked to close: $asked, ended by itself: $gone"
    if (-not $gone) { $app.Kill() }
    for ($k = 0; $k -lt 20 -and (App-Processes $dest).Count; $k++) { Start-Sleep -Milliseconds 500 }
    $r = if (Test-Path $file) { Get-Content $file -Raw | ConvertFrom-Json } else { $null }
    return [pscustomobject]@{ record = $r; closed = $gone; left = (App-Processes $dest).Count }
}

# 2. the first start, and the ten examples
$a = Start-And-Check 'first' 25
if ($a.record) {
    $s.shell_visible_s = $a.record.shell_visible_s
    $s.started = [bool]$a.record.runs_from_the_install_folder -and "$($a.record.engines.thermo)" -eq 'ready' -and "$($a.record.engines.flight)" -eq 'ready'
    $s.version_shown = "$($a.record.version)" -eq "v$want"
    $s.tour_offered = $a.record.tour_offered -eq $true
    $s.examples = @($a.record.examples)
    $s.errors = @($a.record.errors | ForEach-Object { Plain $_ })
}
$s.closed_by_its_window = $a.closed
$s.processes_after_closing = $a.left

# 3. the second start
$b = Start-And-Check 'again' 5
if ($b.record) { $s.shell_visible_again_s = $b.record.shell_visible_s }

# 4. removed: the uninstaller works on from a copy of itself, so its end is seen by what it takes away
$u = "$($entry.UninstallString)".Trim('"')
$shortcuts = { @(Get-ChildItem (Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu'), ([Environment]::GetFolderPath('Desktop')) -Recurse -Filter '*.lnk' -ErrorAction SilentlyContinue | Where-Object { $_.BaseName -eq $name } | ForEach-Object { $_.FullName }) }
$s.shortcuts_before = @(& $shortcuts).Count
Start-Process -FilePath $u -ArgumentList '/S' -Wait
for ($k = 0; $k -lt 120 -and ((Test-Path $key) -or (Test-Path $dest)); $k++) { Start-Sleep -Milliseconds 500 }
$left = @(); $mine = @($own | ForEach-Object { Join-Path $dest $_ }); $stay = @()
if (Test-Path $dest) {
    $there = @(Get-ChildItem $dest -Recurse -File -Force -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName })
    $stay = @($there | Where-Object { $mine -contains $_ }); $left += @($there | Where-Object { $mine -notcontains $_ })
    if (-not $there) { $left += $dest }
}
$left += @(& $shortcuts)
if (Test-Path $key) { $left += "Windows' list of apps" }
$s.removed = -not (Test-Path $key) -and -not (Test-Path $exe)
$s.files_left = @($left | Select-Object -First 40 | ForEach-Object { Plain $_ })
$s.processes_left = (App-Processes $dest).Count
$s.kept_files = @($stay | ForEach-Object { Plain $_ })
$s.kept = @($data | Where-Object { Test-Path $_ } | ForEach-Object { Plain $_ })
Say "removed: $($s.removed); left $($left.Count) files and $($s.processes_left) processes; kept for the user: $(($s.kept + $s.kept_files) -join ', ')"
$os = Get-CimInstance Win32_OperatingSystem
$doc = [ordered]@{ date = (Get-Date -Format s); windows = "$($os.Caption) $($os.Version)"; installer = (Plain (Split-Path -Leaf $Setup)); installer_sha256 = (Get-FileHash $Setup -Algorithm SHA256).Hash.ToLower(); steps = $s; log = $script:log }
[IO.File]::WriteAllText($Out, ($doc | ConvertTo-Json -Depth 8), (New-Object System.Text.UTF8Encoding($false)))
$equal = @($s.examples | Where-Object { $_.equal_to_golden }).Count
if ($s.installed_silently -and $s.started -and $s.version_shown -and $s.tour_offered -and $s.removed -and $equal -eq 10 -and $left.Count -eq 0 -and $s.processes_left -eq 0) { Write-Host 'clean_install: PASS'; exit 0 }
Write-Host "clean_install: FAIL ($equal of 10 examples equal)"
exit 1
