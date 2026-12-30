// StemSplitterZ's window, laid out as the Mac app's (MixerView.swift): the helper splits (ask), the engine plays (invoke).
const { invoke } = window.__TAURI__.core;
const { open } = window.__TAURI__.dialog;
const $ = (id) => document.getElementById(id);

// The engine's order of sources: stems 0-7, the click and the cues.
const STEMS = ["drums", "bass", "vocals", "guitar", "piano", "other", "kick", "lead"];
const CLICK = 8, CUE = 9;
const LANES = [6, 0, 1, 2, 7, 3, 4, 5]; // the tracks' order on screen: kick, drums, bass, vocals, lead, guitar, piano, other
const COLORS = ["#db4a33", "#4073d9", "#d1408a", "#c2820f", "#1f967d", "#826bbf", "#9e2921", "#eda821"];
const EDGE = 0.01; // sections begin this long before their first hit, as in the engine

let lang = "en";
let hello = null;
let song = null;      // the helper's "song" reply for the song in the mixer
let line = null;      // its "view": beats, tempo marks, cues, chords, key
let wave = null;      // detailed peaks, once loaded
let job = null;
let preview = false;  // the mixer plays a song still being split
let ready = { cells: [], cell: 1 };
let family = 0;       // the preview and the finished song share one, so one takes over without a gap
let state = { position: 0, playing: false, waiting: false, count: 0, outputs: 0 };
const levels = Array(10).fill(1);
const muted = new Set(), soloed = new Set();
let clickOn = false, countIn = false, gridOn = true, sidebarOn = true;
let zoom = 1, viewStart = 0;
let practice = { speed: 100, key: 0 }; // the speed and key being heard
let wanted = { speed: 100, key: 0 };   // and the ones asked for, being prepared
let practiceFiles = null;              // their files, when not the song's own
let practiceTimer = null, practiceGoal = 0;
let busy = false;

// ---- words, in English and Indonesian, as the Mac app has them
const WORDS = {
  "start.title": ["Pisahkan lagu menjadi stem-stemnya", "Split a song into its stems"],
  "start.choose": ["Pilih lagu atau seret ke sini", "Choose a song or drop it here"],
  "start.url": ["Atau tempel URL YouTube", "Or paste a YouTube URL"],
  "start.paste": ["Tempel URL di sini…", "Paste URL here…"],
  "start.download": ["Unduh & pisahkan", "Download & Split"],
  "start.sites": ["Mendukung YouTube dan situs lain yang didukung yt-dlp. Maksimal 10 menit.",
                  "Supports YouTube and other sites supported by yt-dlp. Up to 10 minutes."],
  "model": ["Model pemisah", "Splitting model"],
  "model.standard": ["Standar (cepat)", "Standard (fast)"],
  "model.best": ["Kualitas tinggi (BS-RoFormer SW)", "High quality (BS-RoFormer SW)"],
  "choice.kick": ["Pisahkan kick dari drum", "Separate the kick from the drums"],
  "choice.lead": ["Pisahkan gitar melodi dan ritem", "Separate lead and rhythm guitar"],
  "start.recent": ["Lagu yang sudah dipisahkan", "Songs you have split"],
  "split.cancel": ["Batalkan", "Cancel"],
  "back": ["Semua lagu", "All songs"],
  "cues": ["Cue", "Cues"],
  "cues.later": ["Menambah dan merekam cue menyusul.", "Adding and recording cues comes next."],
  "click": ["Metronom", "Metronome"],
  "click.on": ["Klik", "Click"],
  "click.count": ["Hitungan", "Count-in"],
  "view": ["Tampilan", "View"],
  "view.fit": ["Seluruh lagu", "Whole song"],
  "view.grid": ["Garis ketukan", "Beat grid"],
  "key": ["Nada dasar dan tangga nada", "Key and scale"],
  "key.none": ["Nada dasar lagu ini belum ditemukan.", "This song's key hasn't been found."],
  "key.change": ["Ganti", "Change"],
  "practice": ["Tempo dan nada", "Speed and key"],
  "practice.speed": ["Tempo", "Speed"],
  "practice.key": ["Nada", "Key"],
  "practice.normal": ["Kembali normal", "Back to normal"],
  "chords.now": ["Sekarang", "Now"],
  "chords.next": ["Berikutnya", "Next"],
  "fix.chords": ["Perbaiki akor", "Fix the chords"],
  "fix.here": ["Akor di posisi ini", "Chord at this point"],
  "fix.new": ["Mulai akor baru di sini", "Start a new chord here"],
  "fix.remove": ["Hapus akor ini", "Remove this chord"],
  "fix.detect": ["Deteksi ulang", "Detect again"],
  "shortcuts": ["Pintasan: Spasi putar, Enter kembali ke awal, M klik, [ dan ] ubah tempo, = dan - perbesar atau perkecil, 0 seluruh lagu, G garis ketukan. Klik trek atau akor untuk pindah ke sana; seret untuk menggeser saat diperbesar.",
                "Shortcuts: Space plays, Enter goes back to the start, M toggles the click, [ and ] change speed, = and - zoom in and out, 0 shows the whole song, G toggles the grid. Click a track or a chord to go there; drag to move along when zoomed in."],
};
const t = (id, en) => (lang === "id" ? id : en);
const word = (key) => t(...WORDS[key]);
const name = (i) => [t("Drum", "Drums"), "Bass", t("Vokal", "Vocals"),
                     song?.lead ? t("Gitar ritem", "Rhythm guitar") : t("Gitar", "Guitar"), "Piano",
                     t("Lainnya", "Other"), "Kick", t("Gitar melodi", "Lead guitar")][i];

function translate() {
  document.documentElement.lang = lang;
  for (const el of document.querySelectorAll("[data-t]")) el.textContent = word(el.dataset.t);
  $("url").placeholder = word("start.paste");
  $("sidebarOn").textContent = t("Panel samping", "Sidebar");
  $("keyMode").options[0].textContent = t("mayor", "major");
  const minutes = hello?.max_minutes ?? 10, size = hello?.max_megabytes ?? 200;
  $("limits").textContent = t(`WAV, FLAC, MP3, M4A, OGG, atau AIFF. Maksimal ${minutes} menit dan ${size} MB.`,
                              `WAV, FLAC, MP3, M4A, OGG or AIFF. Up to ${minutes} minutes and ${size} MB.`);
  choices();
}

