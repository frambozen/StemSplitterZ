StemSplitterZ splits a song into stems on your computer — drums, bass, vocals, guitar, piano and other,
plus the kick and the lead guitar on their own — with a mixer, metronome, chords, tabs, cues and
stage outputs to practise and play along. Songs are never uploaded: everything runs on your Mac or PC.

> **Pre-release, for testing the Windows version.** The Mac DMGs are 1.1.1's app under a new number: nothing has
> changed for Mac users since 1.1.1. The Windows app is new, and GPU support for AMD and Intel cards has not yet run
> on a real card, so please report what works and what doesn't (with `%LOCALAPPDATA%\StemSplitterZ\StemSplitterZ.log`).

## New in 1.2.1

- **AMD and Intel graphics cards on Windows:** an AMD Radeon or Intel Arc with 4 GB or more now gets GPU support
  too, through Microsoft's DirectML (a 210 MB download, once), for faster splits, High quality, the kick and the
  lead guitar. A model that doesn't work on the card goes back to the processor. Not yet tried on a real card.
- **The Windows app opens.** 1.2.0's first build closed at once on every PC, before its window appeared.
- **A log on Windows.** The app's own warnings and errors, and a crash with its details, are written to
  `%LOCALAPPDATA%\StemSplitterZ\StemSplitterZ.log`, and a crash is also said in a message.

## New in 1.2.0

- **StemSplitterZ for Windows (preview).** The same app as on the Mac, with Windows' own look: splitting from a
  file or a YouTube URL while the first part already plays, the mixer, metronome, chords, key and scale, speed and
  key, fixing the beat and the chords, cues with recorded or spoken names, loops, the kick and the lead, outputs
  per stem for the stage, saved mixes, tabs and tone clips. It brings its own Python and splitting engine: nothing
  else to install.
- **NVIDIA graphics cards on Windows:** with 4 GB or more, the app offers GPU support (a 2.6 GB download, once),
  for much faster splits, High quality, the kick and the lead guitar. Other PCs split on the processor.
- Known differences on Windows: a tone clip is dragged to TONE3000 from Explorer ("Show clip in Explorer"), cue
  names are read by Windows' own voice (Indonesian only with that language pack), audio interfaces play through
  Windows' shared mode (no ASIO yet), and AMD and Intel graphics are not used yet (they are from 1.2.1).

## New in 1.1.1

- **Time signatures.** Songs in 3/4, 5/4, 6/8 or 7/4 are no longer counted in 4: StemSplitterZ finds how
  many beats a bar has from what repeats from bar to bar, so the click accents beat 1, the count-in is one
  bar of the song, and cues and the chord chart follow its bars. Fix the beat shows it next to the tempo
  (89 BPM · 3/4), and **Time signature** sets it by hand, kept when the beats are found again. A song in
  6/8 may come out as 3/4 (each half bar); choose 6/8 there. For a song split before, press **Detect again**.
- **Tap tempo for slow triplet songs.** In a 12/8 ballad (Perfect, The End of the World) the beat may be
  found two triplets apart, against the music. Tapping along to the slow beat (T) now finds it, four to the
  bar; before, it went to a slower beat still.

## New in 1.1.0

- **Intel Macs.** StemSplitterZ now comes as a DMG for Intel Macs too (macOS 14 or later). On one with an AMD
  Radeon (15" and 16" MacBook Pro, iMac, iMac Pro, Mac Pro) it splits on that GPU: a 4-minute song in about
  30 seconds, or about 6 minutes with High quality, and the kick and the lead guitar split off in a few
  minutes each. Other Intel Macs split on the processor, about as long as the song, with the standard model
  only. Tabs work on every Mac.
- **A tested yt-dlp.** The downloader for songs from a URL is now a fixed version (yt-dlp 2026.12.12), tried
  with YouTube before the release, instead of whatever was newest on the day the app was built.

## New in 1.0.1

- **Songs from a URL need nothing installed.** You no longer need ffmpeg (`brew install ffmpeg`): the first
  song from a URL downloads it once (about 40 MB), checked like the models and kept with them, and every
  song after that uses it. If that download can't be made, YouTube songs still come in.

## Install (Mac)

1. Download the DMG for your Mac below (Apple menu › About This Mac says which chip it has):
   - **StemSplitterZ-1.2.1-apple-silicon.dmg** for an M1 or later
   - **StemSplitterZ-1.2.1-intel.dmg** for an Intel Mac

   Open it and drag **StemSplitterZ** onto **Applications**. If you have an earlier version, replace it; your
   songs and settings stay.
2. Open StemSplitterZ. The first time, macOS says it can't verify the app, because it isn't signed with
   a paid Apple Developer ID: click **Done**, open **System Settings › Privacy & Security**, scroll down,
   click **Open Anyway** next to StemSplitterZ and confirm. After that it opens normally.
3. The first split downloads the standard model (about 105 MB), and the first song from a URL downloads
   ffmpeg (about 40 MB), each only once.

## Install (Windows)

1. Download **StemSplitterZ_1.2.1_x64-setup.exe** below (Windows 10 or 11, 64-bit) and open it. Windows may say
   "Windows protected your PC", because the installer isn't signed with a paid certificate: click **More info**,
   then **Run anyway**. It asks for permission to install into Program Files.
2. The first split downloads the standard model (about 105 MB). On a PC with an NVIDIA graphics card (4 GB or more),
   the start screen offers GPU support (about 2.6 GB, once), for much faster splits, High quality, the kick and the
   lead guitar.

## What's in StemSplitterZ

- **Stems** from a file or a YouTube URL, playing while the rest is still splitting; a standard model
  and a slower High quality one
- **Mixer** with volume, mute and solo per stem, and an output per stem for the stage
- **Metronome** that follows the band, in the song's own time signature, with tempo marks where the tempo
  changes — big changes and double-time parts included — and a count-in
- **Fix the beat** by hand: half or double one section, or set the tempo of some bars from the sidebar or
  by Option-clicking the metronome track, hearing and seeing the new tempo before you set it, with Undo
- **Chords** as a chart with guitar shapes, and **key and scale** with the pentatonic and where the root
  sits on the neck
- **Tabs** for guitar and bass, transcribed and editable, or found online
- **Practice**: speed 50–125% and key ±6 semitones, loops between cues, cues in your own recorded voice
- **Tone clips** of a stem, dragged straight into TONE3000's search by audio to find matching amp captures

## Good to know

- The optional High quality, kick and lead/rhythm models have no clear licence: personal use only.
- Detected tempo, time signature, chords and key can be off on some songs; all of them can be fixed by hand in the app.
- YouTube sometimes refuses a download for a moment; StemSplitterZ tries again before giving up.
