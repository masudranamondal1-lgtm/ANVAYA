//! The window. It starts ANVAYA's own service (Python), waits for its address, and shows it.
//! The service ends when this program does, because we hold its standard input open.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::fs::{self, File};
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;

use tauri::webview::NewWindowResponse;
use tauri::{AppHandle, Manager, Url, WebviewUrl, WebviewWindow, WebviewWindowBuilder};
use tauri_plugin_opener::OpenerExt;

struct Service(Mutex<Option<Child>>);

/// Python and ANVAYA's files: beside the program when installed, the repository while developing.
fn core(app: &AppHandle) -> Result<(PathBuf, PathBuf), String> {
    if cfg!(debug_assertions) {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
        return Ok((std::env::var_os("ANVAYA_PYTHON").unwrap_or("python".into()).into(), root));
    }
    let dir = app.path().resource_dir().map_err(|e| e.to_string())?.join("core");
    // Python cannot import from Windows' long form of a path, \\?\C:\...
    let dir = PathBuf::from(dir.to_string_lossy().trim_start_matches(r"\\?\"));
    let python = dir.join(if cfg!(windows) { "python/python.exe" } else { "python/bin/python3" });
    Ok((python, dir.join("app")))
}

fn launch(app: &AppHandle, data: &Path) -> Result<Child, String> {
    let (python, root) = core(app)?;
    fs::create_dir_all(data).map_err(|e| format!("{}: {e}", data.display()))?;
    let log = File::create(data.join("anvaya_start.log")).map_err(|e| e.to_string())?;
    let mut c = Command::new(&python);
    c.args(["-m", "service", "--with-parent", "--data"]).arg(data).current_dir(&root);
    c.env_remove("PYTHONPATH").env_remove("PYTHONHOME").env("PYTHONNOUSERSITE", "1").env("PYTHONUTF8", "1");
    if !cfg!(debug_assertions) {
        c.env("PYTHONDONTWRITEBYTECODE", "1"); // everything is compiled already; leave nothing behind for the uninstaller
    }
    c.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(log);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        c.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    c.spawn().map_err(|e| format!("{}: {e}", python.display()))
}

/// Shows a message on the opening page.
fn tell(window: &WebviewWindow, home: &Url, message: &str) {
    let mut url = home.clone();
    url.set_fragment(Some(message));
    let _ = window.navigate(url);
}

fn run_service(app: AppHandle, window: WebviewWindow, home: Url) {
    let data = match app.path().app_local_data_dir() {
        Ok(d) => d.join("data"),
        Err(e) => return tell(&window, &home, &e.to_string()),
    };
    let mut child = match launch(&app, &data) {
        Ok(c) => c,
        Err(e) => return tell(&window, &home, &e),
    };
    let out = child.stdout.take().expect("stdout is piped");
    *app.state::<Service>().0.lock().unwrap() = Some(child);
    let mut said = None;
    for line in BufReader::new(out).lines().map_while(Result::ok) {
        if let Some(address) = line.strip_prefix("ANVAYA_READY ") {
            if let Ok(url) = address.trim().parse() {
                let _ = window.navigate(url);
            }
        } else if let Some(why) = line.strip_prefix("ANVAYA_FAILED ") {
            said = Some(why.to_owned());
        }
    }
    // Its output has ended, so it has stopped. That only happens here if something is wrong.
    tell(&window, &home, &said.unwrap_or_else(|| format!("See anvaya.log and anvaya_start.log in {}", data.display())));
}

fn ours(url: &Url) -> bool {
    !matches!(url.scheme(), "http" | "https" | "mailto") || matches!(url.host_str(), Some("127.0.0.1" | "localhost" | "tauri.localhost"))
}

fn main() {
    tauri::Builder::default()
        // A second start would open the same database twice: show the window that is there.
        .plugin(tauri_plugin_single_instance::init(|app, _, _| {
            if let Some(w) = app.get_webview_window("main") {
                let _ = w.unminimize();
                let _ = w.set_focus();
            }
        }))
        .plugin(tauri_plugin_opener::init())
        .manage(Service(Mutex::new(None)))
        .setup(|app| {
            let (a, b) = (app.handle().clone(), app.handle().clone());
            let window = WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into()))
                .title("ANVAYA | অন্বয়")
                .inner_size(1320.0, 860.0)
                .min_inner_size(900.0, 600.0)
                .center()
                .disable_drag_drop_handler() // the page itself takes dropped files
                .zoom_hotkeys_enabled(true)
                // Links to the web open in the person's browser, never in this window.
                .on_navigation(move |url| {
                    let stay = ours(url);
                    if !stay {
                        let _ = a.opener().open_url(url.as_str(), None::<&str>);
                    }
                    stay
                })
                .on_new_window(move |url, _| {
                    let _ = b.opener().open_url(url.as_str(), None::<&str>);
                    NewWindowResponse::Deny
                })
                .build()?;
            let (handle, home) = (app.handle().clone(), window.url()?);
            std::thread::spawn(move || run_service(handle, window, home));
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("the window could not be opened")
        .run(|app, event| {
            if let tauri::RunEvent::Exit = event {
                if let Some(mut child) = app.state::<Service>().0.lock().unwrap().take() {
                    drop(child.stdin.take()); // tells the service to stop
                    for _ in 0..50 {
                        if !matches!(child.try_wait(), Ok(None)) {
                            return;
                        }
                        std::thread::sleep(std::time::Duration::from_millis(100));
                    }
                    let _ = child.kill();
                }
            }
        });
}
