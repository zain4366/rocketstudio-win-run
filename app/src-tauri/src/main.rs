// Shell (ADR-007; pattern from FoilStudio, KICKOFF Part D lesson 7). T2 packaging spike; T6 adds
// the remembered window state (UX-S1) and a test-only hook for extra browser switches.
//
// 1. Start the PyInstaller onedir sidecar (bundled as a resource folder) with a per-launch
//    random token in its environment, no console window, stdout piped.
// 2. Put it in a Job Object with KILL_ON_JOB_CLOSE before it starts its engine workers, so
//    Windows kills the sidecar and every worker when this process ends for any reason. macOS has
//    no such object (T32a, ADR-037): there the sidecar leads a process group of its own, watches
//    this process (ROCKETSTUDIO_PARENT_PID) and ends the whole group when it is gone.
// 3. Meanwhile open the window on about:blank; on "ROCKETSTUDIO_READY {port}" move it
//    to http://127.0.0.1:<port>/auth?token=..., which the sidecar turns into a session cookie.
// The webview may navigate only to that origin (ADR-003). If the sidecar does not start, a
// bundled local error page explains why. Start-up times go to <logs>/shell_timing.json.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::fs::{self, File, OpenOptions};
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::mpsc;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use tauri::{Manager, WebviewUrl, WebviewWindowBuilder};

const CONSTANTS: &str = include_str!("../../../shared/constants.json");
#[cfg(windows)]
const SIDECAR_EXE: &str = "rocketstudio-sidecar.exe";
#[cfg(not(windows))]
const SIDECAR_EXE: &str = "rocketstudio-sidecar";
// The bundled error page (src-tauri/static): WebView2 serves it under a host name, WKWebView under a scheme.
#[cfg(windows)]
const ERROR_PAGE: &str = "http://tauri.localhost/index.html";
#[cfg(not(windows))]
const ERROR_PAGE: &str = "tauri://localhost/index.html";
const READY_PREFIX: &str = "ROCKETSTUDIO_READY ";
const READY_TIMEOUT: Duration = Duration::from_secs(30);
#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;
// Setting extra WebView2 arguments replaces wry's defaults, so they are repeated first
// (msWebOOUI, msPdfOOUI, msSmartScreenProtection); the rest switch off background networking.
// T2 capture (Wi-Fi on) still saw WebView2 resolve substrate.office.com, connect to it, and
// look up "wpad" (proxy auto-detection). So, as the enforcement layer behind the flags:
// --no-proxy-server stops WPAD, and --host-resolver-rules makes every host name fail to
// resolve inside WebView2. The UI uses the IP literal 127.0.0.1, which needs no resolution.
// The second capture showed substrate.office.com still contacted by the WebView2 browser
// process, outside Chromium's resolver (Microsoft account sign-in, OneAuth/WAM). Disabling
// the msOneAuthWAM feature stopped it in WebView2Feedback issue #5760. T6 (capture of a 70 s
// e2e run with a remote-debugging port attached) saw it once more, so implicit sign-in with the
// Windows account (msSingleSignOnOSForPrimaryAccountIsShared, WebView2 browser flags page) is off too.
#[cfg(windows)]
const BROWSER_ARGS: &str = "--disable-features=msWebOOUI,msPdfOOUI,msSmartScreenProtection,\
AutofillServerCommunication,OptimizationHints,Translate,MediaRouter,msOneAuthWAM,\
msSingleSignOnOSForPrimaryAccountIsShared \
--disable-background-networking --disable-component-update --disable-domain-reliability \
--disable-sync --no-pings --no-first-run --disable-breakpad --no-proxy-server \
--host-resolver-rules=\"MAP * ~NOTFOUND, EXCLUDE 127.0.0.1\"";

fn epoch_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0)
}

fn strip_verbatim(p: PathBuf) -> PathBuf {
    // \\?\C:\... paths confuse some programs; the sidecar's own path handling expects a plain one.
    let s = p.to_string_lossy().to_string();
    match s.strip_prefix(r"\\?\") {
        Some(rest) if !rest.starts_with("UNC\\") => PathBuf::from(rest),
        _ => p,
    }
}

fn log_line(dir: &Path, msg: &str) {
    if let Ok(mut f) = OpenOptions::new()
        .create(true)
        .append(true)
        .open(dir.join("shell.log"))
    {
        let _ = writeln!(f, "{} {}", epoch_ms(), msg);
    }
}

fn log_dir(handle: &tauri::AppHandle) -> PathBuf {
    let base = handle
        .path()
        .app_local_data_dir()
        .unwrap_or_else(|_| std::env::temp_dir().join("rocketstudio"));
    let dir = strip_verbatim(base).join("logs");
    let _ = fs::create_dir_all(&dir);
    dir
}

