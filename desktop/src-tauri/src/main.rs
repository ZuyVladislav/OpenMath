#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};
use tauri::Manager;

#[cfg(target_os = "windows")]
use std::os::windows::process::CommandExt;

struct BackendChild(Mutex<Option<Child>>);

fn backend_ready() -> bool {
    let addr: SocketAddr = "127.0.0.1:8000".parse().unwrap();
    TcpStream::connect_timeout(&addr, Duration::from_millis(120)).is_ok()
}

fn candidate_binaries() -> Vec<(String, Vec<String>)> {
    let mut list: Vec<(String, Vec<String>)> = Vec::new();
    let serve_args = vec![
        "serve".to_string(),
        "--host".to_string(),
        "127.0.0.1".to_string(),
        "--port".to_string(),
        "8000".to_string(),
    ];

    // Check nearby .venv installations first (development & portable bundles)
    let mut roots: Vec<PathBuf> = Vec::new();
    if let Ok(cwd) = std::env::current_dir() {
        roots.push(cwd.clone());
        if let Some(p) = cwd.parent() {
            roots.push(p.to_path_buf());
            if let Some(gp) = p.parent() {
                roots.push(gp.to_path_buf());
            }
        }
    }
    // 1. Prefer bundled standalone sidecar next to the desktop executable (zero Python required)
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            for rel in [
                PathBuf::from("openmath-backend.exe"),
                PathBuf::from("openmath-backend").join("openmath-backend.exe"),
                PathBuf::from("openmath-backend"),
            ] {
                let candidate = dir.join(rel);
                if candidate.exists() {
                    list.push((candidate.to_string_lossy().to_string(), serve_args.clone()));
                }
            }
            roots.push(dir.to_path_buf());
        }
    }

    for root in roots {
        let win_cli = root.join(".venv").join("Scripts").join("openmath.exe");
        if win_cli.exists() {
            list.push((win_cli.to_string_lossy().to_string(), serve_args.clone()));
        }
        let unix_cli = root.join(".venv").join("bin").join("openmath");
        if unix_cli.exists() {
            list.push((unix_cli.to_string_lossy().to_string(), serve_args.clone()));
        }
    }

    list.push(("openmath".to_string(), serve_args));
    let mod_args = vec![
        "-m".to_string(),
        "openmath.cli".to_string(),
        "serve".to_string(),
        "--host".to_string(),
        "127.0.0.1".to_string(),
        "--port".to_string(),
        "8000".to_string(),
    ];
    list.push(("python".to_string(), mod_args.clone()));
    list.push(("python3".to_string(), mod_args));
    list
}

fn spawn_openmath_backend(initial_file: Option<&str>) -> Option<Child> {
    if backend_ready() {
        return None;
    }

    for (bin, args) in candidate_binaries() {
        let mut cmd = Command::new(&bin);
        cmd.args(&args)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        if let Some(fpath) = initial_file {
            cmd.env("OPENMATH_INITIAL_FILE", fpath);
        }

        #[cfg(target_os = "windows")]
        {
            const CREATE_NO_WINDOW: u32 = 0x08000000;
            cmd.creation_flags(CREATE_NO_WINDOW);
        }

        if let Ok(child) = cmd.spawn() {
            let deadline = Instant::now() + Duration::from_secs(4);
            while Instant::now() < deadline {
                if backend_ready() {
                    break;
                }
                std::thread::sleep(Duration::from_millis(100));
            }
            return Some(child);
        }
    }
    None
}

fn main() {
    let initial_file = std::env::args()
        .skip(1)
        .find(|arg| {
            let low = arg.to_lowercase();
            (low.ends_with(".mcdx") || low.ends_with(".omath.json") || low.ends_with(".json"))
                && std::path::Path::new(arg).is_file()
        });
    let child = spawn_openmath_backend(initial_file.as_deref());

    tauri::Builder::default()
        .manage(BackendChild(Mutex::new(child)))
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::Destroyed = event {
                let state = window.state::<BackendChild>();
                if let Ok(mut guard) = state.0.lock() {
                    if let Some(mut proc) = guard.take() {
                        let _ = proc.kill();
                    }
                };
            }
        })
        .run(tauri::generate_context!())
        .expect("error while running OpenMath desktop application");
}
