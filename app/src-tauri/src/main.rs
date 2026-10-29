//! A native window around the rein editing surface.
//!
//! The Python server owns the project, the index, rendering and the op log.
//! This shell starts it for a project, waits for the port, and points a
//! WKWebView at the React surface it serves. The project comes from
//! `REIN_PROJECT`, the last project opened, or the Open Project dialog; the
//! `rein` command comes from `REIN_BIN`, a project's own virtualenv, PATH, or
//! the login shell. Loading the server URL means the page, the API and the
//! proxy all share an origin.

use std::fs::{self, OpenOptions};
use std::io::Write;
use std::net::{SocketAddr, TcpStream};
#[cfg(unix)]
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::Mutex;
use std::thread::{self, sleep};
use std::time::{Duration, Instant};

use tauri::menu::{MenuBuilder, MenuItemBuilder, SubmenuBuilder};
use tauri::{AppHandle, Manager, RunEvent};

const OPEN_PROJECT: &str = "open_project";

struct ServerProcess {
    port: u16,
    /// The server this shell owns, once it is listening.
    child: Mutex<Option<Child>>,
    /// A server still starting, so a quit or a project switch can stop it.
    pending: Mutex<Option<(u64, u32)>>,
    /// Bumped on every start and stop; a worker whose epoch is stale stops.
    epoch: AtomicU64,
    quitting: AtomicBool,
}

impl ServerProcess {
    fn new(port: u16) -> Self {
        Self {
            port,
            child: Mutex::new(None),
            pending: Mutex::new(None),
            epoch: AtomicU64::new(0),
            quitting: AtomicBool::new(false),
        }
    }

    fn stopped(&self, epoch: u64) -> bool {
        self.quitting.load(Ordering::SeqCst) || self.epoch.load(Ordering::SeqCst) != epoch
    }

    fn stop(&self) {
        let mut guard = self.child.lock().unwrap_or_else(|error| error.into_inner());
        if let Some(mut child) = guard.take() {
            kill_tree(child.id());
            let _ = child.kill();
            let _ = child.wait();
        }
        drop(guard);
        let mut pending = self.pending.lock().unwrap_or_else(|error| error.into_inner());
        if let Some((_, pid)) = pending.take() {
            kill_tree(pid);
        }
    }
}

/// The server shells out to ffmpeg and node, so stopping it means stopping the
/// group it leads: a half-finished render should not outlive the editor.
fn kill_tree(pid: u32) {
    #[cfg(unix)]
    unsafe {
        libc::kill(-(pid as i32), libc::SIGKILL);
    }
    #[cfg(not(unix))]
    {
        let _ = Command::new("/bin/kill").arg("-9").arg(pid.to_string()).status();
    }
}

fn port() -> u16 {
    std::env::var("REIN_PORT")
        .ok()
        .and_then(|value| value.parse::<u16>().ok())
        .filter(|port| *port != 0)
        .unwrap_or(8765)
}

fn app_url(port: u16) -> String {
    format!("http://127.0.0.1:{port}/app/")
}

fn reachable(port: u16) -> bool {
    TcpStream::connect_timeout(
        &SocketAddr::from(([127, 0, 0, 1], port)),
        Duration::from_millis(200),
    )
    .is_ok()
}

/// `~/Library/Application Support/com.rein.editor`, which holds the last
/// project, the resolved CLI path and the server log.
fn support_dir() -> Option<PathBuf> {
    let home = std::env::var_os("HOME")?;
    let dir = PathBuf::from(home).join("Library/Application Support/com.rein.editor");
    fs::create_dir_all(&dir).ok()?;
    Some(dir)
}

fn support_file(name: &str) -> Option<PathBuf> {
    support_dir().map(|dir| dir.join(name))
}

/// A Finder launch has no visible stderr, so anything the window needs to tell
/// a developer also lands next to the server output.
fn log_line(text: &str) {
    if let Some(path) = support_file("server.log") {
        if let Ok(mut file) = OpenOptions::new().create(true).append(true).open(path) {
            let _ = writeln!(file, "{text}");
        }
    }
}

