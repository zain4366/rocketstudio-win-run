# run_T2.ps1 - T2 packaging spike: build venv, sidecar, shell, installer, measurements (one stage per call).
# Usage (repo root):  powershell -ExecutionPolicy Bypass -File tools\run_T2.ps1 -Stage <name>
#
# Stages, in order:
#   venv       create D:\rocket\venv-t2 (same Python as D:\rocket\venv) with engine\requirements.txt,
#              the temporary RocketPy pin and PyInstaller (tools\packaging\requirements-t2.txt)
#   sidecar    list the engines' imports, freeze the onedir sidecar with PyInstaller, run the frozen
#              exe's --selfcheck from another folder, collect licence files, measure the folder
#              (several minutes)
#   tauri      compile the shell (tauri build --no-bundle)                    (first time: minutes)
#   installer  build the NSIS installer, install it silently to D:\rocket\install\T2, measure
#   measure    5 self-test launches of the installed app (run with Wi-Fi OFF: this is the offline run)
#   offline    ELEVATED PowerShell, Wi-Fi ON: tools\offline_check.ps1 with the T2 tour
#   report     results\T2\metrics.json + summary.md tables (engine venv Python)
#   push       commit results\T2 (+ Cargo.lock) and push the branch, so the cloud session can read them
# Logs: results\T2\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('venv', 'sidecar', 'tauri', 'installer', 'measure', 'offline', 'report', 'push')]
    [string]$Stage,
    [string]$Venv = 'D:\rocket\venv',
    [string]$VenvT2 = 'D:\rocket\venv-t2',
    [string]$InstallDir = 'D:\rocket\install\T2',
    [int]$Launches = 5,
    [string]$TauriCli = ''
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$logDir = Join-Path $repo 'results\T2\logs'
$build = Join-Path $repo 'build\T2'
New-Item -ItemType Directory -Force -Path $logDir, $build | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
# Note: Windows PowerShell 5.1 strips double quotes inside arguments to native programs,
# so inline Python below uses single-quoted strings only.
$py = Join-Path $Venv 'Scripts\python.exe'
$pyT2 = Join-Path $VenvT2 'Scripts\python.exe'
$sidecarDir = Join-Path $build 'sidecar\rocketstudio-sidecar'
$sidecarExe = Join-Path $sidecarDir 'rocketstudio-sidecar.exe'
$tauriDir = Join-Path $repo 'app\src-tauri'
$utf8 = New-Object System.Text.UTF8Encoding($false)

function Fail([string]$msg) { Write-Host "run_T2 ${Stage}: FAIL - $msg" -ForegroundColor Red; exit 1 }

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
    $cfg = Join-Path $Venv 'pyvenv.cfg'
    if (-not (Test-Path $cfg)) { Fail "$cfg not found; run tools\setup_env.ps1 first" }
    $baseHome = (Get-Content $cfg | Where-Object { $_ -match '^\s*home\s*=' } | Select-Object -First 1) -replace '^\s*home\s*=\s*', ''
    $exe = Join-Path $baseHome.Trim() 'python.exe'
    if (-not (Test-Path $exe)) { Fail "base Python $exe from $cfg not found" }
    return $exe
}

function App-Constants { Get-Content (Join-Path $repo 'shared\constants.json') -Raw | ConvertFrom-Json }
function Tauri-Conf { Get-Content (Join-Path $tauriDir 'tauri.conf.json') -Raw | ConvertFrom-Json }

function Find-Tauri {
    # tauri-cli 2.x from the FoilStudio toolchain (KICKOFF: D:\flex); -TauriCli or $env:TAURI_CLI override.
    $cands = @()
    if ($TauriCli) { $cands += $TauriCli }
    if ($env:TAURI_CLI) { $cands += $env:TAURI_CLI }
    $onPath = Get-Command cargo-tauri.exe -ErrorAction SilentlyContinue
    if ($onPath) { $cands += $onPath.Source }
    $cands += @("$env:USERPROFILE\.cargo\bin\cargo-tauri.exe", 'D:\flex\node_modules\.bin\tauri.cmd',
                'D:\flex\app\node_modules\.bin\tauri.cmd', 'D:\flex\tools\cargo\bin\cargo-tauri.exe')
    foreach ($c in $cands) { if ($c -and (Test-Path $c)) { return $c } }
    $found = Get-ChildItem 'D:\flex' -Recurse -Depth 5 -Include 'cargo-tauri.exe', 'tauri.cmd' -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($found) { return $found.FullName }
    Fail 'tauri CLI 2.x not found; pass -TauriCli <path to cargo-tauri.exe or tauri.cmd> (or install it: cargo install tauri-cli --version ^2)'
}

