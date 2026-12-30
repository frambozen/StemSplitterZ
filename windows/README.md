# StemSplitterZ for Windows

The Windows version, built with [Tauri](https://tauri.app). It runs on macOS too, which is how it is worked on.

- The window: web pages in `src/` (no framework, nothing to download).
- The splitting: the same Python helper as the Mac app (`../helper`), started by `src-tauri/src/helper.rs`.
- The sound: the same C engine as the Mac app (`../Sources/CStemSplitterZAudio`), built in by `src-tauri/build.rs`:
  WASAPI on Windows, Core Audio on macOS.

Its screens follow the Mac app's (`../Sources/StemSplitterZ`), with Windows' own font and window frame. The Mac keeps
its SwiftUI app; this folder is the Windows one.

The installer (built by `.github/workflows/windows.yml`) brings the app's own Python with the splitting engine and
the helper (`runtime\`, beside the app in Program Files). On a PC with an NVIDIA card the app offers PyTorch's CUDA
build, downloaded once into its data folder. Run from here, it uses install.sh's Python, or `SSZ_PYTHON`.

## Running it

You need Rust (the version in `rust-toolchain.toml` installs itself through rustup), Node.js, and the splitting
engine's Python (`bash install.sh` on a Mac).

```bash
cd windows
npm install
npm run tauri dev          # the window
cd src-tauri && cargo run -- --check [song file]   # without the window: helper, a split, the engine plays it
```

`.github/workflows/windows.yml` builds it on Windows with its installer, installs it, runs the installed app's check,
and keeps the installer on the run's page.