fn log_path() -> Option<PathBuf> {
    support_file("server.log")
}

fn read_setting(name: &str) -> Option<PathBuf> {
    let text = fs::read_to_string(support_file(name)?).ok()?;
    let path = PathBuf::from(text.trim());
    (!path.as_os_str().is_empty()).then_some(path)
}

fn write_setting(name: &str, path: &Path) {
    let Some(file) = support_file(name) else {
        return;
    };
    let temp = file.with_extension("tmp");
    if let Err(error) = fs::write(&temp, format!("{}\n", path.display()))
        .and_then(|_| fs::rename(&temp, &file))
    {
        log_line(&format!("could not remember {name}: {error}"));
    }
}

fn remember_project(path: &Path) {
    write_setting("recent", path);
}

fn remember_binary(path: &Path) {
    write_setting("bin", path);
}

/// The last project as recorded, without touching the project itself: a stat
/// in Documents can wait on a privacy prompt, and startup must not block.
fn recent_project() -> Option<PathBuf> {
    read_setting("recent")
}

fn is_executable(path: &Path) -> bool {
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        path.metadata()
            .map(|meta| meta.is_file() && meta.permissions().mode() & 0o111 != 0)
            .unwrap_or(false)
    }
    #[cfg(not(unix))]
    {
        path.is_file()
    }
}

/// A GUI app gets a short PATH, so login-shell resolution comes last and the
/// answer is remembered: opening one project from the checkout teaches the
/// shell where the CLI lives for every later project.
fn resolve_bin(project: &Path) -> Option<PathBuf> {
    if let Some(value) = std::env::var_os("REIN_BIN") {
        let path = PathBuf::from(value);
        if is_executable(&path) {
            return Some(path);
        }
    }
    // A project inside a checkout of rein uses that checkout's virtualenv,
    // ahead of the CLI another project taught the shell, so a working tree
    // stays the code the app runs.
    if let Some(parent) = project.parent() {
        for dir in parent.ancestors().take(8) {
            for candidate in [".venv/bin/rein", "venv/bin/rein"] {
                let path = dir.join(candidate);
                if is_executable(&path) {
                    return Some(path);
                }
            }
        }
    }
    if let Some(path) = read_setting("bin").filter(|path| is_executable(path)) {
        return Some(path);
    }
    if let Some(paths) = std::env::var_os("PATH") {
        for dir in std::env::split_paths(&paths) {
            let path = dir.join("rein");
            if is_executable(&path) {
                return Some(path);
            }
        }
    }
    let mut common = vec![
        PathBuf::from("/opt/homebrew/bin/rein"),
        PathBuf::from("/usr/local/bin/rein"),
    ];
    if let Some(home) = std::env::var_os("HOME") {
        common.push(PathBuf::from(home).join(".local/bin/rein"));
    }
    for path in common {
        if is_executable(&path) {
            return Some(path);
        }
    }
    login_shell_bin()
}

fn login_shell_bin() -> Option<PathBuf> {
    let output = Command::new("/bin/zsh")
        .args(["-lc", "command -v rein"])
        .stdin(Stdio::null())
        .output()
        .ok()?;
    if !output.status.success() {
        return None;
    }
    let stdout = String::from_utf8_lossy(&output.stdout);
    let path = PathBuf::from(stdout.lines().next()?.trim());
    (path.is_absolute() && is_executable(&path)).then_some(path)
}

/// The child inherits the user's PATH plus the places Homebrew and pip put
/// tools, because Finder launches with a minimal environment and the server
/// shells out to ffmpeg, node and npx.
fn child_path(extra: Option<&Path>) -> std::ffi::OsString {
    let mut dirs: Vec<PathBuf> = Vec::new();
    if let Some(dir) = extra {
        dirs.push(dir.to_path_buf());
    }
    if let Some(home) = std::env::var_os("HOME") {
        dirs.push(PathBuf::from(home).join(".local/bin"));
    }
    dirs.push(PathBuf::from("/opt/homebrew/bin"));
    dirs.push(PathBuf::from("/usr/local/bin"));
    if let Some(paths) = std::env::var_os("PATH") {
        dirs.extend(std::env::split_paths(&paths));
    }
    std::env::join_paths(dirs).unwrap_or_default()
}

