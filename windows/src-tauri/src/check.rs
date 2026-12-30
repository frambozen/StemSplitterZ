//! `stemsplitterz --check [song file]`: what the window does, without the window, for a build machine (or anyone)
//! to see the parts work together: the helper answers, a song splits, and the engine plays it (silently).
use crate::{engine, helper};
use serde_json::{json, Value};
use std::time::Duration;

const STEMS: [&str; 8] = ["drums", "bass", "vocals", "guitar", "piano", "other", "kick", "lead"];

pub fn run(file: Option<String>) -> Result<(), String> {
    let helper = helper::Helper::start();
    let hello = helper.request("hello", json!({}))?;
    let offered: Vec<&str> = hello["models"].as_array().into_iter().flatten()
        .filter(|m| m["available"].as_bool() == Some(true)).filter_map(|m| m["id"].as_str()).collect();
    println!("helper {}; offered here: {}", hello["version"], offered.join(", "));
    let devices = engine::devices();
    println!("sound devices: {:?}", devices.iter().map(|d| (&d.name, d.outputs, d.default)).collect::<Vec<_>>());

    let name = match file {
        Some(path) => {
            // In full: the helper runs in its own folder, where a name alone would point elsewhere.
            let path = std::path::absolute(&path).map_err(|e| e.to_string())?;
            let mut job = helper.request("split", json!({"path": path.to_string_lossy()}))?;
            while matches!(job["state"].as_str(), Some("waiting" | "working")) {
                std::thread::sleep(Duration::from_millis(500));
                job = helper.request("job", json!({"id": job["id"]}))?;
            }
            if job["state"] != "done" {
                return Err(format!("the split ended {}: {}", job["state"], job["error"]));
            }
            println!("split: {}", job["song"]);
            job["song"].as_str().unwrap_or_default().to_string()
        }
        None => match helper.request("songs", json!({}))?.get(0) {
            Some(first) => first["song"].as_str().unwrap_or_default().to_string(),
            None => return Ok(println!("no songs to play; give a song file to split one")),
        },
    };
    let song: Value = helper.request("song", json!({"song": name}))?;
    let folder = song["folder"].as_str().ok_or("no folder")?;
    let files: Vec<String> = STEMS.iter().map(|stem| {
        let missing = (*stem == "kick" && song["kick"] != true) || (*stem == "lead" && song["lead"] != true);
        if missing { String::new() } else { format!("{folder}/{stem}.wav") }
    }).collect();
    let view = helper.request("view", json!({"song": name})).unwrap_or(Value::Null);
    let beats: Vec<f64> = view["beats"].as_array().into_iter().flatten().filter_map(Value::as_f64).collect();
    println!("{name}: {:.0} s, {} beats, {} BPM, key {} {}", song["seconds"].as_f64().unwrap_or(0.0), beats.len(),
             view["bpm"], view["key_letter"], view["key_mode"]);

    let player = engine::Player::new();
    player.silence();
    player.load(&files, &beats, view["downbeat"].as_i64().unwrap_or(0) as i32,
                view["per_bar"].as_i64().unwrap_or(4) as i32, 100, 0, &[], None)?;
    player.play();
    std::thread::sleep(Duration::from_millis(1500));
    let status = player.status();
    println!("engine: {status:?}");
    if status.outputs == 0 {
        println!("no sound device here, so nothing moves the song on; the engine loaded it");
    } else if !(0.5..3.0).contains(&status.position) {
        return Err(format!("the song did not play: {status:?}"));
    }
    Ok(())
}
