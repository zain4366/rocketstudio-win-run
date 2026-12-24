# tour_T10_download.ps1 - the download stage's tour for tools\offline_check.ps1 (it passes only -PidFile):
# tools\t10\tour_T10.ps1 -Kind download (verify_T10 O2, L1).
param([Parameter(Mandatory = $true)][string]$PidFile)
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'tour_T10.ps1') -PidFile $PidFile -Kind download
exit $LASTEXITCODE