fn clear_pending(state: &ServerProcess, epoch: u64) {
    let mut guard = state
        .pending
        .lock()
        .unwrap_or_else(|error| error.into_inner());
    if let Some((owner, _)) = *guard {
        if owner == epoch {
            *guard = None;
        }
    }
}

fn start_for(
    project: &Path,
    port: u16,
    state: &ServerProcess,
    epoch: u64,
) -> Result<Child, String> {
    let bin = resolve_bin(project).ok_or_else(|| {
        format!(
            "The `rein` command was not found. Install the CLI in this project's \
             environment, put it on PATH, or point REIN_BIN at it.\n\n\
             Opened: {}",
            project.display()
        )
    })?;
    // The worker waits for the previous server to release the port; anything
    // still listening here belongs to someone else, and navigating to it would
    // show a page this app did not start.
    if reachable(port) {
        return Err(format!(
            "Something else is already listening on port {port}, so the preview \
             server could not start. Quit the other app, or launch again with \
             REIN_PORT set to a free port.\n\n{}",
            log_hint()
        ));
    }
    let log = support_file("server.log")
        .and_then(|path| OpenOptions::new().create(true).append(true).open(path).ok())
        .ok_or_else(|| "Could not open the server log in Application Support.".to_string())?;
    let _ = writeln!(&log, "\n--- {} ---", project.display());
    let stdout = log
        .try_clone()
        .map_err(|error| format!("Could not write the server log: {error}"))?;
    let mut child = Command::new(&bin)
        .arg("preview")
        .arg(project)
        .arg("--port")
        .arg(port.to_string())
        .arg("--no-browser")
        .env("PATH", child_path(bin.parent()))
        .stdin(Stdio::null())
        .stdout(Stdio::from(stdout))
        .stderr(Stdio::from(log))
        .process_group(0)
        .spawn()
        .map_err(|error| format!("Could not start `{}`: {error}.", bin.display()))?;
    {
        let mut pending = state
            .pending
            .lock()
            .unwrap_or_else(|error| error.into_inner());
        *pending = Some((epoch, child.id()));
    }

    // Five minutes is long enough for a locked screen to unlock and a file
    // permission prompt to be answered; a healthy server binds in about a
    // second.
    let deadline = Instant::now() + Duration::from_secs(300);
    while !reachable(port) {
        if state.stopped(epoch) {
            kill_tree(child.id());
            let _ = child.kill();
            let _ = child.wait();
            clear_pending(state, epoch);
            return Err("cancelled".to_string());
        }
        if Instant::now() >= deadline {
            kill_tree(child.id());
            let _ = child.kill();
            let _ = child.wait();
            clear_pending(state, epoch);
            return Err(format!(
                "The preview server did not open port {port} within five minutes. \
                 If macOS asked whether Rein may access your files, choose Allow, \
                 then press ⌘O to try again.\n\n{}",
                log_hint()
            ));
        }
        match child.try_wait() {
            Ok(Some(status)) => {
                clear_pending(state, epoch);
                return Err(format!(
                    "The preview server stopped ({status}).\n\n{}",
                    log_hint()
                ));
            }
            Ok(None) => {}
            Err(error) => {
                kill_tree(child.id());
                let _ = child.kill();
                let _ = child.wait();
                clear_pending(state, epoch);
                return Err(format!(
                    "Could not check on the preview server: {error}.\n\n{}",
                    log_hint()
                ));
            }
        }
        sleep(Duration::from_millis(200));
    }

    match child.try_wait() {
        Ok(None) => {}
        Ok(Some(status)) => {
            clear_pending(state, epoch);
            return Err(format!(
                "The preview server stopped ({status}).\n\n{}",
                log_hint()
            ));
        }
        Err(error) => {
            kill_tree(child.id());
            let _ = child.kill();
            let _ = child.wait();
            clear_pending(state, epoch);
            return Err(format!(
                "Could not check on the preview server: {error}.\n\n{}",
                log_hint()
            ));
        }
    }

    remember_binary(&bin);
    Ok(child)
}

