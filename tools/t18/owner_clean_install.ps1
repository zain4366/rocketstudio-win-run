# owner_clean_install.ps1 - the owner's clean-account install and keyboard-only walkthrough (verify_T18 C1, I3, W1). Run it signed in
# to a NEW local Windows user account that has never run the app (see results\T18\summary.md). Not elevated is fine; Wi-Fi on.
#
# It installs the installer that tools\run_T18.ps1 built (its SHA-256 recorded in results\T18\installer.json) into a fresh folder of
# this account, measures the first launch (each engine ready, verify_T18 I3: <= 8 s), starts the app with no development folder in its
# environment and checks over CDP that it runs its frozen engine service and bundled UI from the install folder, that every example
# solves and equals its golden, and that a PDF exports; then it starts the app as shipped, with the walkthrough recorder on, for you to
# do the keyboard-only walkthrough (open an example -> solve motor -> design -> flight -> PDF). Your files go to
# results\T18\owner (or, if this account cannot write there, C:\Users\Public\rocketstudio_T18_owner; tools\run_T18.ps1 -Stage verify
# copies them in from your own account).
# Usage:  powershell -ExecutionPolicy Bypass -File D:\rocket\rocketstudio\tools\t18\owner_clean_install.ps1
param([string]$Repo = '', [int]$Port = 9334, [string]$Python = 'D:\rocket\venv\Scripts\python.exe')
$ErrorActionPreference = 'Stop'
if (-not $Repo) { $Repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot) }
$utf8 = New-Object System.Text.UTF8Encoding($false)
function Say([string]$m, [string]$c = 'Cyan') { Write-Host $m -ForegroundColor $c }
function Fail([string]$m) { Write-Host "owner_clean_install: STOPPED - $m" -ForegroundColor Red; exit 1 }

# where the owner's files go
$out = Join-Path $Repo 'results\T18\owner'
try { New-Item -ItemType Directory -Force -Path $out | Out-Null; [IO.File]::WriteAllText((Join-Path $out '.write_test'), 'x'); Remove-Item (Join-Path $out '.write_test') }
catch { $out = 'C:\Users\Public\rocketstudio_T18_owner'; New-Item -ItemType Directory -Force -Path $out | Out-Null; Say "this account cannot write to the repository: the files go to $out" 'Yellow' }
$raw = Join-Path $out 'raw'
if (Test-Path $raw) { Remove-Item $raw -Recurse -Force }
New-Item -ItemType Directory -Force -Path $raw | Out-Null

