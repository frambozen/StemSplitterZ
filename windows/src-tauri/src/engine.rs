//! The playback engine, the Mac app's C (Sources/CStemSplitterZAudio, built by build.rs), as Player.swift uses it.
use serde::{Deserialize, Serialize};
use std::ffi::{c_char, c_void, CStr, CString};
use std::sync::Mutex;
use tauri::State;

extern "C" {
    fn ssz_create() -> *mut c_void;
    fn ssz_song_new(speed_percent: i32) -> *mut c_void;
    fn ssz_song_free(song: *mut c_void);
    fn ssz_song_stem(song: *mut c_void, index: i32, path: *const c_char) -> i32;
    fn ssz_song_beats(song: *mut c_void, beats: *const f64, count: i32, downbeat: i32, per_bar: i32);
    fn ssz_song_family(song: *mut c_void, family: i32);
    fn ssz_song_cue(song: *mut c_void, time: f64, spoken_wav: *const c_char) -> i32;
    fn ssz_song_loop(song: *mut c_void, start: f64, end: f64);
    fn ssz_use_song(engine: *mut c_void, song: *mut c_void);
    fn ssz_play(engine: *mut c_void, count_in: i32);
    fn ssz_pause(engine: *mut c_void);
    fn ssz_seek(engine: *mut c_void, time: f64);
    fn ssz_is_playing(engine: *mut c_void) -> i32;
    fn ssz_position(engine: *mut c_void) -> f64;
    fn ssz_count(engine: *mut c_void) -> i32;
    fn ssz_is_waiting(engine: *mut c_void) -> i32;
    fn ssz_set_ready(engine: *mut c_void, cells: *const u8, count: i32, cell_seconds: f64);
    fn ssz_set_level(engine: *mut c_void, source: i32, level: f32);
    fn ssz_set_on(engine: *mut c_void, source: i32, on: i32);
    fn ssz_set_route(engine: *mut c_void, source: i32, left: i32, right: i32);
    fn ssz_test_output(engine: *mut c_void, output: i32);
    fn ssz_device_changes() -> i32;
    fn ssz_devices_refresh() -> i32;
    fn ssz_device_name(index: i32) -> *const c_char;
    fn ssz_device_uid(index: i32) -> *const c_char;
    fn ssz_device_outputs(index: i32) -> i32;
    fn ssz_device_is_default(index: i32) -> i32;
    fn ssz_open(engine: *mut c_void, uid: *const c_char) -> i32;
    fn ssz_open_outputs(engine: *mut c_void) -> i32;
}

struct Engine(*mut c_void);
// The engine is made for this: its functions are called from any one thread at a time, the audio from its own.
unsafe impl Send for Engine {}

pub struct Player(Mutex<Engine>);

impl Player {
    /// The engine, playing through the system's default output (if there is one).
    pub fn new() -> Player {
        // On a thread of its own: opening the device sets up COM for many threads (WASAPI) on the thread it
        // runs on, and the window needs the main thread's COM for one (OLE), or it stops before it opens. The
        // thread then stays, idle, so the COM it set up (and the device list made in it) lasts as long as the app.
        let (made, engine) = std::sync::mpsc::channel();
        std::thread::spawn(move || {
            let engine = unsafe { ssz_create() };
            let opened = unsafe { ssz_open(engine, c"".as_ptr()) };
            if opened != 0 {
                crate::log::write("WARNING", &format!("no sound out: the default output did not open ({opened})"));
            }
            let _ = made.send(Engine(engine));
            loop {
                std::thread::park();
            }
        });
        Player(Mutex::new(engine.recv().expect("the playback engine could not start")))
    }

    fn engine(&self) -> *mut c_void {
        self.0.lock().unwrap().0
    }
}

fn text(c: *const c_char) -> String {
    if c.is_null() { String::new() } else { unsafe { CStr::from_ptr(c) }.to_string_lossy().into_owned() }
}

/// A cue the engine announces a bar ahead: when, and the WAV that says it.
#[derive(Deserialize, Default)]
pub struct Cue {
    pub t: f64,
    pub voice: String,
}

/// A song for the engine: a WAV per stem in the engine's order ("" for one the song has not got), its beats,
/// its cues' voices, and the section looped (if one is).
#[tauri::command]
#[allow(clippy::too_many_arguments)]
pub fn load(player: State<Player>, files: Vec<String>, beats: Vec<f64>, downbeat: i32, per_bar: i32, speed: i32,
            family: i32, cues: Option<Vec<Cue>>, looped: Option<[f64; 2]>) -> Result<(), String> {
    player.load(&files, &beats, downbeat, per_bar, speed, family, &cues.unwrap_or_default(), looped)
}

