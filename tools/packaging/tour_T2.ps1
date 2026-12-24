# tour_T2.ps1 - the scripted tour tools\offline_check.ps1 runs while capturing (T2, ADR-003, ADR-007).
# One self-test launch of the installed app: both buttons pressed, then the shell is killed.
# The app's process IDs are written to -PidFile for attribution.
# Usage (called by offline_check.ps1): powershell -File tools\packaging\tour_T2.ps1 -PidFile <json>
param([Parameter(Mandatory = $true)][string]$PidFile)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$inst = Join-Path $repo 'results\T2\logs\installer.json'
if (-not (Test-Path $inst)) { Write-Host 'tour_T2: FAIL (run tools\run_T2.ps1 -Stage installer first)'; exit 1 }
$info = Get-Content $inst -Raw | ConvertFrom-Json
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'launch_T2.ps1') `
    -Exe $info.exe -Out (Join-Path $repo 'results\T2\logs\offline\tour_launch.json') `
    -AppLogDir $info.app_log_dir -Run 0 -PidLog $PidFile -TrackPids
exit $LASTEXITCODE