fn log_hint() -> String {
    match log_path() {
        Some(path) => format!("Server log: {}", path.display()),
        None => "The server log could not be written.".to_string(),
    }
}

fn pick_project() -> Option<PathBuf> {
    let mut dialog = rfd::FileDialog::new()
        .set_title("Open a rein project")
        .add_filter("rein project", &["json"]);
    if let Some(dir) = recent_project().and_then(|path| path.parent().map(Path::to_path_buf)) {
        dialog = dialog.set_directory(dir);
    }
    let path = dialog.pick_file()?;
    if path.is_file() {
        Some(fs::canonicalize(&path).unwrap_or(path))
    } else {
        None
    }
}

fn message(text: &str) {
    rfd::MessageDialog::new()
        .set_title("rein")
        .set_level(rfd::MessageLevel::Error)
        .set_description(text)
        .show();
}

fn escape(text: &str) -> String {
    text.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
}

fn shell_page(heading: &str, detail: &str, footer: &str) -> String {
    format!(
        "<!doctype html><html><head><meta charset='utf-8'><title>rein</title>\
<style>body{{margin:0;min-height:100vh;display:grid;place-items:center;\
background:#0a0a0b;color:#ececee;font:13px/1.6 -apple-system,BlinkMacSystemFont,sans-serif}}\
.card{{width:430px;padding:28px 30px;border:1px solid rgba(255,255,255,.08);\
border-radius:14px;background:#0f0f11;box-shadow:0 24px 60px rgba(0,0,0,.35)}}\
.mark{{font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:#6f6f78;margin:0 0 18px}}\
h1{{font-size:14px;font-weight:500;margin:0 0 8px}}\
p{{color:#a2a2a8;margin:0 0 12px}}\
code{{padding:1px 5px;border-radius:4px;background:rgba(255,255,255,.05);\
color:#e2d6bd;font:11px ui-monospace,Menlo,monospace}}\
.hint{{display:flex;align-items:center;gap:9px;margin:18px 0 0;color:#ececee}}\
.waiting{{display:flex;align-items:center;gap:9px;color:#d9d9de}}\
.dot{{width:6px;height:6px;border-radius:50%;background:#e2d6bd;\
animation:pulse 1.6s ease-in-out infinite}}\
@keyframes pulse{{0%,100%{{opacity:.25}}50%{{opacity:1}}}}\
kbd{{display:inline-flex;min-width:20px;height:20px;align-items:center;justify-content:center;\
padding:0 5px;border:1px solid rgba(255,255,255,.14);border-radius:5px;\
background:rgba(255,255,255,.04);color:#d9d9de;font:11px ui-monospace,Menlo,monospace}}\
.error{{padding:9px 11px;border:1px solid rgba(255,150,150,.18);border-radius:7px;\
background:rgba(255,120,120,.06);color:#e6b9b9;white-space:pre-wrap;word-break:break-word}}\
.foot{{margin:18px 0 0;padding-top:14px;border-top:1px solid rgba(255,255,255,.06);\
color:#6b6b73;font-size:11px;word-break:break-word}}\
</style></head><body><div class='card'><p class='mark'>rein</p>\
<h1>{heading}</h1>{detail}\
<p class='foot'>{footer}</p></div></body></html>",
        heading = escape(heading),
        detail = detail,
        footer = footer,
    )
}

fn data_url(html: &str) -> String {
    let mut out = String::from("data:text/html;charset=utf-8,");
    for byte in html.bytes() {
        match byte {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => {
                out.push(byte as char)
            }
            _ => out.push_str(&format!("%{byte:02X}")),
        }
    }
    out
}

fn no_project_url(port: u16) -> String {
    data_url(&shell_page(
        "No project open",
        "<p>Open a <code>project.json</code> to start editing.</p>\
         <p class='hint'><kbd>⌘O</kbd> Open Project…</p>",
        &format!("Local preview on port {port}."),
    ))
}

