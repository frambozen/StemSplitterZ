//! StemSplitterZ for Windows (and any desktop Tauri runs on): the window is web pages in src/, the splitting
//! is the Python helper the Mac app uses (helper.rs), and the sound is the Mac app's C engine (engine.rs).
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod check;
mod engine;
mod helper;
mod log;

use std::sync::Arc;
use tauri::menu::{Menu, MenuItemBuilder, PredefinedMenuItem, Submenu, SubmenuBuilder};
use tauri::{AppHandle, Emitter, Runtime};

/// The menus, in the app's language: File (Open Song…), and Language; on a Mac also its app and Edit menus,
/// without which copy and paste in a text field would have no keys.
fn menu<R: Runtime>(app: &AppHandle<R>, lang: &str) -> tauri::Result<Menu<R>> {
    let id = lang == "id";
    let open = MenuItemBuilder::with_id("open", if id { "Buka lagu…" } else { "Open Song…" })
        .accelerator("CmdOrCtrl+O")
        .build(app)?;
    let file = SubmenuBuilder::new(app, if id { "Berkas" } else { "File" })
        .item(&open)
        .separator()
        .item(&PredefinedMenuItem::quit(app, Some(if id { "Keluar" } else { "Exit" }))?)
        .build()?;
    let language = SubmenuBuilder::new(app, if id { "Bahasa" } else { "Language" })
        .item(&MenuItemBuilder::with_id("lang-id", "Bahasa Indonesia").build(app)?)
        .item(&MenuItemBuilder::with_id("lang-en", "English").build(app)?)
        .build()?;
    let mut all: Vec<Submenu<R>> = Vec::new();
    if cfg!(target_os = "macos") {
        all.push(SubmenuBuilder::new(app, "StemSplitterZ").quit().build()?);
    }
    all.push(file);
    if cfg!(target_os = "macos") {
        all.push(SubmenuBuilder::new(app, "Edit").undo().redo().separator().cut().copy().paste().select_all().build()?);
    }
    all.push(language);
    let refs: Vec<&dyn tauri::menu::IsMenuItem<R>> = all.iter().map(|m| m as &dyn tauri::menu::IsMenuItem<R>).collect();
    Menu::with_items(app, &refs)
}

/// The menus again, in the language the page has switched to.
#[tauri::command]
fn menu_language(app: AppHandle, lang: String) -> Result<(), String> {
    app.set_menu(menu(&app, &lang).map_err(|e| e.to_string())?).map(|_| ()).map_err(|e| e.to_string())
}

/// A crash is written to the log the helper uses, and in the window app on Windows also said in a message box: it
/// has no console, so it would otherwise just close without a word. Not with --check, which nobody may be there to
/// click away (a build machine).
#[cfg_attr(not(windows), allow(unused_variables))]
fn report_crashes(boxed: bool) {
    std::panic::set_hook(Box::new(move |info| {
        let text = format!("StemSplitterZ stopped: {info}");
        log::write("ERROR", &format!("{text}\n{}", std::backtrace::Backtrace::force_capture()));
        eprintln!("{text}");
        #[cfg(windows)]
        if boxed {
            #[link(name = "user32")]
            extern "system" {
                fn MessageBoxW(window: *mut std::ffi::c_void, text: *const u16, title: *const u16, kind: u32) -> i32;
            }
            let log = helper::support().join("StemSplitterZ.log");
            let wide = |s: &str| s.encode_utf16().chain([0]).collect::<Vec<u16>>();
            let shown = format!("{text}\n\nThis is also written in {}", log.display());
            unsafe { MessageBoxW(std::ptr::null_mut(), wide(&shown).as_ptr(), wide("StemSplitterZ").as_ptr(), 0x10) };
        }
    }));
}

fn main() {
    let mut args = std::env::args().skip(1);
    let checking = args.next().as_deref() == Some("--check");
    report_crashes(!checking);
    if checking {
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
    log::started();
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .setup(|app| {
            app.set_menu(menu(app.handle(), "en")?)?;
            // A menu choice goes to the page, which does what the Mac app's menu does.
            app.on_menu_event(|app, event| {
                let _ = app.emit("menu", event.id().0.as_str());
            });
            Ok(())
        })
        .manage(Arc::new(helper::Helper::start()))
        .manage(engine::Player::new())
        .invoke_handler(tauri::generate_handler![
            helper::ask,
            helper::helper_problem,
            helper::restart_helper,
            menu_language,
            log::log_problem,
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
        .unwrap_or_else(|problem| panic!("StemSplitterZ could not start: {problem}"));
}