fn token_hex() -> Result<String, String> {
    let mut b = [0u8; 32];
    getrandom::getrandom(&mut b).map_err(|e| format!("no system random source: {e}"))?;
    Ok(b.iter().map(|x| format!("{x:02x}")).collect())
}

fn sidecar_path(handle: &tauri::AppHandle) -> Result<PathBuf, String> {
    #[cfg(debug_assertions)]
    if let Ok(p) = std::env::var("ROCKETSTUDIO_SIDECAR_EXE") {
        return Ok(PathBuf::from(p));
    }
    let res = handle
        .path()
        .resource_dir()
        .map_err(|e| format!("resource folder unknown: {e}"))?;
    let p = strip_verbatim(res).join("sidecar").join(SIDECAR_EXE);
    if p.is_file() {
        Ok(p)
    } else {
        Err(format!("sidecar not found at {}", p.display()))
    }
}

#[cfg(windows)]
mod job {
    //! One Job Object for the whole app: KILL_ON_JOB_CLOSE ends every process in it when the
    //! last handle closes, which happens when this process exits, crashes or is killed.
    use std::os::windows::io::AsRawHandle;
    use std::sync::OnceLock;
    use windows_sys::Win32::Foundation::HANDLE;
    use windows_sys::Win32::System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
        SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    };

    struct Job(HANDLE);
    unsafe impl Send for Job {}
    unsafe impl Sync for Job {}
    static JOB: OnceLock<Result<Job, String>> = OnceLock::new();

    fn create() -> Result<Job, String> {
        unsafe {
            let h = CreateJobObjectW(std::ptr::null(), std::ptr::null());
            if h.is_null() {
                return Err(format!(
                    "CreateJobObjectW failed: {}",
                    std::io::Error::last_os_error()
                ));
            }
            let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
            info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
            let ok = SetInformationJobObject(
                h,
                JobObjectExtendedLimitInformation,
                &info as *const _ as *const core::ffi::c_void,
                std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
            );
            if ok == 0 {
                return Err(format!(
                    "SetInformationJobObject failed: {}",
                    std::io::Error::last_os_error()
                ));
            }
            Ok(Job(h))
        }
    }

    pub fn assign(child: &std::process::Child) -> Result<(), String> {
        let job = JOB.get_or_init(create).as_ref().map_err(|e| e.clone())?;
        let ok = unsafe { AssignProcessToJobObject(job.0, child.as_raw_handle() as HANDLE) };
        if ok == 0 {
            return Err(format!(
                "AssignProcessToJobObject failed: {}",
                std::io::Error::last_os_error()
            ));
        }
        Ok(())
    }
}

fn start_sidecar(
    handle: &tauri::AppHandle,
    logs: &Path,
    t0: u64,
    timing: &mut serde_json::Value,
) -> Result<tauri::Url, String> {
    let exe = sidecar_path(handle)?;
    let token = token_hex()?;
    let errf = File::create(logs.join("sidecar_stderr.log"))
        .map_err(|e| format!("cannot write logs in {}: {e}", logs.display()))?;
    let mut cmd = Command::new(&exe);
    cmd.current_dir(exe.parent().unwrap_or(logs))
        .env("ROCKETSTUDIO_TOKEN", &token)
        .env("ROCKETSTUDIO_SHELL_T0_MS", t0.to_string())
        .env("ROCKETSTUDIO_PARENT_PID", std::process::id().to_string())
        .env("ROCKETSTUDIO_LOG_DIR", logs)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::from(errf));
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        cmd.process_group(0); // the sidecar and its workers in one group, which the sidecar ends with this process
    }
    let mut child = cmd
        .spawn()
        .map_err(|e| format!("cannot start {}: {e}", exe.display()))?;
    timing["sidecar_spawned_ms"] = epoch_ms().into();
    #[cfg(windows)]
    if let Err(e) = job::assign(&child) {
        let _ = child.kill();
        return Err(format!(
            "sidecar stopped: it could not be tied to the app's lifetime ({e})"
        ));
    }
    timing["job_assigned_ms"] = epoch_ms().into();

    let stdout = child.stdout.take().ok_or("no sidecar stdout")?;
    let (tx, rx) = mpsc::channel::<String>();
    let out_log = logs.join("sidecar_stdout.log");
    std::thread::spawn(move || {
        // Keep draining after READY so the sidecar never blocks on a full pipe.
        let mut f = File::create(out_log).ok();
        for line in BufReader::new(stdout).lines() {
            let Ok(line) = line else { break };
            if let Some(f) = f.as_mut() {
                let _ = writeln!(f, "{line}");
            }
            let _ = tx.send(line);
        }
    });
    let logs_owned = logs.to_path_buf();
    std::thread::spawn(move || {
        let status = child.wait();
        log_line(&logs_owned, &format!("sidecar exited: {status:?}"));
    });

    let deadline = Instant::now() + READY_TIMEOUT;
    loop {
        let left = deadline.saturating_duration_since(Instant::now());
        match rx.recv_timeout(left) {
            Ok(line) => {
                if let Some(rest) = line.strip_prefix(READY_PREFIX) {
                    let v: serde_json::Value = serde_json::from_str(rest.trim())
                        .map_err(|e| format!("bad READY line from sidecar: {e}"))?;
                    let port = v
                        .get("port")
                        .and_then(|p| p.as_u64())
                        .ok_or("READY line has no port")?;
                    timing["sidecar_ready_ms"] = epoch_ms().into();
                    timing["port"] = port.into();
                    return tauri::Url::parse(&format!(
                        "http://127.0.0.1:{port}/auth?token={token}"
                    ))
                    .map_err(|e| format!("bad sidecar URL: {e}"));
                }
            }
            Err(mpsc::RecvTimeoutError::Timeout) => {
                return Err(format!(
                    "sidecar did not report ready within {} s",
                    READY_TIMEOUT.as_secs()
                ))
            }
            Err(mpsc::RecvTimeoutError::Disconnected) => {
                return Err("sidecar exited during start-up (see sidecar_stderr.log)".into())
            }
        }
    }
}

