# StemSplitterZ desktop (Windows, in progress)

The Windows version, built with [Tauri](https://tauri.app). It runs on macOS too, which is how it is worked on.

- The window: web pages in `src/` (no framework, nothing to download).
- The splitting: the same Python helper as the Mac app (`../helper`), started by `src-tauri/src/helper.rs`.
- The sound: the same C engine as the Mac app (`../Sources/CStemSplitterZAudio`), built in by `src-tauri/build.rs`:
  WASAPI on Windows, Core Audio on macOS.

So far: songs split before, choosing a song file and splitting it, and a mixer (play, pause, seek, volume, mute and
solo per stem, the metronome). Not yet: everything else the Mac app has, and an installer that brings Python and
the model (today it needs install.sh's Python, or `SSZ_PYTHON`).

## Running it

You need Rust (the version in `rust-toolchain.toml` installs itself through rustup), Node.js, and the splitting
engine's Python (`bash install.sh` on a Mac).

```bash
cd desktop
npm install
npm run tauri dev          # the window
cd src-tauri && cargo run -- --check [song file]   # without the window: helper, a split, the engine plays it
```

`.github/workflows/windows.yml` builds it on Windows with its installer, runs the check there, and keeps the
installer on the run's page.
