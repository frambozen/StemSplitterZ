# StemSplitterZ

https://github.com/user-attachments/assets/5a163815-b0c2-4ce5-99d8-22f34621c1d8

*Sweet Child O' Mine, from a URL to the tab, with the slow parts sped up.*

A native Mac app that splits a song into stems (drums, bass, vocals, guitar, piano, other, and optionally the kick and the lead guitar on their own), with a mixer, metronome, cues in a recorded or spoken voice, chord chart, editable guitar and bass tab, speed and key change, and separate audio outputs for the stage. Songs are never uploaded: splitting runs on your Mac.

## Features

- **Stems**: drums, bass, vocals, guitar, piano and other; optionally the kick and the lead guitar on their own. Two models: standard (fast) and high quality.
- **From a file or a URL**, with the mixer open after the first 10 seconds while the rest splits.
- **Mixer**: volume, mute and solo per stem, zoom, a beat grid, and a pinch or swipe to move along.
- **Metronome** that follows the band, in the song's own time signature (3/4, 5/4, 6/8, 7/4 found on their own), with a count-in and tempo marks where the tempo changes (♩ 126), including big changes between sections and double-time parts.
- **Fix the beat**: half or double the tempo (the whole song or one section), set beat 1, the meter or a tapped tempo, and set the tempo of some bars by hand, from the sidebar or by Option-clicking the metronome track, with a preview and undo.
- **Chords** as a chart with guitar shapes, and **key and scale**: the pentatonic, the relative key and where the root is on the neck.
- **Tab** for guitar and bass, transcribed from the stem and editable, or found online.
- **Practice**: speed from 50 to 125% and key ±6 semitones, loops, and cues in a recorded or spoken voice.
- **Tone clips** of a stem, dragged straight into TONE3000's search by audio to find a matching amp capture.
- **On stage**: an output per stem, the click and cues to their own outputs, and a mix saved with a channel per output.

## Install

### The easy way: a DMG

1. From the [Releases](../../releases) page, download `StemSplitterZ-<version>-apple-silicon.dmg` for a Mac with an M1 or later, or `StemSplitterZ-<version>-intel.dmg` for an Intel Mac (Apple menu › About This Mac says which).
2. Open it and drag **StemSplitterZ** onto **Applications**.
3. Open StemSplitterZ. The first time, macOS says it cannot verify the app, because it is not signed with a paid Apple Developer ID: click **Done**, open **System Settings › Privacy & Security**, scroll down and click **Open Anyway** next to StemSplitterZ, then confirm. After that it opens normally.

Everything it needs is inside (its own Python and splitting engine), except the models: the standard one (about 105 MB) is downloaded the first time you split a song, and the optional ones the first time you choose them. Songs from a URL need nothing more: the first one downloads ffmpeg once (about 40 MB), the same way, to convert each site's best audio to WAV. If that download fails, YouTube songs still come in, as the M4A audio YouTube offers.