function Tauri-Args([string[]]$extra) {
    # Product name (installer and exe name) from shared/constants.json, never a literal (verify_T0 C4)
    $nameJson = Join-Path $build 'tauri.name.json'
    $c = App-Constants
    [IO.File]::WriteAllText($nameJson, (@{ productName = $c.APP_NAME } | ConvertTo-Json), $utf8)
    # T32a (docs/signing.md): with a certificate named in the environment Tauri signs the program, the engine, the installer and the
    # uninstaller through tools\packaging\sign.py; without one this says "not signed" and the build goes on
    $signJson = Join-Path $build 'tauri.sign.json'
    Run-Logged 'sign_plan' $py @((Join-Path $repo 'tools\packaging\sign.py'), 'plan', $signJson)
    return @($extra + @('--config', $nameJson, '--config', $signJson))
}

function Installed-Exe {
    if (-not (Test-Path $InstallDir)) { return $null }
    $exe = Get-ChildItem $InstallDir -Filter '*.exe' -File | Where-Object { $_.Name -notmatch '^uninstall' } | Select-Object -First 1
    if ($exe) { return $exe.FullName } else { return $null }
}

function Default-Routes { @(Get-NetRoute -DestinationPrefix '0.0.0.0/0', '::/0' -PolicyStore ActiveStore -ErrorAction SilentlyContinue | Where-Object { (Get-NetIPInterface -InterfaceIndex $_.ifIndex -AddressFamily $_.AddressFamily -ErrorAction SilentlyContinue).ConnectionState -eq 'Connected' }).Count }

