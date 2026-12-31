//! The Python helper, as the Mac app runs it (Helper.swift): `python -m stemsplitterz helper`, one JSON request
//! per line in, one reply per line out, matched by id (replies may come back in any order).
use serde_json::{json, Value};
use std::collections::HashMap;
use std::fs::OpenOptions;
use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{mpsc, Arc, Mutex};

type Waiting = Arc<Mutex<HashMap<u64, mpsc::Sender<Value>>>>;

pub struct Helper {
    input: Mutex<Option<ChildStdin>>,
    waiting: Waiting,
    next: AtomicU64,
    process: Mutex<Option<Child>>,
    /// Why there is no helper (no Python found, say): every request then fails with "helper".
    problem: Mutex<Option<String>>,
}

/// Where StemSplitterZ keeps its own files, as the helper's paths.py says.
pub fn support() -> PathBuf {
    if let Some(given) = std::env::var_os("SSZ_SUPPORT") {
        return given.into();
    }
    if cfg!(windows) {
        let local = std::env::var_os("LOCALAPPDATA").map(PathBuf::from).unwrap_or_default();
        local.join("StemSplitterZ")
    } else {
        let home = std::env::var_os("HOME").map(PathBuf::from).unwrap_or_default();
        home.join("Library/Application Support/StemSplitterZ")
    }
}

/// What the installer brought: its own Python with the splitting engine, and the helper (runtime/ beside the app
/// on Windows; in its Resources in a Mac app).
fn bundled() -> Option<PathBuf> {
    let exe = std::env::current_exe().ok()?;
    let here = exe.parent()?;
    [here.join("runtime"), here.join("../Resources/runtime")].into_iter().find(|dir| dir.is_dir())
}

/// The Python that runs the helper: SSZ_PYTHON, the app's own, or install.sh's (on Windows, a venv in the same place).
fn python() -> Result<PathBuf, String> {
    if let Some(given) = std::env::var_os("SSZ_PYTHON") {
        return Ok(given.into());
    }
    if let Some(runtime) = bundled() {
        let own = if cfg!(windows) { runtime.join("python").join("python.exe") } else { runtime.join("python/bin/python3") };
        if own.is_file() {
            return Ok(own);
        }
    }
    let venv = support().join("venv");
    let found = if cfg!(windows) { venv.join("Scripts").join("python.exe") } else { venv.join("bin").join("python") };
    if found.is_file() {
        Ok(found)
    } else {
        Err(format!("no Python for the splitting engine at {} (set SSZ_PYTHON)", found.display()))
    }
}

/// The helper's source: SSZ_HELPER, the app's own, or the helper folder of the repository this was built from.
fn source() -> PathBuf {
    if let Some(given) = std::env::var_os("SSZ_HELPER") {
        return given.into();
    }
    bundled()
        .map(|runtime| runtime.join("helper"))
        .filter(|helper| helper.join("stemsplitterz").is_dir())
        .unwrap_or_else(|| PathBuf::from(concat!(env!("CARGO_MANIFEST_DIR"), "/../../helper")))
}

impl Helper {
    pub fn start() -> Helper {
        let helper = Helper { input: Mutex::new(None), waiting: Waiting::default(), next: AtomicU64::new(1),
                              process: Mutex::new(None), problem: Mutex::new(None) };
        helper.connect();
        helper
    }

    /// Starts the helper, or notes why it could not start.
    fn connect(&self) {
        match self.spawn() {
            Ok((input, process)) => {
                *self.input.lock().unwrap() = Some(input);
                *self.process.lock().unwrap() = Some(process);
                *self.problem.lock().unwrap() = None;
            }
            Err(problem) => {
                eprintln!("StemSplitterZ: {problem}");
                crate::log::write("ERROR", &format!("the helper did not start: {problem}"));
                *self.problem.lock().unwrap() = Some(problem);
            }
        }
    }

