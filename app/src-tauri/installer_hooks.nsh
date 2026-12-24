; installer_hooks.nsh - NSIS hooks of the Windows installer (tauri.conf.json bundle.windows.nsis.installerHooks; T18).
; First-run warm-up at install (PLAN 8.11, T2 finding 3: the first run after install took 15-21 s for the flight engine: the
; matplotlib font cache, then Windows Defender scanning the new files). The post-install step runs the installed sidecar once with
; --warmup: it builds the matplotlib font cache in the app's own data folder (the folder the shell gives the sidecar at run time:
; %LOCALAPPDATA%\dev.rocketstudio.desktop, the identifier in tauri.conf.json), imports every library the engines load, and writes
; logs\warmup.json. Nothing is downloaded; a warm-up that fails leaves the app working (it then warms up on its first launch).

!macro NSIS_HOOK_POSTINSTALL
  DetailPrint "Preparing the engines (first-run warm-up)..."
  nsExec::ExecToLog '"$INSTDIR\sidecar\rocketstudio-sidecar.exe" --warmup install --log-dir "$LOCALAPPDATA\dev.rocketstudio.desktop\logs"'
  Pop $0
  DetailPrint "Warm-up finished (exit code $0)"
!macroend