// The helper's error codes, said as the Mac app says them.
function message(code) {
  const said = {
    download: ["URL ini tidak bisa diunduh. Periksa kembali URL-nya.", "This URL couldn't be downloaded. Check the URL and try again."],
    format: ["Format ini tidak didukung. Pakai WAV, FLAC, MP3, M4A, OGG, atau AIFF.", "This format isn't supported. Use WAV, FLAC, MP3, M4A, OGG or AIFF."],
    too_long: ["Lagu ini terlalu panjang. Potong dulu, lalu coba lagi.", "This song is too long. Trim it, then try again."],
    too_big: ["File ini terlalu besar. Coba versi FLAC atau MP3.", "This file is too large. Try a FLAC or MP3 version."],
    empty: ["File ini tidak berisi audio.", "This file has no audio in it."],
    unreadable: ["Lagu ini tidak bisa dibaca. File mungkin rusak atau dilindungi DRM.", "This song can't be read. The file may be damaged or DRM-protected."],
    model: ["Model belum bisa dimuat. Sambungkan internet untuk mengunduhnya, lalu coba lagi.",
            "The model couldn't be loaded. Connect to the internet to download it, then try again."],
    memory: ["Memori tidak cukup. Tutup aplikasi lain atau pakai lagu yang lebih pendek.", "Not enough memory. Close other apps or use a shorter song."],
    not_found: ["Lagu ini sudah tidak ada di folder hasil.", "This song is no longer in the output folder."],
    gpu: ["Kartu grafis ini tidak bisa menjalankan model ini, jadi model ini tidak ditawarkan lagi.",
          "This graphics card couldn't run this model, so it won't be offered again."],
    helper: ["Mesin pemisah tidak berjalan. Rinciannya ada di StemSplitterZ.log.", "The splitting engine isn't running. Details are in StemSplitterZ.log."],
    output: ["Tidak ada output audio yang bisa dibuka.", "No audio output could be opened."],
    practice: ["Tempo atau nada ini gagal disiapkan. Tutup aplikasi lain, lalu coba lagi.", "This speed or key couldn't be prepared. Close other apps, then try again."],
  }[code];
  return said ? t(...said) : t("Ada yang gagal. Rinciannya di StemSplitterZ.log.", "Something failed. Details are in StemSplitterZ.log.");
}

let problemTimer;
function problem(text) {
  $("problem").textContent = text;
  $("problem").hidden = false;
  clearTimeout(problemTimer);
  problemTimer = setTimeout(() => ($("problem").hidden = true), 6000);
}

const ask = (method, params = {}) => invoke("ask", { method, params });
const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

function show(screen) {
  for (const id of ["start", "splitting", "mixer"]) $(id).hidden = id !== screen;
  const mixing = screen === "mixer";
  $("brand").hidden = mixing;
  for (const id of ["play", "place", "sidebarOn"]) $(id).hidden = !mixing;
}

// ---- start
async function home() {
  invoke("pause");
  invoke("ready", { cells: [], cell: 1 });
  song = line = wave = job = null;
  preview = false;
  resetPractice();
  show("start");
  requestAnimationFrame(ink);
  hello = await ask("hello").catch(() => hello); // a model may be downloaded now
  choices();
  try {
    const songs = await ask("songs");
    $("library").hidden = !songs.length;
    $("songs").replaceChildren(...songs.map((s) => {
      const item = document.createElement("li");
      const button = document.createElement("button");
      button.innerHTML = `<span></span><span class="length">${clock(s.seconds)}</span>`;
      button.firstChild.textContent = s.song;
      button.onclick = () => openSong(s.song);
      item.append(button);
      return item;
    }));
  } catch (code) {
    problem(message(code));
  }
}

// The drop area's picture, as the Mac app's InkView: the six stems' colours as waves laid over each other.
function ink() {
  const el = $("ink");
  if (!el.clientWidth) return;
  const { g, w, h } = canvas(el);
  const dark = matchMedia("(prefers-color-scheme: dark)").matches;
  g.globalCompositeOperation = dark ? "lighter" : "multiply";
  [0, 1, 2, 3, 4, 5].forEach((stem, k) => {
    g.globalAlpha = dark ? 0.45 : 0.6;
    g.fillStyle = COLORS[stem];
    g.beginPath();
    for (let x = 0; x < w; x += 5) {
      const place = x / w, p = place * 2 * Math.PI;
      const slow = Math.abs(Math.sin(p * (1.3 + k * 0.7) + k * 2.1) * Math.sin(p * (0.5 + k * 0.23) + k));
      const fast = 0.55 + 0.45 * Math.sin(p * (17 + k * 9) + k);
      const half = Math.max(1, slow * fast * Math.sqrt(Math.sin(place * Math.PI)) * h * 0.46);
      g.rect(x, h / 2 - half, 3.2, half * 2);
    }
    g.fill();
  });
}