impl Player {
    #[allow(clippy::too_many_arguments)]
    pub fn load(&self, files: &[String], beats: &[f64], downbeat: i32, per_bar: i32, speed: i32, family: i32,
                cues: &[Cue], looped: Option<[f64; 2]>) -> Result<(), String> {
    let engine = self.engine();
    unsafe {
        let song = ssz_song_new(speed);
        ssz_song_family(song, family);
        for (index, file) in files.iter().enumerate().filter(|(_, f)| !f.is_empty()) {
            let path = CString::new(file.as_str()).map_err(|e| e.to_string())?;
            if ssz_song_stem(song, index as i32, path.as_ptr()) != 0 {
                ssz_song_free(song);
                crate::log::write("WARNING", &format!("a stem the engine could not read: {file}"));
                return Err(format!("unreadable: {file}"));
            }
        }
        ssz_song_beats(song, beats.as_ptr(), beats.len() as i32, downbeat, per_bar.max(1));
        for cue in cues.iter().filter(|c| !c.voice.is_empty()) {
            let voice = CString::new(cue.voice.as_str()).map_err(|e| e.to_string())?;
            ssz_song_cue(song, cue.t, voice.as_ptr()); // a voice that cannot be read leaves that cue silent
        }
        if let Some([start, end]) = looped {
            ssz_song_loop(song, start, end);
        }
        ssz_use_song(engine, song);
    }
    Ok(())
    }

    pub fn play(&self) {
        unsafe { ssz_play(self.engine(), 0) }
    }

    pub fn status(&self) -> Status {
        let engine = self.engine();
        unsafe {
            Status { position: ssz_position(engine), playing: ssz_is_playing(engine) != 0,
                     waiting: ssz_is_waiting(engine) != 0, count: ssz_count(engine),
                     outputs: ssz_open_outputs(engine) }
        }
    }

    pub fn silence(&self) {
        for source in 0..10 {
            unsafe { ssz_set_level(self.engine(), source, 0.0) }
        }
    }
}

#[tauri::command]
pub fn play(player: State<Player>, count_in: bool) {
    unsafe { ssz_play(player.engine(), count_in as i32) }
}

#[tauri::command]
pub fn pause(player: State<Player>) {
    unsafe { ssz_pause(player.engine()) }
}

#[tauri::command]
pub fn seek(player: State<Player>, time: f64) {
    unsafe { ssz_seek(player.engine(), time) }
}

#[derive(Serialize, Debug)]
pub struct Status {
    pub position: f64,
    pub playing: bool,
    pub waiting: bool,
    pub count: i32,
    pub outputs: i32,
}

#[tauri::command]
pub fn status(player: State<Player>) -> Status {
    player.status()
}

/// For a song still being split: which cells of `cell` seconds are ready (none listed: all of it). The engine
/// fades out at the edge of what is ready, waits there, and goes on when more arrives.
#[tauri::command]
pub fn ready(player: State<Player>, cells: Vec<bool>, cell: f64) {
    let bytes: Vec<u8> = cells.iter().map(|&c| c as u8).collect();
    unsafe { ssz_set_ready(player.engine(), bytes.as_ptr(), bytes.len() as i32, cell) }
}

/// A source's volume and whether it is heard: stems 0-7, 8 the click, 9 the cues.
#[tauri::command]
pub fn mix(player: State<Player>, source: i32, level: f32, on: bool) {
    let engine = player.engine();
    unsafe {
        ssz_set_level(engine, source, level);
        ssz_set_on(engine, source, on as i32);
    }
}

/// A source's outputs, counted from 1: a left and right pair, or one output (right 0) for a mono sum.
#[tauri::command]
pub fn route(player: State<Player>, source: i32, left: i32, right: i32) {
    unsafe { ssz_set_route(player.engine(), source, left, right) }
}

/// Three clicks on one output, to find it on the mixing desk.
#[tauri::command]
pub fn test_output(player: State<Player>, output: i32) {
    unsafe { ssz_test_output(player.engine(), output) }
}

/// Goes up whenever a device comes or goes, or the default output changes.
#[tauri::command]
pub fn device_changes() -> i32 {
    unsafe { ssz_device_changes() }
}

#[derive(Serialize, Debug)]
pub struct Device {
    pub name: String,
    pub uid: String,
    pub outputs: i32,
    pub default: bool,
}

#[tauri::command]
pub fn devices() -> Vec<Device> {
    let count = unsafe { ssz_devices_refresh() };
    (0..count)
        .map(|i| unsafe {
            Device { name: text(ssz_device_name(i)), uid: text(ssz_device_uid(i)), outputs: ssz_device_outputs(i),
                     default: ssz_device_is_default(i) != 0 }
        })
        .collect()
}

/// Plays through the device with this uid ("" for the default); its number of outputs, or an error.
#[tauri::command]
pub fn open_device(player: State<Player>, uid: String) -> Result<i32, String> {
    let engine = player.engine();
    let uid = CString::new(uid).map_err(|e| e.to_string())?;
    match unsafe { ssz_open(engine, uid.as_ptr()) } {
        0 => Ok(unsafe { ssz_open_outputs(engine) }),
        error => {
            crate::log::write("WARNING", &format!("the output {uid:?} did not open ({error})"));
            Err(format!("the device did not open ({error})"))
        }
    }
}
