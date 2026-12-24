# app/src-tauri

Rust shell (Tauri v2). T2 skeleton (ADR-007): starts the PyInstaller onedir sidecar from the
`sidecar/` resource folder with a per-launch token, ties it to a Job Object with
KILL_ON_JOB_CLOSE, waits for `ROCKETSTUDIO_READY {port}` and opens the window on the sidecar's
127.0.0.1 origin. `static/` holds only the local start-up error page. Window title and installer
product name come from `shared/constants.json` (APP_NAME; `tools/run_T2.ps1` passes it to the
Tauri CLI as a config override). Build: `tools\run_T2.ps1 -Stage tauri` / `-Stage installer`.
Icons: placeholder made by `tools/packaging/make_icons.py`.
