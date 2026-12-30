//! StemSplitterZ for Windows (and any desktop Tauri runs on): the window is web pages in src/, the splitting
//! is the Python helper the Mac app uses (helper.rs), and the sound is the Mac app's C engine (engine.rs).
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod check;
mod engine;
mod helper;

use std::sync::Arc;

fn main() {
    let mut args = std::env::args().skip(1);
    if args.next().as_deref() == Some("--check") {
        #[cfg(windows)]
        {
            // A Windows app has no console of its own: what the check says goes to the one it was started from.
            extern "system" {
                fn AttachConsole(process: u32) -> i32;
            }
            unsafe { AttachConsole(u32::MAX) }; // ATTACH_PARENT_PROCESS
        }
        if let Err(problem) = check::run(args.next()) {
            eprintln!("check failed: {problem}");
            std::process::exit(1);
        }
        return;
    }
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(Arc::new(helper::Helper::start()))
        .manage(engine::Player::new())
        .invoke_handler(tauri::generate_handler![
            helper::ask,
            helper::save_take,
            helper::voice_bytes,
            helper::show_folder,
            helper::reveal_file,
            helper::clip_folder,
            helper::open_web,
            engine::load,
            engine::play,
            engine::pause,
            engine::seek,
            engine::status,
            engine::ready,
            engine::mix,
            engine::devices,
            engine::open_device,
            engine::route,
            engine::test_output,
            engine::device_changes,
        ])
        .run(tauri::generate_context!())
        .expect("StemSplitterZ could not start");
}