// The split choices, where this computer can run them; the helper keeps them in its settings.
function choices() {
  const models = Object.fromEntries((hello?.models ?? []).map((m) => [m.id, m]));
  const settings = hello?.settings ?? {};
  const best = models["bs-roformer-sw"]?.available ? models["bs-roformer-sw"] : null;
  const kick = models.drumsep?.available ? models.drumsep : null;
  const lead = models["lead-rhythm"]?.available ? models["lead-rhythm"] : null;
  const chosen = best && settings.model === "bs-roformer-sw" ? "bs-roformer-sw" : "htdemucs_6s";
  $("models").hidden = !best;
  $("standard").setAttribute("aria-checked", chosen === "htdemucs_6s");
  $("best").setAttribute("aria-checked", chosen === "bs-roformer-sw");
  const personal = (what) => t(` Lisensi ${what} tidak diketahui, jadi pakai untuk keperluan pribadi saja.`,
                               ` The licence of ${what} is unknown, so keep it to personal use.`);
  if (best) {
    $("modelNote").textContent = chosen === "bs-roformer-sw"
      ? (best.slow ? t("Gitar, piano, drum, dan vokal lebih bersih, tetapi di komputer ini jauh lebih lambat: sekitar satu setengah kali panjang lagunya.",
                       "Cleaner guitar, piano, drums and vocals, but much slower on this computer: about one and a half times the song's length.")
                   : t("Gitar, piano, drum, dan vokal lebih bersih, tetapi lebih lambat.", "Cleaner guitar, piano, drums and vocals, but slower."))
        + (best.ready ? "" : t(" Unduhan 700 MB saat pertama kali dipakai.", " Downloads 700 MB the first time."))
        + personal(t("bobot model ini", "this model's weights"))
      : t("htdemucs_6s: cepat, dan bagian pertama sudah bisa didengar dalam beberapa detik.",
          "htdemucs_6s: quick, and the first part can be heard within seconds.");
  }
  const after = (slow, what) => slow
    ? t(`Setelah lagu selesai dipisahkan, ${what[0]} dalam beberapa menit di komputer ini, tanpa menghentikan lagu.`,
        `After a song is split, ${what[1]} in a few minutes on this computer, without stopping the song.`)
    : t(`Setelah lagu selesai dipisahkan, ${what[0]} dalam sekitar satu menit, tanpa menghentikan lagu.`,
        `After a song is split, ${what[1]} in about a minute, without stopping the song.`);
  $("kickChoice").hidden = !kick;
  $("kickOn").checked = !!settings.kick;
  if (kick) $("kickNote").textContent = after(kick.slow, ["kick dipisahkan dari drum", "the kick is split off the drums"])
    + (kick.ready ? "" : t(" Unduhan 437 MB saat pertama kali.", " Downloads 437 MB the first time.")) + personal("DrumSep");
  $("leadChoice").hidden = !lead;
  $("leadOn").checked = !!settings.lead;
  if (lead) $("leadNote").textContent = after(lead.slow, ["model AI memisahkan gitar melodi dari gitar ritem", "the AI model splits the lead off the rhythm guitar"])
    + (lead.ready ? "" : t(" Unduhan 337 MB saat pertama kali.", " Downloads 337 MB the first time."))
    + t(" Lisensinya belum pasti, jadi pakai untuk keperluan pribadi saja.", " Its licence is unverified, so keep it to personal use.");
}

async function setting(change) {
  try {
    await ask("save_settings", { change });
    if (hello) hello.settings = { ...hello.settings, ...change };
  } catch (code) {
    problem(message(code));
  }
  choices();
}

async function choose() {
  const path = await open({ multiple: false, filters: [{ name: "Audio", extensions: hello?.extensions ?? ["wav", "mp3", "flac", "m4a"] }] });
  if (path) start(ask("split", { path }));
}

function byUrl(event) {
  event.preventDefault();
  start(ask("split_url", { url: $("url").value.trim() }));
  $("url").value = "";
  $("urlgo").disabled = true;
}

// A song file dropped on the window, as on the Mac.
window.__TAURI__.webview.getCurrentWebview().onDragDropEvent(({ payload }) => {
  document.body.classList.toggle("dropping", payload.type === "enter" || payload.type === "over");
  if (payload.type === "drop" && payload.paths.length && !$("start").hidden) start(ask("split", { path: payload.paths[0] }));
});

async function start(asked) {
  try {
    job = await asked;
    follow();
  } catch (code) {
    problem(message(code));
  }
}

// ---- splitting: progress, and as soon as the first part is split the mixer plays it while the rest is split
const STAGES = {
  waiting: ["Menunggu", "Waiting"], downloading: ["Mengunduh audio", "Downloading audio"],
  ffmpeg: ["Mengunduh ffmpeg (sekali saja)", "Downloading ffmpeg (only once)"], reading: ["Membaca lagu", "Reading the song"],
  model: ["Menyiapkan model", "Preparing the model"], fetching: ["Mengunduh model (sekali saja)", "Downloading the model (only once)"],
  separating: ["Memisahkan stem", "Splitting stems"], saving: ["Menyimpan stem, ketukan, dan akor", "Saving stems, beats and chords"],
};

async function follow() {
  show("splitting");
  $("splitname").textContent = job.name;
  const mine = job.id;
  while (job?.id === mine && (job.state === "waiting" || job.state === "working")) {
    const stage = STAGES[job.stage] ? t(...STAGES[job.stage]) : job.stage;
    $("stage").textContent = `${stage} ${Math.round(job.progress * 100)}%`;
    $("progress").style.width = $("splitprogress").style.width = `${job.progress * 100}%`;
    if (job.preview?.ready.includes(true)) await listen(job.preview);
    await new Promise((r) => setTimeout(r, 400));
    if (job?.id !== mine) return; // gone home, or another split
    try { job = await ask("job", { id: mine }); } catch (code) { problem(message(code)); return home(); }
  }
  if (job?.id !== mine) return;
  if (job.state === "done") return preview ? finish(job.song) : openSong(job.song);
  if (job.state === "failed") problem(message(job.error));
  home();
}

async function listen(part) {
  ready = { cells: part.ready, cell: part.cell };
  await invoke("ready", ready);
  if (!preview) {
    family += 1;
    song = { song: job.name, folder: "", seconds: part.seconds, peaks: part.peaks, kick: false, lead: false, url: null };
    line = null;
    wave = null;
    try {
      // The preview has the six stems; no kick or lead yet.
      await invoke("load", { files: [...part.files, "", ""], beats: [], downbeat: 0, perBar: 4, speed: 100, family });
    } catch { song = null; return; } // not readable yet: stay on the progress screen
    preview = true;
    zoom = 1; viewStart = 0;
    invoke("seek", { time: 0 });
    enterMixer();
  } else if (part.peaks.length) {
    song.peaks = part.peaks;
    drawWaves();
  }
  $("note").hidden = false;
  $("note").textContent = t(`Bagian lain masih dipisahkan… ${Math.round(job.progress * 100)}%. Ketukan, akor, tempo, dan nada menyusul.`,
                            `Still splitting the rest… ${Math.round(job.progress * 100)}%. Beats, chords, speed and key come after.`);
  drawNotReady();
}

// The finished stems take over where the preview is, without a gap.
async function finish(name) {
  try {
    song = await ask("song", { song: name });
    line = await ask("view", { song: name }).catch(() => null);
    await load();
    ready = { cells: [], cell: 1 };
    await invoke("ready", ready);
    preview = false;
    $("note").textContent = t("Selesai. Stem-stemnya ada di ", "Finished. The stems are in ") + song.folder;
    enterMixer();
    loadWave(name);
  } catch (code) {
    problem(message(code));
  }
}

async function cancel() {
  if (job) await ask("cancel", { id: job.id }).catch(() => {});
  home();
}