On an Intel Mac with an AMD Radeon (15" and 16" MacBook Pro, iMac, iMac Pro, Mac Pro), StemSplitterZ splits on that GPU: a 4-minute song in about 30 seconds with the standard model, and in about 6 minutes with High quality (a MacBook Pro 16" 2019 with a Radeon Pro 5500M). The kick and the lead guitar (AI model) can be split off there too, in a few minutes each. Other Intel Macs split on the processor, about as long as the song itself, and are not offered High quality, the kick or the AI lead model (the stereo lead split works everywhere). Tabs work on every Mac. Each of those models proves itself on the GPU the first time: if one fails there (out of memory, say), or the splitting engine stops twice during its first run, the app says so, the standard model carries on on the processor, and that model is not offered on that Mac again. To give them another chance (after a macOS update, say), delete `~/Library/Application Support/StemSplitterZ/models/gpu`.

### From the source code

You need macOS 14 or later, Apple's developer tools (`xcode-select --install`, or Xcode), Python 3.12 (`brew install python@3.12`) and about 3 GB of space. ffmpeg is optional: if it is installed, songs from a URL are converted with it; if not, the app downloads it the first time a song comes from a URL.

```bash
bash install.sh
open ~/Applications/StemSplitterZ.app
```

The script first checks this Mac and offers to install what is missing (it asks before each): Apple's developer tools, Python 3.12 and ffmpeg (with Homebrew, if you have it; otherwise it says where to get them). The first run then downloads the engine and the standard model. If the app does not build, it shows the compiler's errors and your macOS, Swift and Xcode versions; older developer tools are the usual cause. After changing only the app's code, `bash install.sh app` rebuilds it quickly; after a change to `helper/requirements.txt`, run `bash install.sh` again. Finished songs go to `~/Music/StemSplitterZ`, and songs split by the browser version (0.x) appear as well. `bash uninstall.sh` removes everything except your songs.

To work on it in Xcode, run `bash install.sh` once, then open `Package.swift`.

## Adding songs

Choose a file or drop it on the window (WAV, FLAC, MP3, M4A, OGG or AIFF, up to 10 minutes and 200 MB), or paste a YouTube URL (or any site yt-dlp supports). The start screen also holds the choices below; each is remembered and applies to the next split.

### Two splitting models

- **Standard (fast)**: `htdemucs_6s`. The default, and the only choice on Intel Macs without an AMD GPU.
- **High quality (BS-RoFormer SW)**, on Apple silicon (MLX) and on Intel Macs with an AMD GPU (PyTorch on Metal, `roformer.py`, giving the same stems). Clearly cleaner stems, most of all guitar and piano, but slower: about 1.7× realtime on an M1 Pro, about 1.5× the song's length on a Radeon Pro 5500M. If a GPU runs out of memory for it, it is not offered on that Mac again. The 699 MB model is downloaded the first time it is used, from one pinned revision of [ssmall256/mlx-audio-separator](https://huggingface.co/ssmall256/mlx-audio-separator), and checked against its published SHA-256.

### Kick and lead guitar as stems of their own (Apple silicon, or an Intel Mac with an AMD GPU)

- **Separate the kick from the drums**: after a song is split, DrumSep splits the kick off the drums, in about a minute.
- **Separate lead and rhythm guitar**: after a song is split, an AI model splits the lead off the guitar, which becomes the rhythm guitar, in about a minute.

Both run in the background without stopping the song. The Kick and Lead guitar tracks show from the start, empty, and take over from the whole kit or guitar mid-playback with no gap, keeping that track's level, mute, solo and output. The two parts always add back up exactly to the stem they came from, so nothing is lost: hand percussion such as congas stays with the drums. If the app is quit before a split is done, it finishes the next time the song is opened. For songs made without these choices, the sidebar offers **Separate the kick** and **Split the guitar**.

Each model is downloaded once (DrumSep 437 MB, the lead/rhythm model 337 MB) from a pinned revision and checked against its SHA-256. The guitar can also be split **by the stereo mix**, with no model: quick, and good when the rhythm guitars are panned left and right and the solo sits in the middle; it warns when a mix does not look like that. **Split again** always starts from the whole guitar.

### Listen while it splits

The mixer opens as soon as the first 10 seconds are split, and the rest follows in the background. Parts not split yet are hatched. If you jump to one, StemSplitterZ splits that part next; playback fades out at the edge of what is ready and goes on when the next part arrives. When the split is finished, the stems, beats and chords take over without a gap. Speed, key, cues, click and saving a mix wait until then.

Splitting in parts gives practically the same stems as splitting the whole song: each part gets 2.5 seconds of extra sound on both sides, and parts meet with a short crossfade. The extra sound makes a whole split roughly 15-20% slower.

## The mixer

Up to eight stem tracks (Kick, Drums, Bass, Vocals, Lead guitar, Rhythm guitar, Piano, Other), each with a level, Mute, Solo, an output and its waveform, under a cue lane and a metronome lane.

- **Toolbar**: play, time, beat lights and bar; save the mix, show the folder, show or hide the sidebar.
- **Zoom** with the sidebar's buttons, `=` and `-`, or a pinch on the trackpad; `0` shows the whole song. Drag a track, or swipe sideways, to move along. A detailed waveform loads in the background for zooming in.
- **Beat grid**: bar and beat lines across the tracks, with bar numbers when zoomed in (`G`).
- **Sidebar**: view and zoom; speed (50-125%) and key (±6 semitones), prepared in the background; the song's key and scale; guitar lead and rhythm; fixing the beat and the chords; audio outputs.

## Metronome and beats

Beats are found in the drums and bass. Each moment, whichever of the two repeats more clearly leads; where neither does (a guitar intro, say), the click follows the other instruments, which may play freely there, a little ahead of the song's tempo and then behind it. The kick decides which half of the beat is the beat (a hi-hat or bass line often leans on the "and"), and each click lands on its kick, or on the bass note where only the bass is clear. Every beat is found on its own, and each part of a song at its own tempo, so a band that drifts, speeds up or slows down is followed, including big changes between sections (Stairway to Heaven from 72 to 103) and the last hits of a slowdown at the end. A part played in double time over the song's pulse, where the kick and snare take turns between the beats (Welcome to the Black Parade's punk part after its march), is counted in double time (196, as a drum tab writes it), and a sparse stretch in it at its own tempo (176) is followed. Where neither drums nor bass play, the guitar, piano and the rest lead (an acoustic intro), not the voice. The beat ruler marks where the tempo changes, as a transcriber would (♩ 126): the song is cut into stretches of steady tempo, each at its average, so the ordinary push and pull of a band is not a change but a step of a BPM held for some bars is. The toolbar shows the tempo in force.

**Fix the beat** halves or doubles the tempo, sets the time signature (found on its own from what repeats from bar to bar; one chosen here is kept when the beats are found again), takes a tapped tempo (`T`), or finds the beats again (keeping beat 1 where it was). **This is beat 1** moves the whole grid so beat 1 is exactly at the playhead. A part may still be found in half or double time, where both fit the music: **½ here** and **2× here** change only the section at the playhead, between the cues around it (or, with no cues, the stretch at much the same tempo). Where the tempo marks are still wrong, set them by hand: **Bars** from – to at **♩** a tempo, then **Set tempo** (those bars at that tempo; as many whole bars as come nearest it, so the bars after stay where they are on the music, though their numbers move if bars come in or go) or **Even out** (one even tempo, as the music has it, for a wobble). That sets a section's tempo, adds a change (bars inside a section) or takes one away (two sections at one tempo). On the Metronome track, Option-click where a new tempo starts: it starts at the bar line nearest the click, and its bars are highlighted on the track (at first, up to the bar before the next change). Drag an edge to move its first or last bar, or the middle to move it all; each lands on a bar line. The line under the track takes the tempo and the last bar, and the ruler and grid show the beats at that tempo as you type; the click follows them too, so the new tempo can be heard before it is set. Return or ✓ sets it, Esc leaves it. Typing in the sidebar's Bars and ♩ fields does the same: the bars are highlighted on the track and the grid and click follow. **Section at playhead** fills in the stretch the ruler marks there, and **Undo** takes back changes to the beats, the last 20 of them while the app is open.

## Key and scale

The sidebar shows the song's key (found from its chords), in the key you practise in: its root and scale, the pentatonic to solo with, the relative key (the same notes), where the root is on the low E and A strings, and the fret the first box of the minor pentatonic starts at. Frets are for standard tuning; a song recorded a half step down (Sweet Child O' Mine, in D♭) sits where its key a half step up (D) would in standard tuning, if you tune down too. Riffs of power chords have no third, so a minor key can come out major (Enter Sandman): **Change** sets the key by hand.

## Cues

Add a cue at the playhead (`C`, snapped to the nearest beat within a second), or add one and record its voice straight away (`R`, up to 6 seconds; the music pauses while you speak). In the cue list, each cue has a name, a time to the millisecond (type `1:05.250`, or move it to the previous or next beat, or to the playhead), and its voice: a recording of your own, or its name spoken by macOS. With **Voice** on, a cue is announced a bar before it.

## Tab

Below the chords, a tab of the lead guitar (the whole guitar, when it is not split) or the bass. Until a part has a tab, only a slim bar shows, to transcribe it or find a tab online; once it has one, the tab shows eight bars a page on the song's own bars, with the rhythm written under it (stems, beams and rests, as in standard notation). The rhythm guitar has none: it is mostly chords, which a tab of one note at a time cannot write. **Transcribe** makes a draft from that stem in a few seconds (Apple silicon; the 230 KB note model is downloaded the first time): the notes it hears, as one melody line on the 16ths of the beat grid, each on the string and fret a hand would most likely use. Choose the tuning first (standard, half a step down, drop D; for bass, standard or half a step down); changing it afterwards keeps the notes and fingers them again.

It is a draft, to find the notes on the neck, then correct by ear: click a string at a 16th and type the fret (two digits quickly for 10-24), Delete removes a note, the arrows move (Shift+arrow a beat), Esc lets go, ⌘Z undoes. Corrections are saved as you go; Transcribe again replaces them, and the bin deletes the tab (⌘Z brings either back). Each note keeps its time, so it stays in place if the beat is fixed later. The tab keeps only when each note starts, so the rhythm shows each note lasting until the next one, within its beat; a note on a beat with nothing after it becomes a quarter, half or whole note.

**Find tab online** opens Songsterr or Ultimate Guitar in a window of its own, searched for the open song's name (without tags such as "(Lyrics)"), to compare with the draft or play along from a tab players have checked. It works like a browser: you can sign in, and the button beside the page opens it in your own browser.

Checked against tabs players verified by playing them: on two openings (Lapang Dada and Sweet Child O' Mine), 85-88% of the notes came out on the right 16th, string and fret. Against Ultimate Guitar's official tab of Sweet Child O' Mine's lead (561 notes: riff, chorus, bridge and both solos), 83% of the notes are in the draft at the right pitch, and 83% of those on the official string and fret. A note picked while the one before still rings is written, even an octave above it, and so are notes picked softly; the price is some stray notes to delete. Strings and frets come from where each passage is played: players stay around a home position, so a solo stays up the neck rather than moving a string higher and five frets down. Bent notes are written at the pitch they reach. Against the official bass tab (871 notes), 73% of the notes are in the draft at the right pitch and 79% of those on the official string and fret: bass notes are fretted rather than played on the open string above, and weak or short notes high above the low string (overtones, the guitar leaking into the stem) are left out. The bass's lowest notes are the hardest to hear: under the solos, about half are missed. What it misses: chords and double stops (one note at a time), bends, slides, ties and triplets. Where there are no drums, players drift against the beat grid; the transcription follows that drift so notes still land on their 16ths. Which stem holds a part is not always obvious: the lead model can leave a low riff in the rhythm guitar, so try both.

## Tone clips

https://github.com/user-attachments/assets/d96b1466-3fca-4ad0-b146-02acd0bd0e8b

*A tone clip of the lead guitar dragged into TONE3000's search by audio, which lists the closest amp captures.*

Option-click a stem's track to put a 10-second clip there; drag it to move it, drag its edges to make it 5-20 seconds long. Space plays the clip on a loop, its stem alone with no click or cues. **Drag to TONE3000** on the line under the clip drags it onto Audio in TONE3000's search box (in its app or plugin), which finds the amp captures that sound most like it: a moment after the clip last changed, it is ready as a mono, 48 kHz, 24-bit WAV among the Mac's temporary files, so nothing is saved in your folders. A clip of the lead or rhythm guitar is what such a search takes; TONE3000 says its first match is right less often for guitar split from a full mix than for a clean recording, so audition a few. It is not a NAM capture itself, which needs the dry guitar that a recording does not have.

## On stage

Each stem, the metronome and the cues have an output picker. Open **Audio outputs** to choose the interface, press **Stage setup** (cues and click to 3-4; with two outputs, left, and music right), then **Test outputs**. If the output for click or cues disappears they go silent, never to the main speakers. **Save this mix** writes one file channel per output.

Keys: Space play (or play a tone clip), Return back to the start, C add cue, R add cue and record its voice, 1-9 jump to a cue, L loop the section, M click, V cue voice, T tap tempo, [ and ] speed, = and - zoom, 0 whole song, G grid, Esc remove a tone clip (or a new tempo not yet set), Option-click a track for a tone clip, or the Metronome track for a new tempo from that bar. In the tab, with a place selected: digits the fret, Delete remove, arrows move, Esc let go, ⌘Z undo.

## Where things are kept

Each song is a folder in `~/Music/StemSplitterZ`:

| File | What it holds |
| --- | --- |
| `drums.wav` … `other.wav` | The stems |
| `kick.wav`, `lead.wav` | The kick and the lead guitar, once split off; `drums.wav` and `guitar.wav` are then the rest |
| `.stemsplitterz.json` | Title, length, the model that split it, waveforms |
| `.ssz-timeline.json` | Beats, chords and cues |
| `.ssz-voices/` | Cue voices you recorded |
| `.ssz-guitar.json` | How the guitar was split into lead and rhythm |
| `.ssz-tabs.json` | The tabs, by stem, with your corrections |

Models, settings and the speed and key cache live in `~/Library/Application Support/StemSplitterZ`; the log is `~/Library/Logs/StemSplitterZ.log`.

## How it is built

```
Sources/StemSplitterZ/         SwiftUI app: windows and controls only
   |  function calls                  |  one JSON object per line, over pipes
Sources/CStemSplitterZAudio/           helper/stemsplitterz/
   playback engine in C               Python, hidden, started and stopped by the app
   mixing, click, cues, loops,        splitting, beats, chords, speed and key,
   outputs, through Core Audio        cue voices, saving mixes and clips
```

- There is no web server and no browser.
- The audio thread never allocates memory, waits for a lock or calls Swift. Stems are read through the system's file cache, so long songs use little memory.
- Models run on the Mac's GPU through MLX, one at a time. Checkpoints made with PyTorch are read without it, by a reader that loads only arrays and cannot run code from the file.
- Each helper function can be replaced by Swift later without touching the windows.

| File | What it does |
| --- | --- |
| `engine.c`, `device.c` | Playback of up to eight stems; the Mac's audio devices |
| `AppModel.swift` | The app's state and every action |
| `helper.py`, `timeline.py` | Requests from the app; rules for editing beats, chords and cues |
| `beats.py`, `chords.py` | Detection |
| `engine.py`, `progressive.py` | Splitting (htdemucs_6s or BS-RoFormer SW), in parts that can be heard straight away |
| `drums.py`, `guitar.py` | The kick off the drums; the lead off the guitar (by model or by the stereo mix) |
| `tabs.py` | Notes from a stem (Basic Pitch's model on ONNX Runtime), on the beat grid, with strings and frets |
| `checkpoint.py` | Reading PyTorch checkpoints without PyTorch |
| `practice.py` | Speed and key |
| `ytdlp.py` | Downloading a song from a URL |

## Checks

```bash
PY="$HOME/Library/Application Support/StemSplitterZ/venv/bin/python"
"$PY" -m pip install pytest && "$PY" -m pytest        # engine, helper, and that app and helper agree
cd helper && "$PY" -m stemsplitterz selftest          # the real model on a synthetic song
bash packaging/check-yt-dlp.sh                         # the app's yt-dlp still downloads from YouTube; a newer one?
```

`.github/workflows/macos.yml` compiles the app, runs these and starts it on a GitHub-hosted Mac.

yt-dlp is pinned in `helper/requirements.txt` to a version that has been tried, and the app never updates it itself: a new yt-dlp could break downloads in every copy at once. `.github/workflows/yt-dlp.yml` runs `check-yt-dlp.sh` every Monday: it fails when the pinned yt-dlp no longer downloads from YouTube, and warns when a newer one does. A newer one is then pinned by hand and shipped with a release.

## Limits

- Songs up to 10 minutes and 200 MB.
- Guitar and piano are the standard model's weakest stems; the high-quality model is much better at both.
- Chords: on 12 generated test songs, root and major/minor were right 93% of the time on average, and 56% on the one with distorted power chords. Expect less on real recordings.
- Tempo marks may fall a few bars from where a transcriber puts them, and a sudden change where neither drums nor bass play may be missed. A slow, free ending after a double-time part (Black Parade's last bars, at 86) stays in the fast count. For songs split before this, **Detect again** finds the slowdown at the end, a drumless intro's beats and double-time parts.
- Hand percussion (congas, shakers) cannot be split off; it stays with the drums.
- A URL download fails if the network or a DNS filter blocks the site's media servers (for YouTube, `googlevideo.com`); the log says why. YouTube also refuses a download now and then for a few moments (HTTP 403): StemSplitterZ tries twice more, after 3 and 8 seconds, before giving up; if it still fails, try again a little later. When YouTube changes in a way that breaks yt-dlp, downloads stop until a StemSplitterZ release with a newer yt-dlp.
- The app is signed only for this Mac. Sharing a ready-made copy needs an Apple Developer ID.

## Roadmap

**Windows:** the helper is mostly portable; the models need PyTorch or ONNX versions instead of MLX, the playback engine a Windows audio layer, and the windows a new interface.

## Third-party components

| Component | Licence |
| --- | --- |
| Demucs, demucs-mlx, MLX, mlx-audio-separator, Signalsmith Stretch, python-stretch | MIT |
| Basic Pitch (note model, and its note decoding ported to `tabs.py`) | Apache 2.0 |
| ONNX Runtime | MIT |
| yt-dlp | Unlicense |
| PyTorch (Intel only) | BSD-style |
| libsndfile, soxr | LGPL 2.1 |
| ffmpeg (the Mac's own, or [ffmpeg-static](https://github.com/eugeneware/ffmpeg-static) b6.1.1 downloaded the first time a song comes from a URL) | LGPL or GPL, depending on the build |
| `htdemucs_6s` weights | Their licence is unconfirmed. Check it before commercial use. |
| BS-RoFormer SW weights (optional) | Unknown: no licence has been granted; the source model card says so. Personal use only. |
| DrumSep 5-stem weights by jarredou (optional) | None published; the author's upload is gone, and the copy used matches on two mirrors. Personal use only. |
| Lead/rhythm guitar weights (Mel-Band RoFormer, optional) | Unverified: tagged openrail++ with no text, in a repository that gathers others' models. Personal use only. |

`install.sh` downloads these, and the optional models are downloaded when first used; none are included here.