Push-Location $repo
try {
    switch ($Stage) {
        'venv' {
            $base = Base-Python
            if (-not (Test-Path $pyT2)) {
                Write-Host "Creating $VenvT2 from $base"
                & $base -m venv $VenvT2
                if ($LASTEXITCODE -ne 0) { Fail 'python -m venv failed' }
            }
            # --prefer-binary, not --only-binary: some RocketPy dependencies may be pure-Python sdists.
            Run-Logged 'venv_t2_install' $pyT2 @('-m', 'pip', 'install', '--disable-pip-version-check', '--require-virtualenv',
                '--prefer-binary', '-r', 'engine\requirements.txt', '-r', 'tools\packaging\requirements-t2.txt')
            Run-Logged 'venv_t2_versions_rocketpy' $pyT2 @('-m', 'pip', 'index', 'versions', 'rocketpy')
            Run-Logged 'venv_t2_versions_pyinstaller' $pyT2 @('-m', 'pip', 'index', 'versions', 'pyinstaller')
            & $pyT2 -m pip freeze --all | Set-Content -Path (Join-Path $logDir 'pip_freeze_t2.txt') -Encoding UTF8
            Run-Logged 'venv_t2_import' $pyT2 @('-c', "import cea, numpy, scipy, netCDF4, matplotlib, rocketpy, PyInstaller; print('cea', cea.__version__, 'numpy', numpy.__version__, 'scipy', scipy.__version__, 'netCDF4', netCDF4.__version__, 'matplotlib', matplotlib.__version__, 'rocketpy', getattr(rocketpy, '__version__', '?'), 'pyinstaller', PyInstaller.__version__)")
        }
        'sidecar' {
            if (-not (Test-Path $pyT2)) { Fail "$pyT2 not found; run -Stage venv first" }
            $probe = Join-Path $build 'probe_modules.json'
            Run-Logged 'probe' $pyT2 @('-u', 'tools\packaging\probe_imports.py', $probe)
            $env:RS_PROBE_JSON = $probe
            Run-Logged 'pyinstaller' $pyT2 @('-m', 'PyInstaller', '--noconfirm', '--clean', '--log-level', 'WARN',
                '--distpath', (Join-Path $build 'sidecar'), '--workpath', (Join-Path $build 'pyi-work'),
                'app\sidecar\rocketstudio-sidecar.spec')
            if (-not (Test-Path $sidecarExe)) { Fail "$sidecarExe was not produced" }
            # Frozen self-check from an unrelated folder (proves no dependence on the working directory)
            $scLogs = Join-Path $build 'selfcheck_logs'
            New-Item -ItemType Directory -Force -Path $scLogs | Out-Null
            $env:ROCKETSTUDIO_LOG_DIR = $scLogs
            Push-Location $env:TEMP
            try {
                $sw = [Diagnostics.Stopwatch]::StartNew()
                Run-Logged 'selfcheck_frozen' $sidecarExe @('--selfcheck', (Join-Path $logDir 'selfcheck_frozen.json'))
                Write-Host ("frozen self-check took {0:N1} s" -f $sw.Elapsed.TotalSeconds)
            } finally { Pop-Location; Remove-Item Env:ROCKETSTUDIO_LOG_DIR }
            Copy-Item (Join-Path $scLogs '*.log') $logDir -Force -ErrorAction SilentlyContinue
            Run-Logged 'licences' $pyT2 @('tools\packaging\collect_licences.py', $probe, (Join-Path $build 'licenses'), (Join-Path $logDir 'licences.json'))
            # T18 (HLP-04): the licences of the Rust crates linked into the shell (cargo metadata of the shell, normal dependencies only)
            $cargo = (Get-Command cargo -ErrorAction SilentlyContinue | Select-Object -First 1).Source
            if (-not $cargo) { Fail 'cargo not found (the Rust toolchain that builds the shell; About lists its crates)' }
            $meta = (& $cargo metadata --format-version 1 --filter-platform x86_64-pc-windows-msvc --locked --offline --manifest-path (Join-Path $tauriDir 'Cargo.toml') | Out-String)
            if ($LASTEXITCODE -ne 0 -or -not $meta.Trim()) { Fail "cargo metadata failed (exit $LASTEXITCODE)" }
            [IO.File]::WriteAllText((Join-Path $build 'cargo_metadata.json'), $meta, (New-Object System.Text.UTF8Encoding($false)))
            Run-Logged 'crate_licences' $pyT2 @('tools\packaging\collect_crate_licences.py', (Join-Path $build 'cargo_metadata.json'), (Join-Path $build 'licenses'), (Join-Path $logDir 'crates.json'))
            Run-Logged 'sizes_sidecar' $pyT2 @('tools\run_T2.py', 'sizes', $sidecarDir, (Join-Path $logDir 'sizes_sidecar.json'), '--base', '_internal')
        }
        'tauri' {
            if (-not (Test-Path $sidecarExe)) { Fail "sidecar not built ($sidecarExe); run -Stage sidecar first" }
            $tauri = Find-Tauri
            Write-Host "tauri CLI: $tauri"
            Push-Location $tauriDir
            try { Run-Logged 'tauri_build' $tauri (Tauri-Args @('build', '--no-bundle')) } finally { Pop-Location }
        }
        'installer' {
            if (-not (Test-Path $sidecarExe)) { Fail "sidecar not built ($sidecarExe); run -Stage sidecar first" }
            $tauri = Find-Tauri
            Push-Location $tauriDir
            try { Run-Logged 'tauri_bundle' $tauri (Tauri-Args @('build', '--bundles', 'nsis')) } finally { Pop-Location }
            $setup = Get-ChildItem (Join-Path $tauriDir 'target\release\bundle\nsis') -Filter '*-setup.exe' |
                Sort-Object LastWriteTime -Descending | Select-Object -First 1
            if (-not $setup) { Fail 'no NSIS installer found under target\release\bundle\nsis' }
            $instCopy = Join-Path $build ('installer\' + $setup.Name)
            New-Item -ItemType Directory -Force -Path (Split-Path $instCopy) | Out-Null
            Copy-Item $setup.FullName $instCopy -Force
            # Clean silent reinstall into a known folder (/D must be last and unquoted)
            $old = Join-Path $InstallDir 'uninstall.exe'
            if (Test-Path $old) { Start-Process -FilePath $old -ArgumentList '/S' -Wait; Start-Sleep -Seconds 2 }
            if (Test-Path $InstallDir) { Remove-Item $InstallDir -Recurse -Force -ErrorAction SilentlyContinue }
            $p = Start-Process -FilePath $instCopy -ArgumentList @('/S', "/D=$InstallDir") -Wait -PassThru
            if ($p.ExitCode -ne 0) { Fail "installer exited with $($p.ExitCode)" }
            $exe = Installed-Exe
            if (-not $exe) { Fail "no app exe in $InstallDir after install" }
            $appLogs = Join-Path $env:LOCALAPPDATA ((Tauri-Conf).identifier + '\logs')
            # Product name replaced by a placeholder in result files (verify_T0 C4)
            $info = [ordered]@{ installer_name = $setup.Name.Replace((App-Constants).APP_NAME, '<APP_NAME>'); installer_bytes = (Get-Item $instCopy).Length
                                install_dir = $InstallDir; exe = $exe; app_log_dir = $appLogs; date = (Get-Date -Format s) }
            [IO.File]::WriteAllText((Join-Path $logDir 'installer.json'), ($info | ConvertTo-Json), $utf8)
            Run-Logged 'sizes_installed' $py @('tools\run_T2.py', 'sizes', $InstallDir, (Join-Path $logDir 'sizes_installed.json'))
            Run-Logged 'sizes_installed_sidecar' $py @('tools\run_T2.py', 'sizes', (Join-Path $InstallDir 'sidecar'), (Join-Path $logDir 'sizes_installed_sidecar.json'), '--base', '_internal')
            Run-Logged 'signatures' $py @('tools\packaging\sign.py', 'check', $exe, (Join-Path $InstallDir 'sidecar\rocketstudio-sidecar.exe'), $instCopy, '--record', (Join-Path $logDir 'signing.json'))
            [IO.File]::WriteAllText((Join-Path $build 'first_launch_pending'), (Get-Date -Format s), $utf8)
            Write-Host ("installer {0}: {1:N0} MB; installed to {2}" -f $setup.Name, ((Get-Item $instCopy).Length / 1e6), $InstallDir)
        }
        'measure' {
            $exe = Installed-Exe
            if (-not $exe) { Fail "app not installed in $InstallDir; run -Stage installer first" }
            $routes = Default-Routes
            if ($routes -gt 0) { Write-Host "NOTE: $routes default route(s) present. For the offline run (verify_T2 K5a) turn Wi-Fi OFF and run this stage again." -ForegroundColor Yellow }
            $appLogs = Join-Path $env:LOCALAPPDATA ((Tauri-Conf).identifier + '\logs')
            Get-ChildItem $logDir -Filter 'launch_*' -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force
            $pending = Join-Path $build 'first_launch_pending'
            for ($i = 1; $i -le $Launches; $i++) {
                $first = ($i -eq 1) -and (Test-Path $pending)
                $out = Join-Path $logDir "launch_$i.json"
                $argv = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', 'tools\packaging\launch_T2.ps1', '-Exe', $exe,
                          '-Out', $out, '-AppLogDir', $appLogs, '-Run', "$i")
                if ($first) { $argv += '-FirstAfterInstall' }
                Run-Logged "launch_$i" 'powershell' $argv
                if ($first) { Remove-Item $pending -Force }
                Start-Sleep -Seconds 2
            }
        }
        'offline' {
            $routes = Default-Routes
            if ($routes -eq 0) { Fail 'no default route: turn Wi-Fi ON for the capture (the offline run is -Stage measure with Wi-Fi off)' }
            Run-Logged 'offline_check' 'powershell' @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', 'tools\offline_check.ps1',
                '-Task', 'T2', '-Tour', 'tools\packaging\tour_T2.ps1')
        }
        'report' {
            if (-not (Test-Path $py)) { Fail "$py not found" }
            Run-Logged 'report' $py @('-u', 'tools\run_T2.py', 'report')
        }
        'push' {
            # Large capture files stay local (.gitignore); their JSON summaries are committed.
            git add results/T2
            if (Test-Path 'app\src-tauri\Cargo.lock') { git add app/src-tauri/Cargo.lock }
            git commit -m "T2: laptop results"
            git pull --rebase origin task/T2-packaging
            git push origin HEAD
            if ($LASTEXITCODE -ne 0) { Fail 'git push failed' }
        }
    }
    Write-Host "run_T2 ${Stage}: done" -ForegroundColor Green
} finally {
    Pop-Location
}
exit 0