// ---- opening a song
const files = () => practiceFiles ?? STEMS.map((stem) => ((stem === "kick" && !song.kick) || (stem === "lead" && !song.lead)) ? "" : `${song.folder}/${stem}.wav`);
const load = () => invoke("load", { files: files(), beats: line?.beats ?? [], downbeat: line?.downbeat ?? 0,
                                    perBar: line?.per_bar ?? 4, speed: practice.speed, family });

function resetPractice() {
  clearTimeout(practiceTimer);
  practiceGoal += 1;
  practice = { speed: 100, key: 0 };
  wanted = { speed: 100, key: 0 };
  practiceFiles = null;
}

async function openSong(name) {
  try {
    resetPractice();
    song = await ask("song", { song: name });
    line = await ask("view", { song: name }).catch(() => null);
    wave = null;
    family += 1;
    await load();
    preview = false;
    zoom = 1; viewStart = 0;
    $("note").hidden = true;
    enterMixer();
    loadWave(name);
  } catch (code) {
    problem(message(code));
    home();
  }
}

async function loadWave(name) {
  const detail = await ask("wave", { song: name }).catch(() => null);
  if (detail && song?.song === name) { wave = detail; drawWaves(); }
}

function enterMixer() {
  show("mixer");
  $("title").textContent = song.song;
  $("link").hidden = !song.url;
  if (song.url) { $("link").href = song.url; $("link").textContent = song.url; $("link").title = song.url; }
  $("back").textContent = preview ? word("split.cancel") : word("back");
  $("splitmeter").hidden = !preview;
  $("sidebar").hidden = !sidebarOn;
  lanes();
  controls();
  keyView();
  practiceView();
  chordView();
  applyLevels();
  requestAnimationFrame(redraw);
}

// ---- the tracks
function lanes() {
  const shown = LANES.filter((i) => (i !== 6 || song.kick) && (i !== 7 || song.lead));
  $("lanes").replaceChildren(...shown.map((i) => {
    const track = document.createElement("div");
    track.className = "track stem";
    track.dataset.stem = i;
    track.style.setProperty("--tint", COLORS[i]);
    track.innerHTML = `<div class="controls">
        <div class="line"><span class="name"></span><span class="grow"></span>
          <button class="switch mute"></button><button class="switch solo">Solo</button></div>
        <input class="level" type="range" min="0" max="1.5" step="0.01">
      </div><div class="content"><canvas></canvas></div>`;
    const label = track.querySelector(".name");
    label.textContent = name(i);
    label.style.color = COLORS[i];
    track.querySelector(".mute").textContent = t("Bisukan", "Mute");
    track.querySelector(".mute").onclick = () => { toggle(muted, i); applyLevels(); };
    track.querySelector(".solo").onclick = () => { toggle(soloed, i); applyLevels(); };
    const level = track.querySelector(".level");
    level.value = levels[i];
    level.style.accentColor = COLORS[i];
    level.setAttribute("aria-label", `Volume: ${name(i)}`);
    level.oninput = () => { levels[i] = Number(level.value); applyLevels(); };
    seekable(track.querySelector(".content"));
    return track;
  }));
}

const toggle = (set, i) => (set.has(i) ? set.delete(i) : set.add(i));
const heard = (i) => (soloed.size ? soloed.has(i) : !muted.has(i));

function applyLevels() {
  for (let i = 0; i < 8; i++) invoke("mix", { source: i, level: levels[i], on: heard(i) });
  invoke("mix", { source: CLICK, level: levels[CLICK], on: clickOn });
  invoke("mix", { source: CUE, level: levels[CUE], on: false }); // the cue voice comes with cues
  for (const track of document.querySelectorAll(".track.stem")) {
    const i = Number(track.dataset.stem);
    track.classList.toggle("off", !heard(i));
    track.querySelector(".mute").classList.toggle("on", muted.has(i));
    track.querySelector(".solo").classList.toggle("on", soloed.has(i));
  }
  $("clickOn").classList.toggle("on", clickOn);
  $("countIn").classList.toggle("on", countIn);
}

function controls() {
  const noBeats = !line?.beats?.length || preview;
  $("clickOn").disabled = $("countIn").disabled = noBeats;
  $("gridOn").checked = gridOn;
  $("zoomOut").disabled = zoom <= 1;
  $("zoomIn").disabled = zoom >= maxZoom();
  $("fit").disabled = zoom <= 1;
  $("pan").disabled = zoom <= 1;
  $("zoomText").textContent = zoom < 10 ? `${zoom.toFixed(1)}×` : `${Math.round(zoom)}×`;
  const s = song?.seconds ?? 1;
  $("pan").max = Math.max(0.001, s - s / zoom);
  $("pan").value = viewStart;
  $("zoomOut").title = t("Perkecil (-)", "Zoom out (-)");
  $("zoomIn").title = t("Perbesar (=)", "Zoom in (=)");
  $("zoomOut").setAttribute("aria-label", $("zoomOut").title);
  $("zoomIn").setAttribute("aria-label", $("zoomIn").title);
}

// The part of the song across the tracks, as the Mac app's TimeWindow.
const seconds = () => Math.max(song?.seconds ?? 1, 0.1);
const span = () => seconds() / zoom;
const xOf = (time, w) => ((time - viewStart) / span()) * w;
const timeOf = (x, w) => viewStart + (x / Math.max(w, 1)) * span();
const maxZoom = () => Math.max(1, (song?.seconds ?? 1) / 4); // at most four seconds across the tracks
const width = () => $("ruler").clientWidth;

function zoomTo(level, around) {
  if (!song) return;
  const anchor = around ?? state.position;
  const place = (anchor - viewStart) / span();
  zoom = Math.min(Math.max(1, level), maxZoom());
  pan(anchor - (place >= 0 && place <= 1 ? place : 0.5) * span());
}

function pan(start) {
  const s = seconds();
  viewStart = Math.min(Math.max(0, start), Math.max(0, s - s / zoom));
  controls();
  redraw();
}

function fit() { zoom = 1; pan(0); }

// Pages the tracks along so `time` stays in view.
function reveal(time) {
  if (zoom <= 1) return;
  if (time < viewStart || time > viewStart + span() * 0.92) pan(time - span() * 0.08);
}

function seek(time) {
  if (!song) return;
  time = Math.min(Math.max(0, time), song.seconds);
  invoke("seek", { time });
  state.position = time;
  reveal(time);
  playhead();
  if (preview && job) ask("focus", { id: job.id, seconds: time }).catch(() => {}); // split that part next
}