    /// The helper stopped and started again: after PyTorch's CUDA build arrived, which only a new one takes in.
    /// Requests still waiting on the old one hear "helper".
    pub fn restart(&self) {
        *self.input.lock().unwrap() = None; // the old one reads to the end of its input, and stops
        if let Some(mut old) = self.process.lock().unwrap().take() {
            let _ = old.kill();
            let _ = old.wait();
        }
        self.waiting.lock().unwrap().clear();
        self.connect();
    }

    fn spawn(&self) -> Result<(ChildStdin, Child), String> {
        let (python, source) = (python()?, source());
        std::fs::create_dir_all(support()).map_err(|e| e.to_string())?;
        // What the helper says about itself goes to a log, as on the Mac (~/Library/Logs/StemSplitterZ.log).
        let log = OpenOptions::new().create(true).append(true).open(support().join("StemSplitterZ.log"))
            .map_err(|e| e.to_string())?;
        let mut command = Command::new(&python);
        command.args(["-m", "stemsplitterz", "helper"])
            .current_dir(&source)
            .env("PYTHONPATH", &source)
            .env("PYTHONUTF8", "1")
            .env("PYTHONDONTWRITEBYTECODE", "1")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::from(log));
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            command.creation_flags(0x0800_0000); // CREATE_NO_WINDOW: no console window for it
        }
        let mut process = command.spawn().map_err(|e| format!("{}: {e}", python.display()))?;
        let output = process.stdout.take().ok_or("no output from the helper")?;
        let input = process.stdin.take().ok_or("no input to the helper")?;
        let replies = self.waiting.clone();
        std::thread::spawn(move || {
            for line in BufReader::new(output).lines().map_while(Result::ok) {
                let Ok(reply) = serde_json::from_str::<Value>(&line) else { continue };
                let Some(id) = reply["id"].as_u64() else { continue };
                if let Some(answer) = replies.lock().unwrap().remove(&id) {
                    let _ = answer.send(reply);
                }
            }
            replies.lock().unwrap().clear(); // the helper stopped: everyone still waiting hears "helper"
            crate::log::write("WARNING", "the helper stopped (on purpose after a GPU download; otherwise see its lines above)");
        });
        Ok((input, process))
    }

    /// One request, and its reply's result; an error is the helper's code ("format", "not_found", ...).
    pub fn request(&self, method: &str, params: Value) -> Result<Value, String> {
        if self.problem.lock().unwrap().is_some() {
            return Err("helper".into());
        }
        let id = self.next.fetch_add(1, Ordering::Relaxed);
        let (answer, reply) = mpsc::channel();
        self.waiting.lock().unwrap().insert(id, answer);
        let line = json!({"id": id, "method": method, "params": params}).to_string() + "\n";
        let sent = match self.input.lock().unwrap().as_mut() {
            Some(pipe) => pipe.write_all(line.as_bytes()).and_then(|_| pipe.flush()).is_ok(),
            None => false,
        };
        if !sent {
            self.waiting.lock().unwrap().remove(&id);
            crate::log::write("WARNING", &format!("{method}: the helper is not there to ask"));
            return Err("helper".into());
        }
        let reply = reply.recv().map_err(|_| {
            crate::log::write("WARNING", &format!("{method}: the helper stopped before it answered"));
            "helper".to_string()
        })?;
        match reply.get("error") {
            Some(code) if !code.is_null() => {
                let code = code.as_str().unwrap_or("internal");
                crate::log::write("WARNING", &format!("{method}: {code}"));
                Err(code.into())
            }
            _ => Ok(reply["result"].clone()),
        }
    }
}

/// A cue's recorded voice, as the page recorded it (a WAV), kept in a file for the helper to take in.
#[tauri::command]
pub fn save_take(wav: Vec<u8>) -> Result<String, String> {
    if wav.len() < 44 || &wav[..4] != b"RIFF" || &wav[8..12] != b"WAVE" {
        return Err("not a WAV".into());
    }
    let path = std::env::temp_dir().join(format!("ssz-take-{}.wav", std::process::id() as u64 * 1_000_003
        + std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_millis() as u64).unwrap_or(0)));
    std::fs::write(&path, wav).map_err(|e| e.to_string())?;
    Ok(path.to_string_lossy().into_owned())
}

