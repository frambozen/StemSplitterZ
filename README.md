# StemSplitterZ

A native Mac app that splits a song into six stems (drums, bass, vocals, guitar, piano, other), with a mixer, metronome, spoken cues, chord chart, speed and key change, and separate audio outputs for the stage. Nothing is uploaded.

## Install

You need macOS 14 or later, Apple's developer tools (`xcode-select --install`, or Xcode), Python 3.12 (`brew install python@3.12`) and about 2 GB of space.

```bash
bash install.sh
open ~/Applications/StemSplitterZ.app
```

The first run downloads the engine and the model. After changing only the app's code, `bash install.sh app` rebuilds it quickly. Finished songs go to `~/Music/StemSplitterZ`, and songs split by the browser version (0.x) appear as well. `bash uninstall.sh` removes everything except your songs.

To work on it in Xcode, run `bash install.sh` once, then open `Package.swift`.

## Two splitting models

Choose on the start screen; the choice applies to the next split and is remembered.

- **Standard (fast)**: `htdemucs_6s`. The default, and the only choice on Intel Macs.
- **High quality (BS-RoFormer SW)**, Apple silicon only. Clearly cleaner stems, most of all guitar and piano, but slower: about 1.7× realtime on an M1 Pro. The 699 MB model is downloaded the first time it is used, from one pinned revision of [ssmall256/mlx-audio-separator](https://huggingface.co/ssmall256/mlx-audio-separator), and checked against its published SHA-256. Nobody has granted a licence for these weights, so keep this model to personal use.

Each song's `.stemsplitterz.json` records which model split it.

## Listen while it splits

The mixer opens as soon as the first 10 seconds are split, and the rest follows in the background. Parts not split yet are hatched. If you jump to one, StemSplitterZ splits that part next; playback fades out at the edge of what is ready and goes on when the next part arrives. When the split is finished, the stems, beats and chords take over without a gap. Speed, key, cues, click and saving a mix wait until then.

Splitting in parts gives practically the same stems as splitting the whole song, because the model only ever hears 7.8 seconds at a time. Each part gets 2.5 seconds of extra sound on both sides, and parts meet with a short crossfade. The extra sound makes a whole split roughly 15-20% slower.

## How it is built

```
Sources/StemSplitterZ/         SwiftUI app: windows and controls only
   |  function calls                  |  one JSON object per line, over pipes
Sources/CStemSplitterZAudio/                helper/StemSplitterZ/
   playback engine in C               Python, hidden, started and stopped by the app
   mixing, click, cues, loops,        splitting, beats, chords, speed and key,
   outputs, through Core Audio        spoken cues, saving mixes
```

- There is no web server and no browser.
- The audio thread never allocates memory, waits for a lock or calls Swift. Stems are read through the system's file cache, so long songs use little memory.
- Each helper function can be replaced by Swift later without touching the windows.

| File | What it does |
| --- | --- |
| `engine.c`, `device.c` | Playback; the Mac's audio devices |
| `AppModel.swift` | The app's state and every action |
| `helper.py`, `timeline.py` | Requests from the app; rules for editing beats, chords and cues |
| `beats.py`, `chords.py` | Detection |
| `engine.py`, `progressive.py` | Splitting (htdemucs_6s or BS-RoFormer SW), in parts that can be heard straight away |
| `practice.py` | Speed and key |

## On stage

Each stem, the metronome and the cues has an output picker. Open **Audio outputs** to choose the interface, press **Stage setup** (cues and click to 3-4; with two outputs, left, and music right), then **Test outputs**. If the output for click or cues disappears they go silent, never to the main speakers. **Save this mix** writes one file channel per output.

Keys: Space play, C add cue, 1-9 jump, L loop, M click, V cue voice, T tap tempo, [ and ] speed.

## Checks

```bash
PY="$HOME/Library/Application Support/StemSplitterZ/venv/bin/python"
"$PY" -m pip install pytest && "$PY" -m pytest        # engine, helper, and that app and helper agree
cd helper && "$PY" -m StemSplitterZ selftest                  # the real model on a synthetic song
```

`.github/workflows/macos.yml` compiles the app, runs these and starts it on a GitHub-hosted Mac.

## Limits

- Songs up to 10 minutes and 200 MB.
- Guitar and piano are the model's weakest stems.
- Chords: on 12 generated test songs, root and major/minor were right 93% of the time on average, and 56% on the one with distorted power chords. Expect less on real recordings.
- Very slow or fast songs may be read at double or half tempo; **Fix the beat** corrects that.
- The app is signed only for this Mac. Sharing a ready-made copy needs an Apple Developer ID.

## Roadmap

Agreed: MIDI export; count-in in saved mixes; splitting from an audio stream (live input, or a stream you are allowed to record).

Ideas: video file import; direct links to audio files you may download; slash, sus2 and add9 chords; watch folder; YouTube companion (the official player beside the chart, without taking its audio); replacing the Python helper with Swift.

## Third-party components

| Component | Licence |
| --- | --- |
| Demucs, demucs-mlx, MLX, mlx-audio-separator, Signalsmith Stretch, python-stretch | MIT |
| PyTorch (Intel only) | BSD-style |
| libsndfile, soxr | LGPL 2.1 |
| `htdemucs_6s` weights | The IQALA author notes their licence is unconfirmed. Check it before commercial use. |
| BS-RoFormer SW weights (optional) | Unknown: no licence has been granted. The source model card says so. Personal use only. |

`install.sh` downloads these; none are included here.