// Clicking a track moves the song there; dragging a zoomed-in track moves the view along.
function seekable(content) {
  content.addEventListener("pointerdown", (down) => {
    if (down.button !== 0 || down.target.closest("button")) return; // a cue's flag jumps to its cue
    const box = content.getBoundingClientRect();
    const from = viewStart;
    let dragged = false;
    content.setPointerCapture(down.pointerId);
    content.onpointermove = (move) => {
      if (Math.abs(move.clientX - down.clientX) < 4 || zoom <= 1) return;
      dragged = true;
      content.style.cursor = "grabbing";
      pan(from - ((move.clientX - down.clientX) / Math.max(box.width, 1)) * span());
    };
    content.onpointerup = (up) => {
      content.onpointermove = content.onpointerup = null;
      content.style.cursor = "";
      if (!dragged) seek(timeOf(up.clientX - box.left, box.width));
    };
  });
}

// Pinching (Ctrl and the wheel) zooms around the pointer; a sideways wheel moves along.
$("board").addEventListener("wheel", (e) => {
  if (!song) return;
  const box = $("ruler").getBoundingClientRect();
  if (e.ctrlKey) {
    e.preventDefault();
    zoomTo(zoom * Math.exp(-e.deltaY * 0.01), timeOf(e.clientX - box.left, box.width));
  } else if (zoom > 1 && (Math.abs(e.deltaX) > Math.abs(e.deltaY) || e.shiftKey)) {
    e.preventDefault();
    const delta = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
    pan(viewStart + (delta / Math.max(box.width, 1)) * span());
  }
}, { passive: false });

// ---- drawing
function canvas(el) {
  const scale = window.devicePixelRatio || 1;
  const w = el.clientWidth, h = el.clientHeight;
  if (el.width !== Math.round(w * scale) || el.height !== Math.round(h * scale)) {
    el.width = Math.round(w * scale);
    el.height = Math.round(h * scale);
  }
  const g = el.getContext("2d");
  g.setTransform(scale, 0, 0, scale, 0, 0);
  g.clearRect(0, 0, w, h);
  return { g, w, h };
}
const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const font = (size) => `${size}px "Segoe UI Variable Text", "Segoe UI", system-ui, sans-serif`;

function redraw() {
  if (!song) return;
  drawWaves();
  drawRuler();
  drawGrid();
  drawNotReady();
  rail();
  playhead();
}

function peaksOf(i) {
  if (wave?.peaks?.[i]?.length) return wave.peaks[i];
  return song.peaks?.[i] ?? [];
}

function drawWaves() {
  if (!song) return;
  const top = Math.max(0.05, ...(song.peaks ?? []).map((p) => (p.length ? Math.max(...p) : 0)));
  for (const track of document.querySelectorAll(".track.stem")) {
    const i = Number(track.dataset.stem);
    const { g, w, h } = canvas(track.querySelector("canvas"));
    const peaks = peaksOf(i);
    if (!peaks.length) continue;
    const middle = h / 2, perSecond = peaks.length / seconds();
    g.fillStyle = COLORS[i];
    g.beginPath();
    for (let x = 0; x < w; x += 3) {
      const from = timeOf(x, w) * perSecond, to = timeOf(x + 3, w) * perSecond;
      if (to <= 0 || from >= peaks.length) continue;
      const first = Math.min(peaks.length - 1, Math.max(0, Math.floor(from)));
      const last = Math.max(first, Math.min(peaks.length - 1, Math.ceil(to) - 1));
      let peak = 0;
      for (let k = first; k <= last; k++) peak = Math.max(peak, peaks[k]);
      const half = Math.max(0.6, (peak / top) * middle * 0.92);
      g.rect(x, middle - half, 2, half * 2);
    }
    g.fill();
  }
}

// The beats inside the view, thinned out so lines stay at least `spacing` apart (the Mac app's gridMarks).
function gridMarks(w, spacing) {
  const beats = line?.beats ?? [];
  if (beats.length < 2 || w <= 0) return [];
  const perBar = Math.max(1, line.per_bar);
  const beat = ((beats[beats.length - 1] - beats[0]) / (beats.length - 1) / span()) * w;
  let every = 1;
  while (beat * perBar * every < spacing && every < 1024) every *= 2;
  const marks = [];
  const lower = (time) => { let lo = 0, hi = beats.length; while (lo < hi) { const m = (lo + hi) >> 1; if (beats[m] < time) lo = m + 1; else hi = m; } return lo; };
  const first = Math.max(0, lower(viewStart) - 1), last = Math.min(beats.length, lower(viewStart + span()) + 1);
  for (let k = first; k < last; k++) {
    const step = k - line.downbeat, x = xOf(beats[k], w);
    if (((step % perBar) + perBar) % perBar === 0) {
      const bar = Math.floor(step / perBar);
      if (bar % every === 0) marks.push({ x, bar: bar + 1 });
    } else if (beat >= spacing) {
      marks.push({ x, bar: null });
    }
  }
  return marks;
}

function drawRuler() {
  const { g, w, h } = canvas($("ruler"));
  const ink = css("--ink"), muted = css("--muted");
  g.font = font(10);
  g.textBaseline = "top";
  let lastLabel = -Infinity;
  for (const mark of gridMarks(w, 4)) {
    if (mark.bar !== null) {
      g.fillStyle = ink;
      g.fillRect(mark.x, h * 0.28, 1.5, h * 0.44);
      if (mark.bar >= 1 && mark.x - lastLabel >= 28 && mark.x + 3 < w) {
        g.fillStyle = muted;
        g.fillText(String(mark.bar), mark.x + 3, 2);
        lastLabel = mark.x;
      }
    } else {
      g.fillStyle = muted;
      g.fillRect(mark.x, h * 0.42, 1, h * 0.16);
    }
  }
  // Tempo marks where the tempo changes, as in a score, once there is room for them.
  g.textBaseline = "bottom";
  g.fillStyle = muted;
  let lastTempo = -Infinity;
  for (const mark of line?.tempos ?? []) {
    const x = xOf(mark.t, w);
    if (x < -40 || x >= w || x - lastTempo < 44) continue;
    g.fillText(`♩${Math.round(mark.bpm)}`, Math.max(0, x) + 3, h - 2);
    lastTempo = x;
  }
}

