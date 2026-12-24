# T3_offline_tour.ps1 - workload for tools\offline_check.ps1 -Tour: RocketPy flights from local files only (ADR-003).
# -PidFile (passed by T2's offline_check.ps1): writes {root_pid, pids: [{pid, name}]} so the capture can
# attribute network events to this workload. The T0 skeleton calls it without -PidFile.
param([string]$PidFile = '')
$repo = Split-Path -Parent $PSScriptRoot
$py = if ($env:ROCKET_PYTHON) { $env:ROCKET_PYTHON } else { 'D:\rocket\venv\Scripts\python.exe' }
$env:PYTHONIOENCODING = 'utf-8'
$env:MPLBACKEND = 'Agg'
$proc = Start-Process -FilePath $py -ArgumentList @('-u', (Join-Path $repo 'tools\run_T3.py'), 'offline_tour') -NoNewWindow -PassThru
if ($PidFile) {
    @{ root_pid = $PID; pids = @(@{ pid = $PID; name = 'powershell (tour)' }, @{ pid = $proc.Id; name = 'python (RocketPy flights)' }) } |
        ConvertTo-Json -Depth 3 | Set-Content -Path $PidFile -Encoding UTF8
}
$proc.WaitForExit()
exit $proc.ExitCode