// UX-S1 (T6): the window remembers its size, position and maximised state between launches.
// Stored in logical pixels beside the logs folder, so a changed Windows scaling still gives a
// sensible size; a saved position that is on no monitor any more is replaced by a centred window.
struct WinState {
    x: f64,
    y: f64,
    w: f64,
    h: f64,
    maximized: bool,
}

fn state_file(handle: &tauri::AppHandle) -> PathBuf {
    let logs = log_dir(handle);
    logs.parent().unwrap_or(&logs).join("window_state.json")
}

fn load_state(path: &Path) -> Option<WinState> {
    let text = fs::read_to_string(path).ok()?;
    let v: serde_json::Value = serde_json::from_str(&text).ok()?;
    let num = |k: &str| v.get(k).and_then(|x| x.as_f64());
    let s = WinState {
        x: num("x")?,
        y: num("y")?,
        w: num("w")?,
        h: num("h")?,
        maximized: v
            .get("maximized")
            .and_then(|m| m.as_bool())
            .unwrap_or(false),
    };
    let sane = s.w >= 1280.0
        && s.h >= 720.0
        && s.w <= 16384.0
        && s.h <= 16384.0
        && s.x.abs() <= 32768.0
        && s.y.abs() <= 32768.0;
    if sane {
        Some(s)
    } else {
        None
    }
}

fn save_state(win: &tauri::WebviewWindow, path: &Path) {
    if win.is_minimized().unwrap_or(false) {
        return;
    }
    let maximized = win.is_maximized().unwrap_or(false);
    let mut v = fs::read_to_string(path)
        .ok()
        .and_then(|t| serde_json::from_str::<serde_json::Value>(&t).ok())
        .filter(|v| v.is_object())
        .unwrap_or_else(|| serde_json::json!({}));
    if !maximized {
        let scale = win.scale_factor().unwrap_or(1.0);
        if let (Ok(p), Ok(sz)) = (win.outer_position(), win.inner_size()) {
            let p = p.to_logical::<f64>(scale);
            let sz = sz.to_logical::<f64>(scale);
            v["x"] = serde_json::Value::from(p.x);
            v["y"] = serde_json::Value::from(p.y);
            v["w"] = serde_json::Value::from(sz.width);
            v["h"] = serde_json::Value::from(sz.height);
        }
    }
    v["maximized"] = serde_json::Value::from(maximized);
    let _ = fs::write(path, v.to_string());
}