function drawGrid() {
  const { g, w, h } = canvas($("grid"));
  if (!gridOn) return;
  for (const mark of gridMarks(w, 6)) {
    g.fillStyle = mark.bar !== null ? css("--grid-bar") : css("--grid-beat");
    g.fillRect(mark.x, 0, 1, h);
  }
}

// Hatches the parts of the song that are not split yet.
function drawNotReady() {
  const { g, w, h } = canvas($("notready"));
  if (!preview) return;
  ready.cells.forEach((done, k) => {
    if (done) return;
    const x = Math.max(0, xOf(k * ready.cell, w));
    const cellWidth = Math.min(xOf((k + 1) * ready.cell, w), w) - x;
    if (cellWidth <= 0) return;
    g.save();
    g.fillStyle = css("--board");
    g.globalAlpha = 0.75;
    g.fillRect(x, 0, cellWidth, h);
    g.globalAlpha = 1;
    g.beginPath();
    g.rect(x, 0, cellWidth, h);
    g.clip();
    g.strokeStyle = css("--hatch");
    g.beginPath();
    for (let step = -h; step < cellWidth; step += 9) { g.moveTo(x + step, h); g.lineTo(x + step + h, 0); }
    g.stroke();
    g.restore();
  });
}

function rail() {
  const cues = line?.cues ?? [];
  const w = width(), end = seconds();
  const now = cueAt(state.position);
  $("rail").replaceChildren(...cues.flatMap((cue, k) => {
    const until = k + 1 < cues.length ? cues[k + 1].t : end;
    if (until <= viewStart || cue.t >= viewStart + span()) return [];
    // A section that began off screen keeps its name at the left edge.
    const left = Math.max(0, xOf(cue.t, w)), right = Math.min(w, xOf(until, w));
    const flag = document.createElement("button");
    flag.textContent = `${k + 1} ${cue.name}`;
    flag.title = cue.name;
    flag.className = (cue.t < viewStart ? "cont" : "") + (k === now ? " now" : "");
    flag.style.left = `${left}px`;
    flag.style.width = `${Math.max(2, right - left)}px`;
    flag.onclick = () => seek(cue.t - EDGE);
    return [flag];
  }));
}

function cueAt(time) {
  const cues = line?.cues ?? [];
  let found = -1;
  cues.forEach((cue, k) => { if (cue.t <= time + EDGE) found = k; });
  return found;
}

function playhead() {
  const w = width(), x = xOf(state.position, w);
  $("playhead").hidden = x < 0 || x > w;
  $("playhead").style.left = `calc(var(--controls) + ${Math.min(w - 1.5, x)}px)`;
}

// ---- the toolbar: play, and where the song is
function place() {
  const beats = line?.beats ?? [];
  const perBar = Math.max(1, line?.per_bar ?? 4);
  let beat = -1;
  for (let lo = 0, hi = beats.length - 1; lo <= hi;) {
    const m = (lo + hi) >> 1;
    if (beats[m] <= state.position + EDGE) { beat = m; lo = m + 1; } else hi = m - 1;
  }
  const step = beat - (line?.downbeat ?? 0);
  const lit = state.count > 0 ? state.count - 1 : beat < 0 ? -1 : ((step % perBar) + perBar) % perBar;
  const lights = $("lights");
  const wanted = beats.length ? perBar : 0;
  if (lights.children.length !== wanted) {
    lights.replaceChildren(...Array.from({ length: wanted }, () => document.createElement("i")));
  }
  [...lights.children].forEach((light, k) => light.classList.toggle("lit", k === lit));
  $("clock").textContent = `${clock(state.position)} / ${clock(song.seconds)}`;
  let where = "";
  if (state.count > 0) where = `${t("Hitungan", "Count")} ${state.count}`;
  else if (beats.length && step >= 0) {
    where = `Bar ${Math.floor(step / perBar) + 1}`;
    const tempos = line.tempos ?? [];
    const mark = [...tempos].reverse().find((m) => m.t <= state.position + EDGE + 0.05) ?? tempos[0];
    if (mark) where += ` · ♩ ${Math.round(mark.bpm)}`;
  }
  $("where").textContent = where;
  $("hourglass").hidden = !(state.waiting && state.playing);
  $("hourglass").title = t("Menunggu bagian ini dipisahkan", "Waiting for this part to be split");
  $("play").textContent = state.playing ? `❚❚  ${t("Jeda", "Pause")}` : `▶  ${t("Putar", "Play")}`;
  $("play").title = t("Putar atau jeda (Spasi)", "Play or pause (Space)");
}

function togglePlay() {
  if (!song) return;
  if (state.playing) invoke("pause");
  else if (state.outputs === 0) problem(message("output"));
  else invoke("play", { countIn: countIn && !!line?.beats?.length });
}

async function tick() {
  if (song && !$("mixer").hidden) {
    state = await invoke("status");
    place();
    if (state.playing) reveal(state.position);
    playhead();
    const now = cueAt(state.position);
    if (now !== tick.cue) { tick.cue = now; rail(); }
    const beat = beatAt(state.position), chord = chordAt(state.position);
    if (beat !== tick.beat || chord !== tick.chord) { tick.beat = beat; tick.chord = chord; chordView(); }
  }
  requestAnimationFrame(tick);
}

// ---- speed and key: the old version plays on until the new one is ready (the Mac app's want and prepare)
function want(speed = wanted.speed, key = wanted.key) {
  if (preview || !song) return;
  wanted = { speed: Math.min(Math.max(speed, 50), 125), key: Math.min(Math.max(key, -6), 6) };
  practiceView();
  clearTimeout(practiceTimer);
  const goal = ++practiceGoal, asked = { ...wanted }, name = song.song;
  practiceTimer = setTimeout(async () => {
    try {
      for (;;) {
        const reply = await ask("practice", { song: name, speed: asked.speed, key: asked.key });
        if (goal !== practiceGoal || song?.song !== name) return;
        if (reply.state === "failed") throw "practice";
        if (reply.state === "ready") {
          const view = await ask("view", { song: name, key: asked.key });
          if (goal !== practiceGoal || song?.song !== name) return;
          practiceFiles = asked.speed === 100 && asked.key === 0 ? null : reply.files;
          practice = asked;
          line = view;
          family += 1; // other audio: a short crossfade, not a cut
          await load();
          note(t("Tempo dan nada siap.", "The new speed and key are ready."));
          keyView(); practiceView(); chordView(); controls(); redraw();
          return;
        }
        note(`${t("Menyiapkan tempo dan nada… ", "Preparing the new speed and key… ")}${Math.round(reply.progress * 100)}%`);
        await new Promise((r) => setTimeout(r, 300));
      }
    } catch (code) {
      if (goal !== practiceGoal) return;
      wanted = { ...practice };
      practiceView();
      note(message(code));
    }
  }, 450);
}