# the installer run_T18 built
$instJ = Join-Path $Repo 'results\T18\installer.json'
if (-not (Test-Path $instJ)) { Fail "no ${instJ}: run tools\run_T18.ps1 -Stage all from your own account first" }
$inst = Get-Content $instJ -Raw | ConvertFrom-Json
# installer.json writes the product name as <APP_NAME> (verify_T0 C4): the name comes from shared\constants.json
$appName = (Get-Content (Join-Path $Repo 'shared\constants.json') -Raw | ConvertFrom-Json).APP_NAME
$setup = Join-Path $Repo ($inst.installer.Replace('<APP_NAME>', $appName).Replace('/', '\'))
if (-not (Test-Path $setup)) { Fail "the installer $setup is not readable from this account" }
$sha = (Get-FileHash $setup -Algorithm SHA256).Hash.ToLower()
if ($sha -ne $inst.sha256) { Fail "the installer on disk ($sha) is not the one run_T18 built ($($inst.sha256))" }

# a clean account: the app has never run here
$shellData = Join-Path $env:LOCALAPPDATA 'dev.rocketstudio.desktop'
$userData = Join-Path $env:LOCALAPPDATA 'rocketstudio'
$absentBefore = -not (Test-Path $shellData) -and -not (Test-Path $userData)
if (-not $absentBefore) { Say "NOTE: this account has app data already ($shellData or $userData): it is not a clean account; the record says so" 'Yellow' }
$dest = Join-Path $env:LOCALAPPDATA 'Programs\rocketstudio-T18-clean'
$fresh = -not (Test-Path $dest)
if (-not $fresh) { Say "NOTE: $dest exists from an earlier try; it is removed first and the record says the folder was not fresh" 'Yellow'; $u = Join-Path $dest 'uninstall.exe'; if (Test-Path $u) { Start-Process $u -ArgumentList '/S' -Wait }; Remove-Item $dest -Recurse -Force -ErrorAction SilentlyContinue }

# the environment the app runs with: no development folder on PATH, no Python or app overrides
$devRx = '(?i)rocket|venv|python|\\flex\\|node'
$env:PATH = (($env:PATH -split ';') | Where-Object { $_ -and $_ -notmatch $devRx }) -join ';'
foreach ($v in @('PYTHONPATH', 'PYTHONHOME', 'ROCKETSTUDIO_UI_DIR', 'ROCKETSTUDIO_DATA', 'ROCKETSTUDIO_LICENSES_DIR', 'ROCKETSTUDIO_USER_DATA', 'ROCKET_PYTHON', 'MPLCONFIGDIR')) { Remove-Item "Env:$v" -ErrorAction SilentlyContinue }
$devLeft = @(($env:PATH -split ';') | Where-Object { $_ -match $devRx })

Say "installing $setup into $dest (the post-install warm-up runs now)"
$t = [Diagnostics.Stopwatch]::StartNew()
$p = Start-Process -FilePath $setup -ArgumentList @('/S', "/D=$dest") -Wait -PassThru
if ($p.ExitCode -ne 0) { Fail "the installer exited with $($p.ExitCode)" }
$installS = $t.Elapsed.TotalSeconds
$exe = Get-ChildItem $dest -Filter '*.exe' | Where-Object { $_.Name -notmatch 'uninstall' } | Select-Object -First 1 -ExpandProperty FullName
if (-not $exe) { Fail "no app in $dest after the install" }
Copy-Item (Join-Path $shellData 'logs\warmup.json') (Join-Path $raw 'warmup.json') -ErrorAction SilentlyContinue

# 1. first launch after the install (T2's self-test launch: each engine's ready time)
Say 'first launch after the install (about 20 s; do not touch the window)'
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Repo 'tools\packaging\launch_T2.ps1') -Exe $exe -Out (Join-Path $raw 'launch.json') -AppLogDir (Join-Path $shellData 'logs') -Run 1 -FirstAfterInstall
$L = Get-Content (Join-Path $raw 'launch.json') -Raw | ConvertFrom-Json
$rep = Get-Content (Join-Path $raw $L.report_file) -Raw | ConvertFrom-Json
$ready = [ordered]@{}
foreach ($n in @('thermo', 'flight')) { $e = $rep.engines.$n; $ready[$n] = if ($e.ready_ms) { [math]::Round(($e.ready_ms - $L.launch_epoch_ms) / 1000.0, 3) } else { $null } }
Say ("engines ready after the first launch: thermo {0} s, flight {1} s (verify_T18 I3: <= 8 s)" -f $ready.thermo, $ready.flight)

# 2. the installed app over CDP: frozen engine service and bundled UI, every example = its golden, a PDF
$node = @('D:\flex\tools\node22\node.exe') + @((Get-Command node.exe -ErrorAction SilentlyContinue).Source) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
$pwc = @($env:PLAYWRIGHT_CORE, 'D:\flex\node_modules\playwright-core', 'D:\flex\tools\node22\node_modules\playwright-core') | Where-Object { $_ -and (Test-Path (Join-Path $_ 'package.json')) } | Select-Object -First 1
if (-not $node -or -not $pwc) { Fail 'node or playwright-core not found under D:\flex (the check drives the app over CDP)' }
$env:PLAYWRIGHT_CORE = $pwc
$env:ROCKETSTUDIO_EXTRA_BROWSER_ARGS = "--remote-debugging-port=$Port"
$app = Start-Process -FilePath $exe -PassThru
Remove-Item Env:ROCKETSTUDIO_EXTRA_BROWSER_ARGS
Say 'checking the examples in the installed app (a few minutes; do not touch the window)'
& $node (Join-Path $Repo 'tools\t18\clean_check.cjs') --cdp "$Port" --out (Join-Path $raw 'clean_check.json') --goldens (Join-Path $Repo 'examples\goldens') --install $dest
Get-Process -Name ([IO.Path]::GetFileNameWithoutExtension($exe)) -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 3
$cc = Get-Content (Join-Path $raw 'clean_check.json') -Raw | ConvertFrom-Json

# 3. the keyboard-only walkthrough, in the app as shipped, with the recorder on
$walkRaw = Join-Path $raw 'walkthrough_raw.json'
$env:ROCKETSTUDIO_WALKTHROUGH = $walkRaw
Say ''
Say 'NOW THE KEYBOARD-ONLY WALKTHROUGH. The script puts the mouse pointer on the taskbar; do not touch the mouse or the touchpad' 'Green'
Say '  until the walkthrough ends (a pointer resting over the window gets pointer events whenever the page under it changes).' 'Green'
Say '  1. On Home, press Tab until the card "KNSB motor with dual deployment" is focused, then Enter.' 'Green'
Say '  2. On Solid Motor, press Ctrl+Enter (Solve) and wait for the results.' 'Green'
Say '  3. Press Ctrl+K, type Rocket Designer, press Enter.' 'Green'
Say '  4. Press Ctrl+K, type Go to Flight, press Enter, then Ctrl+Enter (Run flight); wait for the apogee.' 'Green'
Say '  5. Press Ctrl+K, type Reports, press Enter, then Ctrl+Enter (Export PDF).' 'Green'
Say 'The banner at the bottom counts the steps. When it says 5 of 5, close the app with Alt+F4.' 'Green'
# the cursor goes where no window of the app will be (the taskbar), before the app opens (park_cursor.ps1, verify_T18 W1)
$park = Join-Path $PSScriptRoot 'park_cursor.ps1'
$cursor = @()
try { $cursor += (& powershell -NoProfile -ExecutionPolicy Bypass -File $park | Select-Object -Last 1 | ConvertFrom-Json) } catch { Say "cursor not parked: $_" 'Yellow' }
$app = Start-Process -FilePath $exe -PassThru
Remove-Item Env:ROCKETSTUDIO_WALKTHROUGH
# once the window is up: if it covers the cursor after all (a taskbar that hides itself), move the cursor off it
for ($i = 0; $i -lt 60 -and $app.MainWindowHandle -eq 0 -and -not $app.HasExited; $i++) { Start-Sleep -Milliseconds 500; $app.Refresh() }
try { $cursor += (& powershell -NoProfile -ExecutionPolicy Bypass -File $park -ProcessName $app.ProcessName -OnlyIfInside | Select-Object -Last 1 | ConvertFrom-Json) } catch { Say "cursor check failed: $_" 'Yellow' }
if ($cursor.Count -and -not $cursor[-1].parked) { Say "NOTE: the pointer is over the app window ($($cursor[-1].reason)); move it to the taskbar now and leave it there." 'Yellow' }
$app.WaitForExit()
Start-Sleep -Seconds 2
if (-not (Test-Path $walkRaw)) { Fail 'the app wrote no walkthrough record (was it closed before the first step?)' }
$w = Get-Content $walkRaw -Raw | ConvertFrom-Json
$pdfName = $null; $pdfSha = $null
if ($w.pdf_path -and (Test-Path $w.pdf_path)) {
    $pdfName = 'keyboard_walkthrough.pdf'
    Copy-Item $w.pdf_path (Join-Path $out $pdfName) -Force
    $pdfSha = (Get-FileHash (Join-Path $out $pdfName) -Algorithm SHA256).Hash.ToLower()
}

# the code this was done on (verify_T18 ties the owner's files to it)
$hash = $null
try { $hash = (& $Python (Join-Path $Repo 'tools\run_T18.py') code-hash | Select-Object -Last 1).Trim() } catch { Say "code hash not computed here ($_): run_T18 -Stage verify records it" 'Yellow' }

$who = [Convert]::ToBase64String([Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes("$env:COMPUTERNAME\$env:USERNAME"))).Substring(0, 12)
$clean = [ordered]@{ source = 'owner'; date = (Get-Date -Format s); account = $who; code_hash = $hash
    installer = $inst.installer; installer_sha256 = $sha; install_dir = $dest; fresh_folder = $fresh; install_seconds = [math]::Round($installS, 1)
    app_data_absent_before = $absentBefore; dev_paths_in_env = $devLeft; warmup = $(if (Test-Path (Join-Path $raw 'warmup.json')) { Get-Content (Join-Path $raw 'warmup.json') -Raw | ConvertFrom-Json } else { $null })
    engines_ready_s = $ready; sidecar_frozen = $cc.sidecar_frozen; ui_bundled = $cc.ui_bundled; sidecar_executable = $cc.sidecar_executable; ui_dir = $cc.ui_dir
    examples = $cc.examples; pdf_sha256 = $cc.pdf_sha256; bundled_motors = $cc.bundled_motors; errors = $cc.errors }
[IO.File]::WriteAllText((Join-Path $out 'clean_install.json'), ($clean | ConvertTo-Json -Depth 8), $utf8)
$walk = [ordered]@{ source = 'owner'; date = (Get-Date -Format s); account = $who; code_hash = $hash; pointer_events = $w.pointer_events; key_events = $w.key_events
    steps_done = @($w.steps_done); pointer_detail = $w.pointer_detail; events = $w.events; pdf = $pdfName; pdf_sha256 = $pdfSha; cursor = @($cursor) }
[IO.File]::WriteAllText((Join-Path $out 'keyboard_walkthrough.json'), ($walk | ConvertTo-Json -Depth 8), $utf8)
Say ''
Say ("walkthrough: {0} pointer events, steps {1}; examples equal to their goldens: {2} of 5; PDF {3}" -f $w.pointer_events, (@($w.steps_done) -join ' -> '),
    @($cc.examples.PSObject.Properties | Where-Object { $_.Value.equal_golden }).Count, $(if ($cc.pdf_sha256) { 'yes' } else { 'NO' })) 'Cyan'
Say "Written: $out\clean_install.json, keyboard_walkthrough.json$(if ($pdfName) { ", $pdfName" })" 'Cyan'
Say 'Done. Sign back in to your own account and run, from D:\rocket\rocketstudio:  tools\run_T18.ps1 -Stage verify   then   tools\run_T18.ps1 -Stage push' 'Green'
exit 0