fn opening_url(project: &Path) -> String {
    data_url(&shell_page(
        "Opening the project",
        "<p class='waiting'><span class='dot'></span>Starting the preview server…</p>\
         <p>If macOS asks whether Rein may access your files, choose Allow. \
         The editor opens by itself when the server is ready.</p>\
         <p class='hint'><kbd>⌘O</kbd> Open a different project</p>",
        &escape(&format!("Project: {}", project.display())),
    ))
}

fn error_url(error: &str) -> String {
    data_url(&shell_page(
        "The project did not open",
        &format!(
            "<p class='error'>{}</p><p class='hint'><kbd>⌘O</kbd> Open Project…</p>",
            escape(error)
        ),
        &escape(&log_hint()),
    ))
}

fn initial_project() -> Option<PathBuf> {
    if let Some(value) = std::env::var_os("REIN_PROJECT") {
        return Some(PathBuf::from(value));
    }
    recent_project()
}

fn navigate(app: &AppHandle, url: &str) {
    let Some(window) = app.get_webview_window("main") else {
        log_line(&format!("could not navigate: no main window for {url}"));
        return;
    };
    match url.parse() {
        Ok(target) => {
            if let Err(error) = window.navigate(target) {
                log_line(&format!("could not navigate to {url}: {error}"));
            }
        }
        Err(error) => log_line(&format!("invalid navigation target {url}: {error}")),
    }
}

/// Navigating from a worker goes through the main thread, where the webview
/// lives. The URL is already a data: URL or a localhost page.
fn navigate_on_main(app: &AppHandle, url: &str) {
    let target = app.clone();
    let url = url.to_string();
    if let Err(error) = app.clone().run_on_main_thread(move || navigate(&target, &url)) {
        log_line(&format!("could not reach the main thread: {error}"));
    }
}

/// Stops whatever is running and starts `project` on a worker, so a locked
/// screen or a pending file-permission prompt never freezes the window.
fn begin_start(app: &AppHandle, project: PathBuf) {
    let state = app.state::<ServerProcess>();
    let epoch = state.epoch.fetch_add(1, Ordering::SeqCst) + 1;
    // The opening card goes up before the old server is touched: stopping it
    // and waiting for its port happen on the worker, never on this thread.
    navigate(app, &opening_url(&project));

    let app = app.clone();
    thread::spawn(move || {
        let state = app.state::<ServerProcess>();
        let port = state.port;
        state.stop();
        let deadline = Instant::now() + Duration::from_secs(5);
        while reachable(port) {
            if state.stopped(epoch) {
                return;
            }
            if Instant::now() >= deadline {
                break;
            }
            sleep(Duration::from_millis(100));
        }
        if state.stopped(epoch) {
            return;
        }
        let project = fs::canonicalize(&project).unwrap_or(project);
        let result = start_for(&project, port, state.inner(), epoch);
        match result {
            Ok(child) => {
                let id = child.id();
                let mut slot = Some(child);
                if !state.stopped(epoch) {
                    let mut guard = state
                        .child
                        .lock()
                        .unwrap_or_else(|error| error.into_inner());
                    // A newer start may have bumped the epoch while this child
                    // was being born; never replace its server with this one.
                    if !state.stopped(epoch) {
                        if let Some(mut old) = guard.take() {
                            kill_tree(old.id());
                            let _ = old.kill();
                            let _ = old.wait();
                        }
                        *guard = slot.take();
                    }
                }
                clear_pending(state.inner(), epoch);
                if let Some(mut child) = slot {
                    kill_tree(child.id());
                    let _ = child.kill();
                    let _ = child.wait();
                    return;
                }
                // The handle is in the child slot now, so a quit can kill it;
                // the pending entry is only for the window before that.
                if state.stopped(epoch) {
                    let mut guard = state
                        .child
                        .lock()
                        .unwrap_or_else(|error| error.into_inner());
                    if guard.as_ref().map(|child| child.id()) == Some(id) {
                        if let Some(mut child) = guard.take() {
                            kill_tree(child.id());
                            let _ = child.kill();
                            let _ = child.wait();
                        }
                    }
                    return;
                }
                remember_project(&project);
                navigate_on_main(&app, &app_url(port));
            }
            Err(error) => {
                if !state.stopped(epoch) {
                    navigate_on_main(&app, &error_url(&error));
                }
            }
        }
    });
}