function note(text) {
  $("note").hidden = !text;
  $("note").textContent = text;
}

function practiceView() {
  $("practice").hidden = $("fixChord").hidden = preview;
  $("chords").hidden = preview;
  $("speedText").textContent = `${wanted.speed}%`;
  $("slower").disabled = wanted.speed <= 50;
  $("faster").disabled = wanted.speed >= 125;
  $("lower").disabled = wanted.key <= -6;
  $("higher").disabled = wanted.key >= 6;
  const shift = wanted.key === 0 ? "" : (wanted.key > 0 ? `+${wanted.key}` : `${wanted.key}`);
  // The letter is the key being heard; while a new one is prepared, only the shift changes.
  if (line?.key_letter && wanted.key === practice.key) {
    const mode = line.key_mode === "minor" ? "minor" : t("mayor", "major");
    $("keyText").textContent = `${line.key_letter} ${mode}${shift ? ` (${shift})` : ""}`;
  } else {
    $("keyText").textContent = shift || "0";
  }
  $("normal").hidden = wanted.speed === 100 && wanted.key === 0;
  $("slower").title = $("faster").title = t("[ dan ] mengubah tempo", "[ and ] change the speed");
}

// ---- beats, chords and cues, changed through the helper (the Mac app's edit)
async function edit(action, params = {}) {
  if (!song || preview) return;
  const slow = action.startsWith("detect");
  if (slow) { busy = true; fixView(); note(t("Menganalisis lagu…", "Listening to the song…")); }
  try {
    const view = await ask("edit", { song: song.song, action, key: practice.key, at: state.position, ...params });
    if (!song) return;
    line = view;
    await load();
    keyView(); practiceView(); chordView(); controls(); redraw();
    if (slow) note(view.beats?.length ? "" : t("Ketukan tidak ditemukan.", "No beat found."));
  } catch (code) {
    note(message(code));
  }
  if (slow) { busy = false; fixView(); }
}

// ---- the chords: now and next, their guitar shapes, and eight bars with a cell per beat
function beatAt(time) {
  const beats = line?.beats ?? [];
  let beat = -1;
  for (let lo = 0, hi = beats.length - 1; lo <= hi;) {
    const m = (lo + hi) >> 1;
    if (beats[m] <= time + EDGE) { beat = m; lo = m + 1; } else hi = m - 1;
  }
  return beat;
}

function chordAt(time) {
  const chords = line?.chords ?? [];
  let found = -1;
  for (let k = 0; k < chords.length && chords[k].t <= time + EDGE; k++) found = k;
  return found;
}

function chordView() {
  if (!song || preview) return;
  const chords = line?.chords ?? [];
  const index = Math.max(0, chordAt(state.position));
  for (const [nameEl, shapeEl, k] of [["nowName", "nowShape", index], ["nextName", "nextShape", index + 1]]) {
    const chord = chords[k];
    $(nameEl).textContent = chord?.name ?? "";
    shape($(shapeEl), chord?.frets?.length === 6 ? chord.frets : null);
  }
  const perBar = Math.max(1, line?.per_bar ?? 4), downbeat = line?.downbeat ?? 0;
  const beat = beatAt(state.position);
  const bar = beat < downbeat ? 0 : Math.floor((beat - downbeat) / perBar);
  const page = Math.floor(bar / 8);
  const cells = line?.cells ?? [];
  $("chart").replaceChildren(...[0, 4].map((offset) => {
    const row = document.createElement("div");
    row.className = "row";
    for (let b = page * 8 + offset; b < page * 8 + offset + 4; b++) {
      const measure = document.createElement("div");
      measure.className = "bar";
      for (let step = 0; step < perBar; step++) {
        const k = b * perBar + step, cell = cells[k], at = k + downbeat;
        const button = document.createElement("button");
        button.textContent = cell?.name ?? "";
        button.className = [cell ? (cell.fresh ? "fresh" : "old") : "none", beat === at ? "now" : ""].join(" ");
        button.disabled = !cell;
        button.style.zIndex = String(16 - step); // a long name may run over the next beat
        button.setAttribute("aria-label", `Bar ${b + 1}, ${step + 1} ${cell?.name ?? ""}`);
        button.onclick = () => line?.beats?.[at] !== undefined && seek(line.beats[at] - EDGE);
        measure.append(button);
      }
      row.append(measure);
    }
    return row;
  }));
  fixView();
}

// A chord's shape on the guitar's neck, as the Mac app's GuitarShape.
function shape(el, frets) {
  const { g } = canvas(el);
  if (!frets) return;
  const ink = css("--ink");
  const used = frets.filter((f) => f > 0);
  const top = (used.length ? Math.max(...used) : 0) <= 4 ? 1 : Math.min(...used);
  const x = (string) => 16 + string * 14, y = (fret) => 18 + fret * 18;
  g.strokeStyle = ink;
  g.fillStyle = ink;
  g.lineWidth = 1;
  g.beginPath();
  for (let s = 0; s < 6; s++) { g.moveTo(x(s), y(0)); g.lineTo(x(s), y(4)); }
  for (let f = 0; f < 5; f++) { g.moveTo(x(0), y(f)); g.lineTo(x(5), y(f)); }
  g.stroke();
  g.font = font(11);
  g.textAlign = "center";
  g.textBaseline = "middle";
  if (top === 1) g.fillRect(x(0) - 0.5, y(0) - 3, 71, 4);
  else g.fillText(String(top), 96, y(0.5));
  frets.forEach((fret, s) => {
    if (fret > 0) { g.beginPath(); g.arc(x(s), y(fret - top + 0.5), 5.5, 0, Math.PI * 2); g.fill(); }
    else g.fillText(fret === 0 ? "○" : "×", x(s), 7);
  });
}

