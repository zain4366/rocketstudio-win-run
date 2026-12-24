# clear_screen.ps1 - on a GitHub Windows machine, before the app is started: Windows' message about the machine's paging file ("System
# Properties") is closed, because it holds the keyboard, and every window is minimised. Called by tools/ci/win_check.py.
Add-Type -Namespace Screen -Name User32 -MemberDefinition @'
[DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr FindWindow(string cls, string title);
[DllImport("user32.dll")] public static extern bool PostMessage(IntPtr hWnd, uint msg, IntPtr w, IntPtr l);
'@
for ($i = 0; $i -lt 10; $i++) {
    $h = [Screen.User32]::FindWindow([NullString]::Value, 'System Properties')
    if ($h -eq [IntPtr]::Zero) { break }
    Write-Host "closing Windows' message 'System Properties'"
    [void][Screen.User32]::PostMessage($h, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero)      # WM_CLOSE
    Start-Sleep -Milliseconds 500
}
(New-Object -ComObject Shell.Application).MinimizeAll()
Start-Sleep 2
Write-Host 'windows with a title:'
Get-Process | Where-Object { $_.MainWindowTitle } | ForEach-Object { Write-Host "  $($_.ProcessName): $($_.MainWindowTitle)" }
if ([Screen.User32]::FindWindow([NullString]::Value, 'System Properties') -ne [IntPtr]::Zero) { Write-Host 'the message is still open'; exit 1 }
exit 0
