#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::process::{Child, Command};
use std::sync::Mutex;
use tauri::Manager;

struct BackendChild(Mutex<Option<Child>>);

fn spawn_openmath_backend() -> Option<Child> {
    let candidates = [
        ("openmath", vec!["serve", "--host", "127.0.0.1", "--port", "8000"]),
        ("python", vec!["-m", "openmath.cli", "serve", "--host", "127.0.0.1", "--port", "8000"]),
        ("python3", vec!["-m", "openmath.cli", "serve", "--host", "127.0.0.1", "--port", "8000"]),
    ];
    for (bin, args) in candidates {
        if let Ok(child) = Command::new(bin).args(&args).spawn() {
            return Some(child);
        }
    }
    None
}

fn main() {
    let child = spawn_openmath_backend();

    tauri::Builder::default()
        .manage(BackendChild(Mutex::new(child)))
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::Destroyed = event {
                let state = window.state::<BackendChild>();
                if let Ok(mut guard) = state.0.lock() {
                    if let Some(mut proc) = guard.take() {
                        let _ = proc.kill();
                    }
                }
            }
        })
        .run(tauri::generate_context!())
        .expect("error while running OpenMath desktop application");
}