// The sidebar's Fix the chords: the chord at this point.
function fixView() {
  const chords = line?.chords ?? [];
  const index = chordAt(state.position);
  const chord = chords[Math.max(0, index)];
  const letters = line?.letters ?? [];
  if (document.activeElement !== $("chordRoot")) {
    $("chordRoot").replaceChildren(new Option("–", "-1"), ...letters.map((l, k) => new Option(l, String(k))));
    $("chordRoot").value = String(chord?.root ?? -1);
  }
  const kinds = [["", t("mayor", "major")], ["m", "minor"], ["7", "7"], ["maj7", "maj7"], ["m7", "m7"],
                 ["sus4", "sus4"], ["dim", "dim"], ["5", "5 (power)"]];
  if (document.activeElement !== $("chordKind")) {
    $("chordKind").replaceChildren(...kinds.map(([code, title]) => new Option(title, code)));
    $("chordKind").value = chord?.kind ?? "";
  }
  $("chordKind").disabled = chord?.root == null;
  $("removeChord").disabled = index < 1;
  $("detectChords").disabled = busy;
}

function setChord() {
  const root = Number($("chordRoot").value);
  edit("set_chord", { root: root < 0 ? null : root, kind: $("chordKind").value });
}

// ---- the sidebar: the key and scale
function keyView() {
  const scale = line?.scale;
  const mode = (m) => (m === "minor" ? "minor" : t("mayor", "major"));
  const fret = (f) => (f === 0 ? t("lepas (atau fret 12)", "open (or fret 12)") : `fret ${f}`);
  $("keyName").textContent = scale ? `${scale.notes[0]} ${mode(scale.mode)}` : "";
  $("nokey").hidden = !!scale;
  const rows = scale ? [
    [t("Tangga nada", "Scale"), scale.notes.join(" ")],
    [t("Pentatonik", "Pentatonic"), scale.pentatonic.join(" ")],
    [t("Relatif", "Relative"), `${scale.relative} ${mode(scale.relative_mode)}${t(" (nada sama)", " (same notes)")}`],
    [t("Nada dasar", "Root"), t(`senar E rendah ${fret(scale.low_e)}, senar A ${fret(scale.a_string)}`,
                                `low E string ${fret(scale.low_e)}, A string ${fret(scale.a_string)}`)],
    [t("Kotak 1", "Box 1"), t(`pentatonik minor mulai ${fret(scale.box)}`, `minor pentatonic starts at ${fret(scale.box)}`)],
  ] : [];
  $("scale").replaceChildren(...rows.flatMap(([title, value]) => {
    const dt = document.createElement("dt"), dd = document.createElement("dd");
    dt.textContent = title;
    dd.textContent = value;
    return [dt, dd];
  }));
  const letters = line?.letters ?? [];
  $("keyRoot").replaceChildren(...(scale ? [] : [new Option("–", "-1")]), ...letters.map((l, k) => new Option(l, String(k))));
  $("keyRoot").value = String(scale?.root ?? -1);
  $("keyMode").value = scale?.mode ?? "major";
  // While a new key is prepared, the letters are the old one's.
  $("keyRoot").disabled = $("keyMode").disabled = preview || !letters.length || wanted.key !== practice.key;
}

function setKey() {
  const root = Number($("keyRoot").value);
  if (root >= 0) edit("set_key", { root, mode: $("keyMode").value });
}

// ---- wiring
$("choose").onclick = choose;
$("byurl").onsubmit = byUrl;
$("url").oninput = () => ($("urlgo").disabled = !$("url").value.trim());
$("standard").onclick = () => setting({ model: "htdemucs_6s" });
$("best").onclick = () => setting({ model: "bs-roformer-sw" });
$("kickOn").onchange = () => setting({ kick: $("kickOn").checked });
$("leadOn").onchange = () => setting({ lead: $("leadOn").checked });
$("cancel").onclick = cancel;
$("back").onclick = () => (preview ? cancel() : home());
$("play").onclick = togglePlay;
$("clickOn").onclick = () => { clickOn = !clickOn; applyLevels(); };
$("countIn").onclick = () => { countIn = !countIn; applyLevels(); };
$("clickLevel").oninput = () => { levels[CLICK] = Number($("clickLevel").value); applyLevels(); };
$("zoomOut").onclick = () => zoomTo(zoom * 0.5);
$("zoomIn").onclick = () => zoomTo(zoom * 2);
$("fit").onclick = fit;
$("pan").oninput = () => pan(Number($("pan").value));
$("gridOn").onchange = () => { gridOn = $("gridOn").checked; drawGrid(); };
$("keyRoot").onchange = setKey;
$("slower").onclick = () => want(wanted.speed - 5);
$("faster").onclick = () => want(wanted.speed + 5);
$("lower").onclick = () => want(wanted.speed, wanted.key - 1);
$("higher").onclick = () => want(wanted.speed, wanted.key + 1);
$("normal").onclick = () => want(100, 0);
$("chordRoot").onchange = setChord;
$("chordKind").onchange = setChord;
$("newChord").onclick = () => edit("new_chord");
$("removeChord").onclick = () => edit("remove_chord");
$("detectChords").onclick = () => edit("detect_chords");
$("keyMode").onchange = setKey;
$("sidebarOn").onclick = () => { sidebarOn = !sidebarOn; $("sidebar").hidden = !sidebarOn; requestAnimationFrame(redraw); };
seekable(document.querySelector(".track.tempo .content"));
seekable(document.querySelector(".track.cues .content"));
document.addEventListener("keydown", (e) => {
  if (e.target.matches("input[type=url], input[type=text], select") || e.metaKey || e.altKey || e.ctrlKey) return;
  if (!song || $("mixer").hidden) return;
  const keys = {
    " ": togglePlay, Enter: () => seek(0), m: () => $("clickOn").disabled || $("clickOn").click(),
    "[": () => want(wanted.speed - 5), "]": () => want(wanted.speed + 5),
    "=": () => zoomTo(zoom * 2), "+": () => zoomTo(zoom * 2), "-": () => zoomTo(zoom * 0.5), "0": fit,
    g: () => { gridOn = !gridOn; $("gridOn").checked = gridOn; drawGrid(); },
  };
  const action = keys[e.key.length === 1 ? e.key.toLowerCase() : e.key];
  if (action) { e.preventDefault(); action(); }
});
new ResizeObserver(() => song && redraw()).observe($("board"));
new ResizeObserver(() => !$("start").hidden && ink()).observe($("ink"));

(async () => {
  try {
    hello = await ask("hello");
    lang = hello.settings.lang ?? (navigator.language.startsWith("id") ? "id" : "en");
  } catch (code) {
    problem(message(code));
  }
  translate();
  home();
  tick();
})();
