//! A native window around the rein editing surface.
//!
//! The Python server owns the project, the index, rendering and the op log.
//! This shell only starts it when `REIN_PROJECT` names a project, waits for the
//! port, and points a WKWebView at the React surface it serves. Loading the
//! server URL means the page, the API and the proxy all share an origin.

use std::net::{SocketAddr, TcpStream};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::thread::sleep;
use std::time::Duration;

use tauri::menu::{MenuBuilder, SubmenuBuilder};
use tauri::{Manager, RunEvent};

struct ServerProcess(Mutex<Option<Child>>);

fn port() -> u16 {
    std::env::var("REIN_PORT")
        .ok()
        .and_then(|value| value.parse().ok())
        .unwrap_or(8765)
}

fn reachable(port: u16) -> bool {
    TcpStream::connect_timeout(
        &SocketAddr::from(([127, 0, 0, 1], port)),
        Duration::from_millis(200),
    )
    .is_ok()
}

fn start_server(port: u16) -> Option<Child> {
    if reachable(port) {
        return None;
    }
    let project = std::env::var("REIN_PROJECT").ok()?;
    let bin = std::env::var("REIN_BIN").unwrap_or_else(|_| "rein".to_string());
    let child = Command::new(bin)
        .arg("preview")
        .arg(project)
        .arg("--port")
        .arg(port.to_string())
        .arg("--no-browser")
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .ok()?;
    for _ in 0..150 {
        if reachable(port) {
            break;
        }
        sleep(Duration::from_millis(200));
    }
    Some(child)
}

fn shell_page(port: u16) -> String {
    format!(
        "<!doctype html><html><head><meta charset='utf-8'><title>rein</title>\
<style>body{{margin:0;min-height:100vh;display:grid;place-items:center;\
background:#0a0a0b;color:#ececee;font:13px/1.6 -apple-system,BlinkMacSystemFont,sans-serif}}\
.card{{max-width:460px;padding:30px 34px;border:1px solid rgba(255,255,255,.08);\
border-radius:14px;background:#0f0f11}}h1{{font-size:14px;font-weight:500;margin:0 0 10px}}\
p{{color:#a2a2a8;margin:0 0 12px}}code{{display:block;padding:9px 11px;border-radius:7px;\
background:rgba(255,255,255,.04);color:#e2d6bd;font:11px/1.5 ui-monospace,Menlo,monospace}}\
</style></head><body><div class='card'><h1>rein is not running</h1>\
<p>This window is the native shell. The editor is served by the local preview server.</p>\
<code>rein preview project.json --app</code>\
<p>Then reopen this window. To let the shell start the server itself, launch the executable with the project in its environment:</p>\
<code>REIN_PROJECT=project.json Rein.app/Contents/MacOS/rein-app</code>\
<p style='color:#6b6b73'>Expected port {port}.</p></div></body></html>"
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

fn main() {
    let port = port();
    let child = start_server(port);
    let url = if reachable(port) {
        format!("http://127.0.0.1:{port}/app/")
    } else {
        data_url(&shell_page(port))
    };

    let builder = tauri::Builder::default()
        .manage(ServerProcess(Mutex::new(child)))
        .menu(|handle| {
            // No Edit menu: Cmd+Z belongs to the app's own op-log undo, not to
            // the webview's text undo.
            let app_menu = SubmenuBuilder::new(handle, "Rein")
                .about(None)
                .separator()
                .hide()
                .hide_others()
                .show_all()
                .separator()
                .quit()
                .build()?;
            let window_menu = SubmenuBuilder::new(handle, "Window")
                .minimize()
                .maximize()
                .separator()
                .close_window()
                .build()?;
            MenuBuilder::new(handle)
                .items(&[&app_menu, &window_menu])
                .build()
        })
        .setup(move |app| {
            let target = url.parse().expect("valid preview url");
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
            Ok(())
        });

    let app = builder.build(tauri::generate_context!()).expect("error while building rein");
    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            if let Some(state) = handle.try_state::<ServerProcess>() {
                if let Ok(mut guard) = state.0.lock() {
                    if let Some(mut child) = guard.take() {
                        let _ = child.kill();
                    }
                }
            }
        }
    });
}
