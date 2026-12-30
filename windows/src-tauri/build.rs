//! Builds the playback engine (the same C as the Mac app's, in Sources/CStemSplitterZAudio) into the app.
use std::path::Path;

fn main() {
    let engine = Path::new("../../Sources/CStemSplitterZAudio");
    let mut build = cc::Build::new();
    build.include(engine.join("include")).warnings(true);
    for entry in std::fs::read_dir(engine).expect("the engine's sources") {
        let path = entry.expect("a source file").path();
        if path.extension().is_some_and(|e| e == "c") {
            println!("cargo:rerun-if-changed={}", path.display());
            build.file(path);
        }
    }
    println!("cargo:rerun-if-changed={}", engine.join("include").display());
    println!("cargo:rerun-if-changed={}", engine.join("internal.h").display());
    match std::env::var("CARGO_CFG_TARGET_OS").as_deref() {
        // clang-cl: Microsoft's own compiler has C11 atomics only as an experiment.
        Ok("windows") => {
            build.compiler("clang-cl").flag("/std:c11").define("_CRT_SECURE_NO_WARNINGS", None);
            println!("cargo:rustc-link-lib=ole32");
            println!("cargo:rustc-link-lib=avrt");
        }
        Ok("macos") => {
            build.flag("-std=c11");
            for framework in ["CoreAudio", "AudioToolbox", "CoreFoundation"] {
                println!("cargo:rustc-link-lib=framework={framework}");
            }
        }
        _ => {
            build.flag("-std=c11").define("_GNU_SOURCE", None);
            println!("cargo:rustc-link-lib=pthread");
        }
    }
    build.compile("ssz_engine");
    tauri_build::build()
}
