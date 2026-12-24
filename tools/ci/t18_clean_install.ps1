# t18_clean_install.ps1 - T18's clean install and keyboard-only walkthrough on a fresh GitHub Actions Windows machine (the owner's
# decision 2026-12-23, ADR-018 decision 24). The machine is new for every run and has never had the app. Runs
# tools\t18\owner_clean_install.ps1 on the installer that the laptop round built and measured, with
# keyboard_driver.ps1 pressing the keys, then labels the records "github-actions". Called by .github\workflows\t18-clean-install.yml.
$ErrorActionPreference = 'Stop'
if (-not $env:GITHUB_RUN_ID) { throw 'only for GitHub Actions: on your own computer use tools\t18\owner_clean_install.ps1' }
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$out = Join-Path $repo 'results\T18\owner'
$log = Join-Path $out 'ci'
New-Item -ItemType Directory -Force -Path $log | Out-Null
Start-Transcript (Join-Path $log 'transcript.log') | Out-Null
$python = (Get-Command python.exe).Source
$want = Get-Content (Join-Path $repo 'results\T18\installer.json') -Raw | ConvertFrom-Json
# A public run repository carries the installer and the test files only, not the source code (ADR-019 decision 16). Then no code hash
# is computed here and the records say null: tools\ci\public_clean_install.py writes it on the laptop, after its own checks.
if (Test-Path (Join-Path $repo 'tools\run_T18.py')) {
    $hash = "$(& $python (Join-Path $repo 'tools\run_T18.py') code-hash | Select-Object -Last 1)".Trim()
    if ($hash -ne $want.code_hash) { throw "code hash $hash is not the tested build's $($want.code_hash)" }
} else { Write-Host 'no source code in this repository: the code hash is left out of the records' }
# owner_clean_install.ps1 looks for node here (it takes every node folder off PATH first)
if (-not (Test-Path 'D:\')) { New-Item -ItemType Directory -Force 'C:\ddrive' | Out-Null; subst D: C:\ddrive }
New-Item -ItemType Directory -Force 'D:\flex\tools\node22' | Out-Null
Copy-Item (Get-Command node.exe).Source 'D:\flex\tools\node22\node.exe' -Force
if (-not $env:PLAYWRIGHT_CORE) { throw 'PLAYWRIGHT_CORE is not set' }
$ps = 'powershell.exe'
$raw = Join-Path $out 'raw'
$drv = Start-Process $ps -PassThru -WindowStyle Hidden -RedirectStandardOutput (Join-Path $log 'keyboard_driver.log') -RedirectStandardError (Join-Path $log 'keyboard_driver_err.log') -ArgumentList @(
    '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$(Join-Path $PSScriptRoot 'keyboard_driver.ps1')`"", '-Record', "`"$(Join-Path $raw 'walkthrough_raw.json')`"", '-ShotDir', "`"$log`"")
$null = $drv.Handle
# The goldens were seeded on the laptop and are compared at 1e-9. OpenBLAS and NumPy choose their code by processor, and the last bits
# they return move an adaptive flight solution by up to about 1e-3 (measured on the laptop itself with OPENBLAS_CORETYPE=Nehalem).
# So that like is compared with like, the libraries' own switches select the laptop's code path here (Haswell, no AVX-512); the same
# app is checked again below without them, recorded and not gated.
$env:OPENBLAS_CORETYPE = 'Haswell'
$env:NPY_DISABLE_CPU_FEATURES = 'X86_V4 AVX512_ICL AVX512_SPR'
# both streams to files: a warning on stderr must not stop this script, and the logs are kept whatever happens
$own = Start-Process $ps -PassThru -NoNewWindow -RedirectStandardOutput (Join-Path $log 'owner_clean_install.log') -RedirectStandardError (Join-Path $log 'owner_clean_install_err.log') -ArgumentList @(
    '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$(Join-Path $repo 'tools\t18\owner_clean_install.ps1')`"", '-Repo', "`"$repo`"", '-Python', "`"$python`"")
$null = $own.Handle
if (-not $own.WaitForExit(1800000)) { $own.Kill(); Write-Host 'owner_clean_install.ps1 stopped after 30 minutes' }
$rc = $own.ExitCode
Get-Content (Join-Path $log 'owner_clean_install.log'), (Join-Path $log 'owner_clean_install_err.log')
if (-not $drv.WaitForExit(60000)) { $drv.Kill() }
Remove-Item Env:OPENBLAS_CORETYPE, Env:NPY_DISABLE_CPU_FEATURES
$dest = Join-Path $env:LOCALAPPDATA 'Programs\rocketstudio-T18-clean'
# its own empty data folder: the app keeps solved results, and the first check's would be served again
$env:ROCKETSTUDIO_USER_DATA = Join-Path $env:RUNNER_TEMP 'rs_native_data'
$env:ROCKETSTUDIO_EXTRA_BROWSER_ARGS = '--remote-debugging-port=9335'
$app = Start-Process (Join-Path $dest 'rocketstudio.exe') -PassThru
Remove-Item Env:ROCKETSTUDIO_EXTRA_BROWSER_ARGS, Env:ROCKETSTUDIO_USER_DATA
$chk = Start-Process 'D:\flex\tools\node22\node.exe' -PassThru -NoNewWindow -RedirectStandardOutput (Join-Path $log 'native_cpu_check.log') -ArgumentList @(
    "`"$(Join-Path $repo 'tools\t18\clean_check.cjs')`"", '--cdp', '9335', '--out', "`"$(Join-Path $raw 'native_cpu_check.json')`"", '--goldens', "`"$(Join-Path $repo 'examples\goldens')`"", '--install', "`"$dest`"")
$null = $chk.Handle
if (-not $chk.WaitForExit(600000)) { $chk.Kill() }
if (-not $app.HasExited) { $app.Kill() }
Write-Host 'the same app without the two switches (recorded, not gated):'
Get-Content (Join-Path $log 'native_cpu_check.log')
$env:T18_CPU = (Get-CimInstance Win32_Processor | Select-Object -First 1).Name
Get-Content (Join-Path $log 'keyboard_driver.log')
& $python (Join-Path $PSScriptRoot 'label_t18.py') $out
$eq = @((Get-Content (Join-Path $out 'clean_install.json') -Raw | ConvertFrom-Json).examples.PSObject.Properties | Where-Object { $_.Value.equal_golden }).Count
Write-Host "examples equal to their goldens on the laptop's code path: $eq of 5"
Write-Host "owner_clean_install exit $rc, keyboard driver exit $($drv.ExitCode)"
if ($rc -ne 0 -or $drv.ExitCode -ne 0 -or $eq -ne 5) { exit 1 }
exit 0