fn open_window(
    handle: &tauri::AppHandle,
    title: &str,
    url: WebviewUrl,
) -> tauri::Result<tauri::WebviewWindow> {
    let spath = state_file(handle);
    let saved = load_state(&spath);
    let (w, h) = saved
        .as_ref()
        .map(|s| (s.w, s.h))
        .unwrap_or((1440.0, 860.0));
    let mut b = WebviewWindowBuilder::new(handle, "main", url)
        .title(title)
        .inner_size(w, h)
        .min_inner_size(1280.0, 720.0)
        // App background (dark --bg) behind the blank start page, so the window does not flash white.
        .background_color(tauri::window::Color(11, 15, 23, 255))
        .on_navigation(|u| {
            // Only the sidecar's loopback origin and the bundled error page (ADR-003).
            let host = u.host_str().unwrap_or("");
            (u.scheme() == "http" && host == "127.0.0.1")
                || u.as_str() == "about:blank"
                || u.scheme() == "tauri"
                || (u.scheme() == "http" && host == "tauri.localhost")
        });
    if let Some(s) = saved.as_ref() {
        b = b.position(s.x, s.y);
    }
    // ROCKETSTUDIO_EXTRA_BROWSER_ARGS (test runs only, tools/run_T6.ps1): extra Chromium switches
    // appended after ours, e.g. the remote-debugging port Playwright connects to and the GPU
    // choice for the chart benchmark. Unset in normal use.
    #[cfg(windows)]
    {
        let extra = std::env::var("ROCKETSTUDIO_EXTRA_BROWSER_ARGS").unwrap_or_default();
        let args = if extra.trim().is_empty() {
            BROWSER_ARGS.to_string()
        } else {
            format!("{} {}", BROWSER_ARGS, extra.trim())
        };
        b = b.additional_browser_args(&args);
    }
    let win = b.build()?;
    if saved.as_ref().map(|s| s.maximized).unwrap_or(false) {
        let _ = win.maximize();
    }
    if let Ok(None) = win.current_monitor() {
        let _ = win.center();
    }
    let w2 = win.clone();
    let last = std::sync::Mutex::new(Instant::now());
    win.on_window_event(move |e| match e {
        tauri::WindowEvent::CloseRequested { .. } => save_state(&w2, &spath),
        tauri::WindowEvent::Moved(_) | tauri::WindowEvent::Resized(_) => {
            let now = Instant::now();
            if let Ok(mut t) = last.lock() {
                if now.duration_since(*t) >= Duration::from_millis(800) {
                    *t = now;
                    save_state(&w2, &spath);
                }
            }
        }
        _ => {}
    });
    Ok(win)
}

// The WebView2 environment takes about 1 s to create and the sidecar about 0.4 s to report
// ready, so both start at once (verify_T2 K1): the window opens on about:blank over the app's
// background colour and moves to the sidecar's URL as soon as both are ready. If the sidecar
// fails, the same window shows the bundled error page with the reason in the URL fragment.
// Round 4 opened a bundled page on http://tauri.localhost first; that run was also the first in
// which the 15 s T2 tour saw WebView2 contact substrate.office.com (FR-T6-01). about:blank keeps
// the first host-name navigation out of start-up: the next one is the IP literal 127.0.0.1.
fn launch(handle: tauri::AppHandle, title: String, t0: u64) {
    let logs = log_dir(&handle);
    let (tx, rx) = mpsc::channel::<(Result<tauri::Url, String>, serde_json::Value)>();
    {
        let handle = handle.clone();
        let logs = logs.clone();
        std::thread::spawn(move || {
            let mut t = serde_json::json!({});
            let r = start_sidecar(&handle, &logs, t0, &mut t);
            let _ = tx.send((r, t));
        });
    }
    let mut timing = serde_json::json!({ "t0_ms": t0, "pid": std::process::id() });
    let blank = tauri::Url::parse("about:blank").expect("about:blank parses");
    let win = match open_window(&handle, &title, WebviewUrl::External(blank)) {
        Ok(w) => Some(w),
        Err(e) => {
            log_line(&logs, &format!("window failed: {e}"));
            None
        }
    };
    timing["window_built_ms"] = epoch_ms().into();
    let (res, side) = rx.recv().unwrap_or_else(|_| {
        (
            Err("sidecar start-up thread stopped".to_string()),
            serde_json::json!({}),
        )
    });
    if let (Some(dst), Some(src)) = (timing.as_object_mut(), side.as_object()) {
        for (k, v) in src {
            dst.insert(k.clone(), v.clone());
        }
    }
    match (res, win) {
        (Ok(url), Some(win)) => {
            if let Err(e) = win.navigate(url) {
                log_line(&logs, &format!("navigation to the sidecar failed: {e}"));
            }
            timing["navigate_ms"] = epoch_ms().into();
        }
        (Ok(_), None) => {}
        (Err(msg), win) => {
            log_line(&logs, &format!("start-up error: {msg}"));
            timing["error"] = msg.clone().into();
            if let Some(win) = win {
                let page = win
                    .url()
                    .ok()
                    .and_then(|u| u.join("index.html").ok())
                    .or_else(|| tauri::Url::parse(ERROR_PAGE).ok());
                if let Some(mut page) = page {
                    page.set_fragment(Some(msg.as_str()));
                    if let Err(e) = win.navigate(page) {
                        log_line(&logs, &format!("error page failed: {e}"));
                    }
                }
            }
        }
    }
    let _ = fs::write(logs.join("shell_timing.json"), timing.to_string());
}

fn main() {
    let t0 = epoch_ms();
    let consts: serde_json::Value =
        serde_json::from_str(CONSTANTS).expect("shared/constants.json must parse");
    let title = consts
        .get("APP_NAME")
        .and_then(|v| v.as_str())
        .unwrap_or("app")
        .to_string();
    tauri::Builder::default()
        .setup(move |app| {
            let handle = app.handle().clone();
            std::thread::spawn(move || launch(handle, title, t0));
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running the shell");
}
