# clear_screen.ps1 - on a GitHub Windows machine, before the app is started: Windows' message about the machine's paging file ("System
# Properties") is closed, because it holds the keyboard, and every window is minimised. The screen becomes 1920 x 1080: at the machine's own
# 1024 x 768 the app's window covers all of it, so the mouse cursor has no place outside the window (tools/t18/park_cursor.ps1).
# Called by tools/ci/win_check.py. With -KeepWindows nothing is minimised (T18's walkthrough): with
# everything minimised the desktop is in front, and Windows may leave an app that a script starts behind it, without the keyboard.
param([switch]$KeepWindows)
Add-Type -Namespace Screen -Name User32 -MemberDefinition @'
[DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr FindWindow(string cls, string title);
[DllImport("user32.dll")] public static extern bool PostMessage(IntPtr hWnd, uint msg, IntPtr w, IntPtr l);
'@
try { Set-DisplayResolution -Width 1920 -Height 1080 -Force } catch { Write-Host "screen size not changed: $_" }
Add-Type -AssemblyName System.Windows.Forms
$b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
Write-Host "screen: $($b.Width) x $($b.Height)"
# closing the message can bring up the settings window it belongs to, so both are looked for until neither has been there for 3 seconds
$titles = 'System Properties', 'Performance Options', 'Virtual Memory'
function Open-Titles { @($titles | Where-Object { [Screen.User32]::FindWindow([NullString]::Value, $_) -ne [IntPtr]::Zero }) }
$quiet = 0
for ($i = 0; $i -lt 40 -and $quiet -lt 6; $i++) {
    $open = Open-Titles
    if ($open.Count) { $quiet = 0 } else { $quiet++ }
    foreach ($t in $open) {
        Write-Host "closing Windows' own '$t'"
        [void][Screen.User32]::PostMessage([Screen.User32]::FindWindow([NullString]::Value, $t), 0x0010, [IntPtr]::Zero, [IntPtr]::Zero)      # WM_CLOSE
    }
    Start-Sleep -Milliseconds 500
}
if (-not $KeepWindows) { (New-Object -ComObject Shell.Application).MinimizeAll() }
Start-Sleep 2
Write-Host 'windows with a title:'
Get-Process | Where-Object { $_.MainWindowTitle } | ForEach-Object { Write-Host "  $($_.ProcessName): $($_.MainWindowTitle)" }
$open = Open-Titles
if ($open.Count) { Write-Host "still open: $($open -join ', ')"; exit 1 }
exit 0
