mod engine;

use engine::{EngineManager, EngineSnapshot};
use tauri::{Manager, RunEvent};

/// Current engine connection details for the UI (URL, token, media token) or why it isn't available.
#[tauri::command]
fn engine_info(state: tauri::State<'_, EngineManager>) -> EngineSnapshot {
    state.snapshot()
}

/// Stop and start the engine again (used by the "Try again" action after a failure).
#[tauri::command]
fn engine_restart(app: tauri::AppHandle, state: tauri::State<'_, EngineManager>) {
    state.start(app);
}

/// Open at about 90 % of the screen's free area (never larger than it), so small or scaled displays fit.
fn fit_window_to_screen(app: &tauri::App) {
    let Some(w) = app.get_webview_window("main") else { return };
    let Ok(Some(mon)) = w.current_monitor() else { return };
    let sf = mon.scale_factor();
    let area = mon.work_area();
    let (aw, ah) = (area.size.width as f64 / sf, area.size.height as f64 / sf);
    let tw = (aw * 0.92).clamp(1100.0_f64.min(aw), 1680.0);
    let th = (ah * 0.92).clamp(700.0_f64.min(ah), 1050.0);
    let _ = w.set_size(tauri::LogicalSize::new(tw, th));
    let _ = w.center();
}

pub fn run() {
    let manager = EngineManager::new();
    let app = tauri::Builder::default()
        // A second launch brings the open Wumin forward instead of starting another engine.
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            if let Some(w) = app.get_webview_window("main") {
                let _ = w.unminimize();
                let _ = w.show();
                let _ = w.set_focus();
            }
        }))
        .manage(manager.clone())
        .invoke_handler(tauri::generate_handler![engine_info, engine_restart])
        .setup(|app| {
            fit_window_to_screen(app);
            // The window is already on screen; the engine starts behind it.
            let m = app.state::<EngineManager>().inner().clone();
            m.start(app.handle().clone());
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building Wumin");

    app.run(move |_app, event| {
        if let RunEvent::Exit = event {
            manager.stop_blocking();
        }
    });
}