/// A cue's voice, to hear it once: WAV files only.
#[tauri::command]
pub fn voice_bytes(path: String) -> Result<Vec<u8>, String> {
    if !path.to_lowercase().ends_with(".wav") {
        return Err("not a WAV".into());
    }
    std::fs::read(&path).map_err(|e| e.to_string())
}

/// The song's folder in Explorer (Windows) or Finder (macOS).
#[tauri::command]
pub fn show_folder(path: String) -> Result<(), String> {
    if !std::path::Path::new(&path).is_dir() {
        return Err("not_found".into());
    }
    let opener = if cfg!(windows) { "explorer" } else if cfg!(target_os = "macos") { "open" } else { "xdg-open" };
    Command::new(opener).arg(&path).spawn().map(|_| ()).map_err(|e| e.to_string())
}

/// A file, selected, in Explorer (Windows) or Finder (macOS): a tone clip, to drag onto TONE3000's search.
#[tauri::command]
pub fn reveal_file(path: String) -> Result<(), String> {
    if !std::path::Path::new(&path).is_file() {
        return Err("not_found".into());
    }
    let mut command = if cfg!(windows) {
        let mut c = Command::new("explorer");
        c.arg(format!("/select,{path}"));
        c
    } else if cfg!(target_os = "macos") {
        let mut c = Command::new("open");
        c.args(["-R", &path]);
        c
    } else {
        let mut c = Command::new("xdg-open");
        c.arg(std::path::Path::new(&path).parent().unwrap_or(std::path::Path::new(".")));
        c
    };
    command.spawn().map(|_| ()).map_err(|e| e.to_string())
}

/// A new folder among the temporary files, for one tone clip (a clip moved by less than a second has the same name).
#[tauri::command]
pub fn clip_folder() -> Result<String, String> {
    let stamp = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    let folder = std::env::temp_dir().join("StemSplitterZ clips").join(format!("{stamp}"));
    std::fs::create_dir_all(&folder).map_err(|e| e.to_string())?;
    Ok(folder.to_string_lossy().into_owned())
}

/// A song's tabs on Songsterr or Ultimate Guitar, in a window of their own (no other sites; the page gets no way
/// into the app).
#[tauri::command]
pub fn open_web(app: tauri::AppHandle, url: String, title: String) -> Result<(), String> {
    let allowed = ["https://www.songsterr.com/", "https://www.ultimate-guitar.com/"];
    if !allowed.iter().any(|site| url.starts_with(site)) {
        return Err("not allowed".into());
    }
    let address = url.parse().map_err(|e: url::ParseError| e.to_string())?;
    let label = format!("web{}", std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_millis()).unwrap_or(0));
    tauri::WebviewWindowBuilder::new(&app, label, tauri::WebviewUrl::External(address))
        .title(title)
        .inner_size(1100.0, 800.0)
        .build()
        .map(|_| ())
        .map_err(|e| e.to_string())
}

/// Why the helper did not start (no Python found, say), for the page to say so; None when it is running.
#[tauri::command]
pub fn helper_problem(helper: tauri::State<'_, Arc<Helper>>) -> Option<String> {
    helper.problem.lock().unwrap().clone()
}

/// Starts the helper again, off the main thread.
#[tauri::command]
pub async fn restart_helper(helper: tauri::State<'_, Arc<Helper>>) -> Result<(), String> {
    let helper = Arc::clone(&helper);
    tauri::async_runtime::spawn_blocking(move || helper.restart()).await.map_err(|e| e.to_string())
}

/// The page's way to the helper: `ask(method, params)`, waited for off the main thread.
#[tauri::command]
pub async fn ask(helper: tauri::State<'_, Arc<Helper>>, method: String, params: Option<Value>) -> Result<Value, String> {
    let helper = Arc::clone(&helper);
    tauri::async_runtime::spawn_blocking(move || helper.request(&method, params.unwrap_or_else(|| json!({}))))
        .await
        .map_err(|e| e.to_string())?
}