/// Switches the window to another project: the old server is stopped first so
/// the new one can bind the same port, keeping the page, API and proxy on one
/// origin.
fn open_project(app: &AppHandle) {
    let state = app.state::<ServerProcess>();
    let port = state.port;
    let owned = state
        .child
        .lock()
        .unwrap_or_else(|error| error.into_inner())
        .is_some()
        || state
            .pending
            .lock()
            .unwrap_or_else(|error| error.into_inner())
            .is_some();
    if !owned && reachable(port) {
        message(&format!(
            "A preview server that this app did not start is already running on \
             port {port}. Quit it, then open a project again."
        ));
        return;
    }
    if let Some(project) = pick_project() {
        begin_start(app, project);
    }
}

fn main() {
    let port = port();
    let project = initial_project();
    let builder = tauri::Builder::default()
        .manage(ServerProcess::new(port))
        .menu(|handle| {
            // Edit keeps the standard clipboard shortcuts that WKWebView text
            // fields rely on, but not Undo/Redo: Cmd+Z belongs to the app's
            // own op-log undo, not to the webview's text undo.
            let open = MenuItemBuilder::with_id(OPEN_PROJECT, "Open Project…")
                .accelerator("CmdOrCtrl+O")
                .build(handle)?;
            let app_menu = SubmenuBuilder::new(handle, "Rein")
                .about(None)
                .separator()
                .hide()
                .hide_others()
                .show_all()
                .separator()
                .quit()
                .build()?;
            let file_menu = SubmenuBuilder::new(handle, "File")
                .item(&open)
                .separator()
                .close_window()
                .build()?;
            let edit_menu = SubmenuBuilder::new(handle, "Edit")
                .cut()
                .copy()
                .paste()
                .select_all()
                .build()?;
            let window_menu = SubmenuBuilder::new(handle, "Window")
                .minimize()
                .maximize()
                .build()?;
            MenuBuilder::new(handle)
                .items(&[&app_menu, &file_menu, &edit_menu, &window_menu])
                .build()
        })
        .on_menu_event(|app, event| {
            if event.id() == OPEN_PROJECT {
                open_project(app);
            }
        })
        .setup(move |app| {
            let already = reachable(port);
            let url = if already {
                app_url(port)
            } else if let Some(project) = &project {
                opening_url(project)
            } else {
                no_project_url(port)
            };
            let target = url.parse().expect("valid shell url");
            let mut window = tauri::WebviewWindowBuilder::new(
                app,
                "main",
                tauri::WebviewUrl::External(target),
            )
            .title("rein")
            .inner_size(1440.0, 900.0)
            .min_inner_size(1080.0, 680.0)
            .initialization_script(
                "window.addEventListener('DOMContentLoaded', () => { \
                 document.documentElement.dataset.shell = 'tauri'; });",
            );
            #[cfg(target_os = "macos")]
            {
                window = window
                    .title_bar_style(tauri::TitleBarStyle::Overlay)
                    .hidden_title(true);
            }
            window.build()?;
            if !already {
                if let Some(project) = project {
                    begin_start(&app.handle().clone(), project);
                }
            }
            Ok(())
        });

    let app = builder.build(tauri::generate_context!()).expect("error while building rein");
    app.run(|handle, event| match event {
        RunEvent::Exit => {
            if let Some(state) = handle.try_state::<ServerProcess>() {
                state.quitting.store(true, Ordering::SeqCst);
                state.stop();
            }
        }
        // One window, one project: closing it quits the app and stops the
        // server instead of leaving an invisible process in the Dock.
        RunEvent::WindowEvent {
            label,
            event: tauri::WindowEvent::CloseRequested { .. },
            ..
        } if label == "main" => handle.exit(0),
        _ => {}
    });
}
