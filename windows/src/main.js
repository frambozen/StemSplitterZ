// StemSplitterZ's window, laid out as the Mac app's (MixerView.swift): the helper splits (ask), the engine plays (invoke).
const { invoke } = window.__TAURI__.core;
const { open } = window.__TAURI__.dialog;

// What goes wrong in the page goes to the app's log too (%LOCALAPPDATA%\StemSplitterZ\StemSplitterZ.log).
const logProblem = (level, text) => invoke("log_problem", { level, text: String(text) }).catch(() => {});
window.addEventListener("error", (e) =>
  logProblem("ERROR", `${e.message} (${e.filename?.split("/").pop()}:${e.lineno}:${e.colno})\n${e.error?.stack ?? ""}`));
window.addEventListener("unhandledrejection", (e) =>
  logProblem("WARNING", `unhandled: ${e.reason?.stack ?? e.reason}`));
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
let loop = null;          // the section looped: [start, end] in seconds
let voiceOn = false;      // cues announced a bar ahead
const voices = {};        // a cue's voice file, by its name (spoken) or its take (recorded)
let tempoPoint = null;    // a new tempo being set by hand: { bar, t, bpm, until }
let previewTimer = null;
let taps = [], tapTimer = null;
let recorder = null, recordingCue = null;
const CODES = [...STEMS, "click", "cue"]; // how the settings name each source's outputs
let routes = {};          // a source's outputs, where not 1-2
let devices = [], deviceChoice = "", openDevice = null, seenChanges = -1, outputs = 0;
let splittingKick = false, splittingGuitar = false, kickProgress = null, leadProgress = null;
let guitarBy = "model", testTimer = null;
let tabs = {}, tabStem = "lead", tabTuning = {}, tabJob = null, tabPick = null, tabTyped = null, tabHistory = [], tabSaveTimer = null;
let clip = null, clipFile = null, previewingClip = false, loopBeforeClip = null, clipTimer = null;

// ---- words, in English and Indonesian, as the Mac app has them
const WORDS = {
  "setup.title": ["Mesin pemisah belum siap", "The splitting engine isn't ready"],
  "setup.what": ["Pasang StemSplitterZ lagi, lalu buka aplikasinya kembali.", "Install StemSplitterZ again, then open the app again."],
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
  "cue.add": ["Tambah", "Add"],
  "cue.loop": ["Ulangi", "Loop"],
  "cue.voice": ["Suara", "Voice"],
  "tempo.to": ["sampai bar", "to bar"],
  "fix.beat": ["Perbaiki ketukan", "Fix the beat"],
  "fix.unsure": ["Ketukan lagu ini kurang jelas, jadi kliknya mungkin meleset.", "This song's beat is hard to hear, so the click may be off."],
  "fix.half": ["½ tempo", "Half tempo"],
  "fix.double": ["2× tempo", "Double tempo"],
  "fix.halfHere": ["½ di bagian ini", "½ here"],
  "fix.doubleHere": ["2× di bagian ini", "2× here"],
  "fix.bars": ["Bar", "Bars"],
  "fix.set": ["Atur tempo", "Set tempo"],
  "fix.even": ["Ratakan", "Even out"],
  "fix.section": ["Bagian di playhead", "Section at playhead"],
  "fix.undo": ["Urungkan", "Undo"],
  "fix.one": ["Ini ketukan 1", "This is beat 1"],
  "fix.tap": ["Ketuk tempo", "Tap tempo"],
  "fix.perBar": ["Birama", "Time signature"],
  "guitar": ["Gitar melodi dan ritem", "Guitar lead and rhythm"],
  "guitar.merge": ["Gabungkan menjadi satu gitar", "Merge into one guitar"],
  "guitar.again": ["Kurang bersih? Pisahkan lagi:", "Not clean enough? Split again:"],
  "guitar.model": ["Model AI", "AI model"],
  "outputs": ["Output audio", "Audio outputs"],
  "outputs.all": ["Semua ke 1–2", "Everything to 1–2"],
  "outputs.test": ["Tes output", "Test outputs"],
  "tab.find": ["Cari tab online", "Find tab online"],
  "fix.chords": ["Perbaiki akor", "Fix the chords"],
  "fix.here": ["Akor di posisi ini", "Chord at this point"],
  "fix.new": ["Mulai akor baru di sini", "Start a new chord here"],
  "fix.remove": ["Hapus akor ini", "Remove this chord"],
  "fix.detect": ["Deteksi ulang", "Detect again"],
  "shortcuts": ["Pintasan: Spasi putar, Enter kembali ke awal, C tambah cue, Alt-klik trek untuk membuat klip nada, 1–9 lompat ke cue, L ulangi bagian, M klik, V suara cue, T ketuk tempo, [ dan ] ubah tempo, = dan - perbesar atau perkecil, 0 seluruh lagu, G garis ketukan, R tambah cue dan rekam suaranya, Alt-klik trek metronom untuk tempo baru dari bar itu. Klik trek atau akor untuk pindah ke sana; seret untuk menggeser saat diperbesar.",
                "Shortcuts: Space plays, Enter goes back to the start, C adds a cue, Alt-click a track for a tone clip, 1–9 jump to a cue, L loops the section, M toggles the click, V toggles the cue voice, T taps the tempo, [ and ] change speed, = and - zoom in and out, 0 shows the whole song, G toggles the grid, R adds a cue and records its voice, Alt-click the metronome track for a new tempo from that bar. Click a track or a chord to go there; drag to move along when zoomed in."],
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
  $("saveMix").textContent = t("Simpan mix ini", "Save this mix");
  const windows = navigator.userAgent.includes("Windows");
  $("showFolder").textContent = windows ? t("Buka di Explorer", "Show in Explorer") : t("Buka di Finder", "Show in Finder");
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

// A problem, said in the screen it happened on, as the Mac app's Warning; it goes with the next screen.
function problem(text) {
  const where = $("mixer").hidden ? $("startWarning") : $("mixWarning");
  where.textContent = text;
  where.hidden = false;
}

const ask = (method, params = {}) => invoke("ask", { method, params });
const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

function show(screen) {
  if (screen !== (["setup", "start", "splitting", "mixer"].find((id) => !$(id).hidden))) {
    $("startWarning").hidden = $("mixWarning").hidden = true;
  }
  for (const id of ["setup", "start", "splitting", "mixer"]) $(id).hidden = id !== screen;
  const mixing = screen === "mixer";
  $("brand").hidden = mixing;
  for (const id of ["play", "place", "sidebarOn", "saveMix", "showFolder"]) $(id).hidden = !mixing;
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
  cudaView();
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

// GPU support, downloaded once (PyTorch's CUDA build for an NVIDIA card, DirectML for an AMD or Intel one); the
// splitting engine starts again to take it in.
let cudaWatching = false;
async function cudaView() {
  const offer = await ask("cuda").catch(() => null);
  $("cudaOffer").hidden = !offer || !(offer.wanted || offer.state === "working");
  if ($("cudaOffer").hidden) return;
  const brand = offer.kind === "directml" ? (/\barc\b|intel/i.test(offer.card ?? "") ? "Intel" : "AMD") : "NVIDIA";
  const size = offer.megabytes >= 1000 ? `${(offer.megabytes / 1000).toFixed(1)} GB` : `${offer.megabytes} MB`;
  const card = offer.card ? ` (${offer.card})` : "";
  $("cudaTitle").textContent = t(`Dukungan GPU ${brand}`, `${brand} GPU support`);
  $("cudaNote").textContent = t(
    `Komputer ini punya kartu grafis ${brand}${card}. Dengan dukungan GPU (unduhan ${size}, sekali saja), lagu dipisahkan jauh lebih cepat, dan Kualitas tinggi, kick, serta gitar melodi bisa dipakai.`,
    `This computer has an ${brand} graphics card${card}. With GPU support (a ${size} download, once), songs split much faster, and High quality, the kick and the lead guitar can be used.`);
  const working = offer.state === "working";
  $("fetchCuda").textContent = working ? t("Mengunduh…", "Downloading…") : t("Unduh dukungan GPU", "Download GPU support");
  $("fetchCuda").disabled = working;
  $("cudaMeter").hidden = !working;
  $("cudaProgress").style.width = `${offer.progress * 100}%`;
  $("cudaState").textContent = working ? `${Math.round(offer.progress * 100)}%` : "";
  if (working && !cudaWatching) watchCuda();
}

async function watchCuda() {
  cudaWatching = true;
  try {
    for (;;) {
      await new Promise((r) => setTimeout(r, 700));
      const offer = await ask("cuda").catch(() => null);
      if (!offer) return;
      if (offer.state === "working") { if (!$("start").hidden) cudaView(); continue; }
      if (offer.state === "failed") return problem(t("Dukungan GPU tidak bisa diunduh. Periksa internet dan ruang disk, lalu coba lagi.",
                                                     "GPU support couldn't be downloaded. Check the internet connection and disk space, then try again."));
      // Arrived: the splitting engine starts again, and finds the card.
      await invoke("restart_helper");
      hello = await ask("hello").catch(() => hello);
      choices();
      cudaView();
      return;
    }
  } finally {
    cudaWatching = false;
  }
}

async function fetchCuda() {
  try {
    await ask("fetch_cuda");
    cudaView();
  } catch (code) {
    problem(message(code));
  }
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
    // A percentage only where the stage has one; otherwise a bar that keeps moving, as on the Mac.
    const counted = ["separating", "downloading", "fetching", "ffmpeg"].includes(job.stage);
    $("stage").textContent = counted ? `${stage} ${Math.round(job.progress * 100)}%` : stage;
    $("meter").classList.toggle("moving", !counted);
    $("progress").style.width = $("splitprogress").style.width = `${job.progress * 100}%`;
    if (job.preview?.ready.includes(true)) await listen(job.preview);
    await new Promise((r) => setTimeout(r, 400));
    if (job?.id !== mine) return; // gone home, or another split
    try { job = await ask("job", { id: mine }); } catch (code) { home(); return problem(message(code)); }
  }
  if (job?.id !== mine) return;
  if (job.state === "done") return preview ? finish(job.song) : openSong(job.song);
  home();
  if (job.state === "failed") problem(message(job.error));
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
    loadVoices();
    watchKick(name);
    watchLead(name);
    loadTabs(name);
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
function load() {
  const shownLine = shown();
  const cues = (line?.cues ?? []).map((cue) => ({ t: cue.t, voice: voices[voiceKey(cue)] ?? "" })).filter((c) => c.voice);
  return invoke("load", { files: files(), beats: shownLine?.beats ?? [], downbeat: shownLine?.downbeat ?? 0,
                          perBar: shownLine?.per_bar ?? 4, speed: practice.speed, family, cues, looped: loop });
}

// ---- cues' voices: a recorded take in the song's folder, or the name spoken (the Mac app's loadVoices)
const voiceKey = (cue) => (cue.voice ? `take|${cue.voice}` : `${lang}|${cue.name}`);

async function loadVoices() {
  const name = song?.song;
  for (const cue of line?.cues ?? []) {
    if (voices[voiceKey(cue)]) continue;
    if (cue.voice) voices[voiceKey(cue)] = `${song.folder}/.ssz-voices/${cue.voice}`;
    else {
      const file = await ask("voice", { text: cue.name, lang }).catch(() => null);
      if (file) voices[`${lang}|${cue.name}`] = file;
    }
    if (song?.song !== name) return;
  }
  await load();
}

function resetPractice() {
  if (clip) removeClip();
  loop = null;
  tempoPoint = null;
  if (recorder) stopRecording(true);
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
    loadVoices();
    watchKick(name);
    watchLead(name);
    loadTabs(name);
  } catch (code) {
    home();
    problem(message(code));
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
  cueControls();
  cueView();
  fixBeatView();
  tempoView();
  guitarView();
  outputsView();
  tabView();
  $("saveMix").disabled = $("showFolder").disabled = preview;
  applyLevels();
  requestAnimationFrame(redraw);
}

// ---- the tracks
function lanes() {
  const shown = LANES.filter((i) => (i !== 6 || showsKick()) && (i !== 7 || showsLead()));
  $("lanes").replaceChildren(...shown.map((i) => {
    const track = document.createElement("div");
    track.className = "track stem";
    track.dataset.stem = i;
    track.style.setProperty("--tint", COLORS[i]);
    track.innerHTML = `<div class="controls">
        <div class="line"><span class="name"></span><span class="grow"></span>
          <button class="switch mute"></button><button class="switch solo">Solo</button></div>
        <div class="levelrow"><input class="level" type="range" min="0" max="1.5" step="0.01"><select class="route" data-source="${i}"></select></div>
      </div><div class="content"><canvas></canvas><span class="waiting"></span></div>`;
    // Until the kick or lead is apart, it takes the drums' or guitar's settings when it arrives; set nothing before.
    const waiting = (i === 6 && !song.kick) || (i === 7 && !song.lead);
    track.querySelector(".controls").style.opacity = waiting ? ".45" : "";
    track.querySelector(".controls").style.pointerEvents = waiting ? "none" : "";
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
  waitingText();
  routeViews();
  clipView();
}

function waitingText() {
  for (const track of document.querySelectorAll(".track.stem")) {
    const i = Number(track.dataset.stem), el = track.querySelector(".waiting");
    el.textContent = i === 6 && !song.kick ? kickWaiting() : i === 7 && !song.lead ? leadWaiting() : "";
  }
}

const toggle = (set, i) => (set.has(i) ? set.delete(i) : set.add(i));
const heard = (i) => (soloed.size ? soloed.has(i) : !muted.has(i));

function applyLevels() {
  // A tone clip is heard as it will be saved: its stem alone, at full level, with no click or cues.
  const alone = previewingClip && clip ? clip.stem : null;
  for (let i = 0; i < 8; i++) {
    invoke("mix", { source: i, level: i === alone ? 1 : levels[i], on: alone !== null ? i === alone : heard(i) });
  }
  invoke("mix", { source: CLICK, level: levels[CLICK], on: clickOn && alone === null });
  invoke("mix", { source: CUE, level: levels[CUE], on: voiceOn && alone === null });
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
      if (dragged) return;
      const time = timeOf(up.clientX - box.left, box.width);
      if (up.altKey && content.closest(".track.tempo")) makeTempoPoint(time);
      else if (up.altKey && content.closest(".track.stem")) makeClip(Number(content.closest(".track.stem").dataset.stem), time);
      else seek(time);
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
  tempoView();
  clipView();
  tabView();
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
  const line = shown();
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
  for (const mark of shown()?.tempos ?? []) {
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
    flag.onclick = () => jump(k);
    return [flag];
  }));
  const bar = $("loopBar");
  bar.hidden = !loop || loop[1] <= viewStart || loop[0] >= viewStart + span();
  if (loop && !bar.hidden) {
    const left = Math.max(0, xOf(loop[0], w));
    bar.style.left = `${left}px`;
    bar.style.width = `${Math.min(w, xOf(loop[1], w)) - left}px`;
  }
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
    if (beat !== tick.beat || chord !== tick.chord) { tick.beat = beat; tick.chord = chord; chordView(); byHand(); tabView(); }
    tabPlayheads();
  }
  if ((tick.frames = (tick.frames ?? 0) + 1) % 30 === 0) { // about twice a second: devices coming and going
    const changes = await invoke("device_changes");
    if (changes !== seenChanges) checkDevices();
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
          keyView(); practiceView(); chordView(); fixBeatView(); controls(); redraw();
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
  $("practice").hidden = $("fixChord").hidden = $("fixBeat").hidden = preview;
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
    if (loop) loop = section(state.position);
    await loadVoices();
    keyView(); practiceView(); chordView(); cueView(); fixBeatView(); controls(); redraw();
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

// ---- cues: add, record, loop and voice (the Mac app's CueControls), and the list of them (CueListView)
function cueControls() {
  const off = preview || !song;
  for (const id of ["addCue", "recCue", "loopOn", "voiceOn"]) $(id).disabled = off;
  $("recCue").textContent = recordingCue === null ? t("Rekam", "Rec") : "Stop";
  $("recCue").classList.toggle("on", recordingCue !== null);
  $("recCue").title = t("Tambah cue di sini dan rekam suaranya (R)", "Add a cue here and record its voice (R)");
  $("loopOn").classList.toggle("on", !!loop);
  $("voiceOn").classList.toggle("on", voiceOn);
}

function addCue() { edit("add_cue", { word: t("Bagian", "Section") }); }

// From one cue to the next; before the first cue counts as a section too.
function section(time) {
  if (!song) return null;
  const edges = [0, ...(line?.cues ?? []).map((c) => Math.max(0, c.t - EDGE)), song.seconds];
  let k = 0;
  while (k < edges.length - 2 && edges[k + 1] <= time + 0.001) k++;
  return edges[k + 1] - edges[k] > 0.25 ? [edges[k], edges[k + 1]] : null;
}

function toggleLoop() {
  if (preview || !song) return;
  loop = loop ? null : section(state.position);
  cueControls(); rail(); load();
}

function toggleVoice() {
  if (preview || !song) return;
  voiceOn = !voiceOn;
  cueControls(); applyLevels();
}

function jump(k) {
  const cue = line?.cues?.[k];
  if (!cue) return;
  const time = Math.max(0, cue.t - EDGE);
  if (loop) { loop = section(time); load(); rail(); }
  seek(time);
}

const precise = (s) => `${Math.floor(s / 60)}:${(s % 60).toFixed(3).padStart(6, "0")}`;
function parseClock(text) {
  const match = text.trim().match(/^(?:(\d+):)?(\d+(?:\.\d+)?)$/);
  return match ? Number(match[1] ?? 0) * 60 + Number(match[2]) : null;
}

function moveCue(k, time) {
  if (!song || !line?.cues?.[k]) return;
  edit("move_cue", { index: k, t: Math.min(Math.max(0, time), song.seconds) });
}

function stepCue(k, step) {
  const beats = line?.beats ?? [], time = line.cues[k].t;
  const lower = (v) => { let lo = 0, hi = beats.length; while (lo < hi) { const m = (lo + hi) >> 1; if (beats[m] < v) lo = m + 1; else hi = m; } return lo; };
  const beat = step > 0 ? lower(time + 0.02) : lower(time - 0.02) - 1;
  if (beat >= 0 && beat < beats.length) moveCue(k, beats[beat]);
}

function cueView() {
  const cues = preview ? [] : line?.cues ?? [];
  $("cueList").hidden = !cues.length;
  const busyRecording = recordingCue !== null;
  $("cueRows").replaceChildren(...cues.map((cue, k) => {
    const row = document.createElement("div");
    row.className = "cue";
    const recorded = !!cue.voice, recording = recordingCue === k;
    row.innerHTML = `<span class="index"></span><input class="cname"><input class="ctime" title="m:ss.mmm">
      <span class="group"><button class="prev" aria-label="&lsaquo;">‹</button><button class="next" aria-label="&rsaquo;">›</button><button class="here"></button></span>
      <span class="group"><button class="rec"></button><button class="hear" aria-label="▶">▶</button>${recorded ? '<button class="spoken">↶</button>' : ""}</span>
      <button class="delete"></button>`;
    row.querySelector(".index").textContent = k + 1;
    const nameField = row.querySelector(".cname"), timeField = row.querySelector(".ctime");
    nameField.value = cue.name;
    timeField.value = precise(cue.t);
    const done = (field, save) => {
      field.onkeydown = (e) => { if (e.key === "Enter" || e.key === "Escape") { e.preventDefault(); field.blur(); } };
      field.onblur = save;
    };
    done(nameField, () => nameField.value !== cue.name && edit("rename_cue", { index: k, name: nameField.value }));
    done(timeField, () => {
      const time = parseClock(timeField.value);
      if (time !== null && Math.abs(time - cue.t) >= 0.0005) moveCue(k, time);
      else timeField.value = precise(cue.t);
    });
    const buttons = {
      prev: [() => stepCue(k, -1), t("Ke ketukan sebelumnya", "To the previous beat")],
      next: [() => stepCue(k, 1), t("Ke ketukan berikutnya", "To the next beat")],
      here: [() => moveCue(k, state.position + EDGE), t("Pindahkan cue ke posisi pemutaran", "Move the cue to the playhead"), t("Di sini", "Here")],
      rec: [() => record(k), t("Rekam suara pengumuman cue ini, maksimal 6 detik", "Record this cue's announcement, up to 6 seconds"),
            recording ? "■ Stop" : recorded ? t("Rekam ulang", "Re-record") : t("Rekam suara", "Record voice")],
      hear: [() => hearVoice(k), t("Dengarkan suara cue", "Hear the cue's voice")],
      spoken: [() => setVoice(k, ""), t("Pakai nama yang diucapkan lagi", "Go back to the spoken name")],
      delete: [() => edit("remove_cue", { index: k }), "", t("Hapus", "Delete")],
    };
    for (const [cls, [act, help, text]] of Object.entries(buttons)) {
      const b = row.querySelector(`.${cls}`);
      if (!b) continue;
      b.onclick = act;
      if (help) b.title = help;
      if (text) b.textContent = text;
      b.disabled = busyRecording && !(cls === "rec" && recording);
    }
    row.querySelector(".rec").classList.toggle("recording", recording);
    return row;
  }));
}

// A cue's voice from the microphone, at most six seconds, as a WAV the helper takes in.
async function addCueAndRecord() {
  if (recordingCue !== null) return stopRecording();
  if (!song || preview) return;
  const at = state.position;
  try {
    const view = await ask("edit", { song: song.song, action: "add_cue", key: practice.key, at, word: t("Bagian", "Section") });
    line = view;
    loadVoices(); cueView(); rail();
    // add_cue may have snapped to a beat, so take the cue nearest the playhead.
    let nearest = 0;
    view.cues.forEach((c, k) => { if (Math.abs(c.t - at) < Math.abs(view.cues[nearest].t - at)) nearest = k; });
    if (view.cues.length) record(nearest);
  } catch (code) {
    note(message(code));
  }
}

async function record(k) {
  if (recordingCue !== null) return stopRecording();
  if (!song || preview || !line?.cues?.[k]) return;
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
  } catch {
    return problem(t("Mikrofon tidak bisa dibuka. Izinkan StemSplitterZ memakai mikrofon di pengaturan privasi.",
                     "The microphone couldn't be opened. Allow StemSplitterZ to use it in the privacy settings."));
  }
  invoke("pause"); // the music must not end up in the take
  const context = new AudioContext({ sampleRate: 44100 });
  const source = context.createMediaStreamSource(stream);
  const node = context.createScriptProcessor(4096, 1, 1);
  const parts = [];
  node.onaudioprocess = (e) => parts.push(new Float32Array(e.inputBuffer.getChannelData(0)));
  source.connect(node);
  node.connect(context.destination);
  recorder = { stream, context, source, node, parts, cue: k, timer: setTimeout(() => stopRecording(), 6000) };
  recordingCue = k;
  cueControls(); cueView();
}

async function stopRecording(discard = false) {
  const r = recorder;
  if (!r) return;
  recorder = null;
  recordingCue = null;
  clearTimeout(r.timer);
  r.node.disconnect();
  r.source.disconnect();
  r.stream.getTracks().forEach((track) => track.stop());
  await r.context.close();
  cueControls(); cueView();
  if (discard) return;
  const total = Math.min(r.parts.reduce((n, p) => n + p.length, 0), 6 * r.context.sampleRate);
  const samples = new Float32Array(total);
  let at = 0;
  for (const part of r.parts) { if (at >= total) break; samples.set(part.subarray(0, total - at), at); at += part.length; }
  try {
    const path = await invoke("save_take", { wav: Array.from(wavBytes(samples, r.context.sampleRate)) });
    setVoice(r.cue, path);
  } catch {
    problem(t("Rekaman gagal. Coba lagi.", "The recording failed. Try again."));
  }
}

function wavBytes(samples, rate) {
  const bytes = new DataView(new ArrayBuffer(44 + samples.length * 2));
  const text = (at, s) => [...s].forEach((c, k) => bytes.setUint8(at + k, c.charCodeAt(0)));
  text(0, "RIFF"); bytes.setUint32(4, 36 + samples.length * 2, true); text(8, "WAVE");
  text(12, "fmt "); bytes.setUint32(16, 16, true); bytes.setUint16(20, 1, true); bytes.setUint16(22, 1, true);
  bytes.setUint32(24, rate, true); bytes.setUint32(28, rate * 2, true); bytes.setUint16(32, 2, true); bytes.setUint16(34, 16, true);
  text(36, "data"); bytes.setUint32(40, samples.length * 2, true);
  samples.forEach((v, k) => bytes.setInt16(44 + k * 2, Math.max(-1, Math.min(1, v)) * 32767, true));
  return new Uint8Array(bytes.buffer);
}

async function setVoice(k, path) {
  if (!song) return;
  try {
    line = await ask("cue_voice", { song: song.song, index: k, path, key: practice.key });
    await loadVoices();
    cueView();
  } catch (code) {
    problem(code === "empty" ? t("Tidak ada suara yang terekam. Coba lagi lebih dekat ke mikrofon.", "Nothing was heard. Try again closer to the microphone.")
                             : message(code));
  }
}

// Plays the cue's voice once. The sound output is made at the click: a web view lets a page start sound only
// then, and the voice arrives a moment later.
async function hearVoice(k) {
  const cue = line?.cues?.[k];
  const file = cue && voices[voiceKey(cue)];
  if (!file) return;
  const context = new AudioContext();
  try {
    const bytes = await invoke("voice_bytes", { path: file });
    const sound = context.createBufferSource();
    sound.buffer = await context.decodeAudioData(new Uint8Array(bytes).buffer);
    sound.connect(context.destination);
    sound.onended = () => context.close();
    sound.start();
  } catch (code) {
    context.close();
    problem(message(typeof code === "string" ? code : "internal"));
  }
}

// ---- fix the beat (the Mac app's FixBeatView and TempoByHand)
function fixBeatView() {
  if (!line) return;
  const own = Math.round(line.bpm ?? 0);
  // Six beats a bar are eighths (6/8); the others quarters.
  const meter = ` · ${line.per_bar ?? 4}/${line.per_bar === 6 ? 8 : 4}`;
  $("beatTempo").textContent = !line.bpm ? "" : (practice.speed === 100 ? `${own} BPM`
    : `${Math.round((line.bpm * practice.speed) / 100)} BPM (${own} × ${practice.speed}%)`) + meter;
  $("perBar").title = t("Ketukan per bar. Ditemukan sendiri; pilihan di sini tetap dipakai saat Deteksi ulang.",
                        "Beats per bar. Found on its own; a choice made here is kept by Detect again.");
  const none = !line.beats?.length;
  $("unsure").hidden = line.sure && !none;
  $("half").disabled = (line.bpm ?? 0) < 50;
  $("double").disabled = (line.bpm ?? 0) > 170 || none;
  for (const id of ["halfHere", "doubleHere", "beatOne", "hbFrom", "hbTo", "hbBpm", "setTempo", "evenOut", "atPlayhead"]) $(id).disabled = none;
  $("undoBeats").disabled = !line.undo;
  $("detectBeats").disabled = busy;
  if (document.activeElement !== $("perBar")) $("perBar").value = String(line.per_bar ?? 4);
  $("halfHere").title = t("Setengahkan tempo bagian ini saja", "Halve the tempo of this section only");
  $("doubleHere").title = t("Gandakan tempo bagian ini saja", "Double the tempo of this section only");
  $("setTempo").title = t("Bar-bar ini pada tempo ini; bar sesudahnya tetap di tempatnya", "These bars at this tempo; the bars after them stay where they are");
  $("evenOut").title = t("Bar-bar ini pada satu tempo yang rata, sesuai musiknya", "These bars at one even tempo, as the music has it");
  byHand();
}

const lastBar = () => Math.max(1, Math.floor(((line?.beats?.length ?? 1) - 1 - (line?.downbeat ?? 0)) / Math.max(1, line?.per_bar ?? 4)) + 1);

function barTime(bar) {
  const beats = line?.beats ?? [];
  const k = (line?.downbeat ?? 0) + (bar - 1) * Math.max(1, line?.per_bar ?? 4);
  return beats.length ? beats[Math.min(Math.max(0, k), beats.length - 1)] : 0;
}

function barNear(time, last = lastBar()) {
  if ((line?.beats?.length ?? 0) <= (line?.per_bar ?? 4)) return null;
  let best = 1;
  for (let bar = 1; bar <= last; bar++) if (Math.abs(barTime(bar) - time) < Math.abs(barTime(best) - time)) best = bar;
  return best;
}

// The stretch of steady tempo around `time`, as the ruler marks it.
function tempoStretch(time) {
  const tempos = line?.tempos ?? [];
  if (!line?.beats?.length || !tempos.length) return null;
  let k = 0;
  tempos.forEach((m, i) => { if (m.t <= time + 0.05) k = i; });
  const mark = tempos[k];
  const to = k + 1 < tempos.length ? tempos[k + 1].bar - 1 : lastBar();
  return { from: mark.bar, to: Math.max(mark.bar, to), bpm: Math.round(mark.bpm) };
}

const shownStretch = () => (tempoPoint ? { from: tempoPoint.bar, to: tempoPoint.until, bpm: tempoPoint.bpm }
                                       : tempoStretch(state.position + EDGE) ?? { from: 1, to: 1, bpm: 120 });

// The tempo Set tempo gives bars `from` to `to` for `bpm`: the whole bars nearest it fill the time the band takes.
function fittedTempo(from, to, bpm) {
  const beats = line?.beats ?? [], perBar = Math.max(1, line?.per_bar ?? 4);
  const a = (line?.downbeat ?? 0) + (Math.min(from, to) - 1) * perBar, b = (line?.downbeat ?? 0) + Math.max(from, to) * perBar;
  if (bpm < 20 || bpm > 400 || a < 0 || a >= beats.length - 1 || b >= beats.length) return null;
  const length = beats[b] - beats[a];
  const bars = Math.max(1, Math.round((length * bpm) / 60 / perBar));
  return (60 * bars * perBar) / length;
}

function fitNote(el, from, to, bpm) {
  const fitted = fittedTempo(from, to, bpm);
  const shows = fitted !== null && Math.round(fitted) !== bpm;
  el.textContent = shows ? t(`→ jadi ♩${Math.round(fitted)}`, `→ fits as ♩${Math.round(fitted)}`) : "";
  el.title = shows ? t(`Band memainkan bar-bar ini pada ♩${fitted.toFixed(1)}; grid tetap mengikuti musik.`,
                       `The band plays these bars at ♩${fitted.toFixed(1)}; the grid stays on the music.`) : "";
}

// The fields show the new tempo being edited, or else the stretch at the playhead, as it moves.
function byHand() {
  if (!line || $("fixBeat").hidden) return;
  const s = shownStretch();
  for (const [id, value] of [["hbFrom", s.from], ["hbTo", s.to], ["hbBpm", s.bpm]]) {
    if (document.activeElement !== $(id)) $(id).value = String(value);
  }
  fitNote($("hbFit"), s.from, s.to, s.bpm);
}

function setTempoPoint(from, to, bpm) {
  if (preview || (line?.beats?.length ?? 0) <= (line?.per_bar ?? 4)) return;
  changeTempoPoint({ bar: from, t: barTime(Math.min(Math.max(1, from), lastBar())), bpm, until: to });
}

function makeTempoPoint(time) {
  const bar = preview ? null : barNear(time);
  if (bar === null) return;
  const next = (line.tempos ?? []).find((m) => m.bar > bar)?.bar ?? lastBar() + 1;
  const start = barTime(bar);
  const mark = [...(line.tempos ?? [])].reverse().find((m) => m.t <= start + EDGE + 0.05) ?? line.tempos?.[0];
  changeTempoPoint({ bar, t: start, bpm: Math.round(mark?.bpm ?? line.bpm), until: Math.max(bar, next - 1) });
}

// A new tempo shows the bars at it on the metronome track, the grid at it, and the click follows a moment later.
function changeTempoPoint(point) {
  tempoPoint = point;
  tempoView();
  byHand();
  drawGrid(); drawRuler();
  clearTimeout(previewTimer);
  previewTimer = setTimeout(load, 250);
}

function removeTempoPoint() {
  if (!tempoPoint) return;
  for (const id of ["hbFrom", "hbTo", "hbBpm", "tpBpm", "tpUntil"]) if (document.activeElement === $(id)) $(id).blur();
  changeTempoPoint(null);
}

function applyTempoPoint() {
  const p = tempoPoint;
  if (!p) return;
  tempoPoint = null;
  tempoView();
  edit("set_tempo", { from_bar: p.bar, to_bar: Math.max(p.bar, p.until), bpm: p.bpm });
}

function setTempo() {
  if (tempoPoint) return applyTempoPoint();
  const s = shownStretch();
  edit("set_tempo", { from_bar: s.from, to_bar: s.to, bpm: s.bpm });
}

// The beats and tempo marks to draw (and click): while a new tempo is being set, its bars at that tempo,
// spaced as Set tempo spaces them (the Mac app's shownLine).
function shown() {
  const p = tempoPoint;
  if (!p || !line || p.bpm < 20 || p.bpm > 400) return line;
  const beats = line.beats, perBar = Math.max(1, line.per_bar);
  const a = line.downbeat + (p.bar - 1) * perBar, b = line.downbeat + Math.max(p.bar, p.until) * perBar;
  if (a < 0 || a >= beats.length - 1) return line;
  const start = beats[a];
  let fresh, gained = 0, bpm = p.bpm;
  if (b < beats.length) {
    const length = beats[b] - start;
    const bars = Math.max(1, Math.round((length * bpm) / 60 / perBar));
    fresh = Array.from({ length: bars * perBar }, (_, k) => start + (length * k) / (bars * perBar));
    gained = bars - (b - a) / perBar;
    bpm = (60 * bars * perBar) / length;
    fresh.push(...beats.slice(b));
  } else {
    const pace = 60 / bpm;
    fresh = Array.from({ length: Math.floor((beats[beats.length - 1] - start) / pace + 0.5) + 1 }, (_, k) => start + pace * k);
  }
  const tempos = [...line.tempos.filter((m) => m.bar < p.bar), { bar: p.bar, t: start, bpm: Math.round(bpm) },
                  ...(b < beats.length ? line.tempos.filter((m) => m.bar > p.until).map((m) => ({ ...m, bar: m.bar + gained })) : [])];
  return { ...line, beats: [...beats.slice(0, a), ...fresh], tempos };
}

// The new tempo's bars on the metronome track (drag an edge or the middle), and its numbers below (✓ sets, ✕ leaves).
function tempoView() {
  const p = tempoPoint;
  $("tempoMark").hidden = $("tempoBar").hidden = !p || !song;
  if (!p || !song) return;
  const w = width();
  const left = xOf(p.t, w), right = xOf(barTime(p.until + 1), w);
  $("tempoMark").style.left = `${left}px`;
  $("tempoMark").style.width = `${Math.max(12, right - left)}px`;
  $("tempoFrom").textContent = t(`Dari bar ${p.bar}`, `From bar ${p.bar}`);
  if (document.activeElement !== $("tpBpm")) $("tpBpm").value = String(p.bpm);
  if (document.activeElement !== $("tpUntil")) $("tpUntil").value = String(p.until);
  fitNote($("tpFit"), p.bar, p.until, p.bpm);
  $("tpSet").title = t("Atur tempo bar-bar ini (Enter)", "Set the tempo of these bars (Enter)");
  $("tpCancel").title = t("Batal (Esc)", "Cancel (Esc)");
  const box = $("tempoBox"), room = $("tempoBar").querySelector(".place-bar").clientWidth;
  box.style.left = `${Math.min(Math.max(0, left), Math.max(0, room - box.offsetWidth))}px`;
}

function dragTempoMark(down, change) {
  down.stopPropagation();
  down.preventDefault();
  const start = { ...tempoPoint }, perPixel = span() / Math.max(width(), 1);
  const move = (e) => change(start, (e.clientX - down.clientX) * perPixel);
  const up = () => { removeEventListener("pointermove", move); removeEventListener("pointerup", up); };
  addEventListener("pointermove", move);
  addEventListener("pointerup", up);
}

$("tempoMark").addEventListener("pointerdown", (down) => {
  if (!tempoPoint) return;
  const edge = down.target.closest(".edge");
  if (edge?.classList.contains("start")) {
    dragTempoMark(down, (start, moved) => {
      const bar = barNear(start.t + moved);
      if (bar !== null) changeTempoPoint({ ...tempoPoint, bar: Math.min(bar, tempoPoint.until), t: barTime(Math.min(bar, tempoPoint.until)) });
    });
  } else if (edge) {
    dragTempoMark(down, (start, moved) => {
      const bar = barNear(barTime(start.until + 1) + moved, lastBar() + 1);
      if (bar !== null) changeTempoPoint({ ...tempoPoint, until: Math.max(tempoPoint.bar, bar - 1) });
    });
  } else {
    dragTempoMark(down, (start, moved) => {
      const bar = barNear(start.t + moved), length = start.until - start.bar;
      if (bar === null) return;
      const first = Math.min(bar, Math.max(1, lastBar() - length));
      changeTempoPoint({ ...tempoPoint, bar: first, until: first + length, t: barTime(first) });
    });
  }
});

// Tap tempo: four taps or more along with the song, then the beats are found again at that tempo.
function tapTempo() {
  if (preview || !song) return;
  const now = performance.now();
  if (taps.length && now - taps[taps.length - 1] > 2000) taps = [];
  taps.push(now);
  note(t(`Terus ketuk mengikuti lagu (${taps.length})`, `Keep tapping along (${taps.length})`));
  clearTimeout(tapTimer);
  tapTimer = setTimeout(() => {
    const list = taps;
    taps = [];
    if (list.length < 4) return note("");
    const gaps = list.slice(1).map((v, k) => v - list[k]).sort((x, y) => x - y);
    // Tapped along to slowed music, so scale back to the song's own tempo.
    const tempo = (60000 / gaps[Math.floor(gaps.length / 2)]) * (100 / practice.speed);
    if (tempo >= 30 && tempo <= 300) edit("detect_beats", { bpm: tempo });
  }, 1600);
}

// ---- outputs: a device, and each source's outputs on it (the Mac app's OutputsView and RoutePicker)
const routeOf = (i) => routes[CODES[i]] ?? [1, 2];
const isLost = (i) => outputs > 0 && Math.max(...routeOf(i)) > outputs;

function applyRoute(i) {
  const r = routeOf(i);
  invoke("route", { source: i, left: r[0], right: r[1] ?? 0 });
}

function setRoutes(fresh) {
  routes = Object.fromEntries(Object.entries(fresh).filter(([, r]) => !(r.length === 2 && r[0] === 1 && r[1] === 2)));
  for (let i = 0; i < 10; i++) applyRoute(i);
  ask("save_settings", { change: { routes } }).catch(() => {});
  routeViews();
}

function routeViews() {
  const used = Math.max(2, ...CODES.map((_, i) => Math.max(...routeOf(i))));
  const most = Math.max(2, outputs, used);
  for (const select of document.querySelectorAll("select.route")) {
    const i = Number(select.dataset.source), current = routeOf(i);
    const choices = [];
    for (let k = 1; k < most; k += 2) choices.push([k, k + 1]);
    for (let k = 1; k <= most; k++) choices.push([k]);
    if (!choices.some((c) => c.join() === current.join())) choices.push(current);
    select.replaceChildren(...choices.map((c) => new Option(c.join("–") + (outputs > 0 && Math.max(...c) > outputs ? " ×" : ""), c.join(","))));
    select.value = current.join(",");
    select.classList.toggle("lost", isLost(i));
    select.setAttribute("aria-label", `Output: ${i < 8 ? name(i) : i === CLICK ? word("click") : word("cues")}`);
    select.onchange = () => setRoutes({ ...routes, [CODES[i]]: select.value.split(",").map(Number) });
  }
  lostView();
}

function lostView() {
  const lost = CODES.map((_, i) => i).filter(isLost);
  $("lost").hidden = !lost.length || !song;
  if (!lost.length) return;
  const names = lost.map((i) => (i < 8 ? name(i) : i === CLICK ? word("click") : word("cues"))).join(", ");
  const parts = [t(`Output untuk ${names} tidak tersambung.`, `The output for ${names} isn't connected.`)];
  if (lost.some((i) => i >= 8)) parts.push(t("Cue dan metronom dibisukan agar tidak terdengar penonton.", "Cues and metronome are silent, so the audience won't hear them."));
  if (lost.some((i) => i < 8)) parts.push(t("Stem diputar lewat 1–2.", "Stems play on 1–2."));
  $("lost").textContent = parts.join(" ");
}

// Follows the computer as devices come and go; playback carries on where it was.
async function checkDevices() {
  seenChanges = await invoke("device_changes");
  devices = await invoke("devices");
  const target = devices.find((d) => d.uid === deviceChoice) ?? devices.find((d) => d.default) ?? devices[0];
  if (target && openDevice && target.uid === openDevice.uid && target.outputs === openDevice.outputs) return outputsView();
  openDevice = null;
  if (target) {
    try { outputs = await invoke("open_device", { uid: target.uid }); openDevice = target; } catch { outputs = 0; }
  } else outputs = 0;
  for (let i = 0; i < 10; i++) applyRoute(i);
  outputsView();
  routeViews();
}

function outputsView() {
  $("outputsCount").textContent = t(`${outputs} tersedia`, `${outputs} available`);
  const missing = deviceChoice && !devices.some((d) => d.uid === deviceChoice);
  $("device").replaceChildren(new Option(t("Ikuti output sistem", "Follow the system's output"), ""),
    ...devices.map((d) => new Option(`${d.name} (${d.outputs})`, d.uid)),
    ...(missing ? [new Option(t("Tidak tersambung", "Not connected"), deviceChoice)] : []));
  $("device").value = deviceChoice;
  $("outputsHelp").textContent = outputs > 2
    ? t("Setelan panggung memindahkan cue dan metronom ke output 3–4, jadi penonton hanya mendengar musik.",
        "Stage setup moves cues and metronome to outputs 3–4, so the audience hears only the music.")
    : t("Perangkat ini punya 2 output. Setelan panggung menaruh cue dan metronom di kiri, musik di kanan.",
        "This device has 2 outputs. Stage setup puts cues and metronome on the left and music on the right.");
  $("stage").textContent = outputs > 2 ? t("Setelan panggung (cue + klik ke 3–4)", "Stage setup (cues + click to 3–4)")
                                       : t("Setelan panggung (cue + klik kiri, musik kanan)", "Stage setup (cues + click left, music right)");
  $("testOutputs").disabled = outputs === 0;
}

function stageSetup() {
  if (outputs >= 3) {
    const pair = outputs >= 4 ? [3, 4] : [3];
    setRoutes({ click: pair, cue: pair });
  } else {
    setRoutes({ click: [1], cue: [1], ...Object.fromEntries(STEMS.map((s) => [s, [2]])) });
  }
}

function testOutputs() {
  invoke("pause");
  clearTimeout(testTimer);
  const next = (output) => {
    if (output > Math.max(1, outputs)) return note("");
    note(t(`Bunyi di output ${output}`, `Sound on output ${output}`));
    invoke("test_output", { output });
    testTimer = setTimeout(() => next(output + 1), 1100);
  };
  next(1);
}

// ---- a saved mix, and the song's folder
async function saveMix() {
  if (!song || preview) return;
  note(t("Menyimpan mix…", "Saving the mix…"));
  try {
    const file = await ask("save_mix", {
      song: song.song, gains: STEMS.map((_, i) => (heard(i) ? levels[i] : 0)), click: clickOn ? levels[CLICK] : 0,
      cue: voiceOn ? levels[CUE] : 0, speed: practice.speed, key: practice.key, routes, lang });
    note(t("Tersimpan: ", "Saved: ") + file);
  } catch (code) {
    note(message(code));
  }
}

// ---- the kick and the lead guitar, split off after a song is (the Mac app's KickView and GuitarPartsView)
const model = (id) => (hello?.models ?? []).find((m) => m.id === id && m.available);
const showsKick = () => song?.kick || splittingKick || song?.planned?.includes("kick") || (preview && hello?.settings?.kick && !!model("drumsep"));
const showsLead = () => song?.lead || splittingGuitar || song?.planned?.includes("lead") || (preview && hello?.settings?.lead && !!model("lead-rhythm"));

function kickWaiting() {
  if (preview) return t("Kick dipisahkan setelah lagu selesai dipisahkan.", "The kick is split off after the song is split.");
  if (!kickProgress) return t("Kick masih di dalam Drum.", "The kick is still in the drums.");
  return (kickProgress.stage === "fetching" ? t("Mengunduh DrumSep (sekali saja)… ", "Downloading DrumSep (only once)… ")
                                            : t("Memisahkan kick dari drum… ", "Splitting the kick off the drums… "))
    + `${Math.round(kickProgress.progress * 100)}%`;
}

function leadWaiting() {
  if (preview) return t("Gitar melodi dipisahkan setelah lagu selesai dipisahkan.", "The lead is split off after the song is split.");
  if (!leadProgress) return t("Gitar melodi masih di dalam Gitar.", "The lead is still in the guitar.");
  return (leadProgress.stage === "fetching" ? t("Mengunduh model gitar melodi/ritem (sekali saja)… ", "Downloading the lead/rhythm model (only once)… ")
                                            : t("Memisahkan gitar melodi dan ritem… ", "Splitting the guitar into lead and rhythm… "))
    + `${Math.round(leadProgress.progress * 100)}%`;
}

function guitarWarning(found) {
  return {
    mono: t("Gitar terdengar sama di kiri dan kanan (satu bagian, atau mix mono), jadi melodi dan ritem sulit dibedakan.",
            "The guitar sounds the same on both sides (one part, or a mono mix), so lead and rhythm can hardly be told apart."),
    lead_side: t("Solo tampaknya berada di satu sisi, jadi sebagian besar akan tetap terdengar di Ritem.",
                 "The solo seems to sit off to one side, so much of it will stay in Rhythm."),
    no_middle: t("Tidak ada bagian yang berdiri sendiri di tengah, jadi mungkin tidak ada gitar melodi terpisah.",
                 "Nothing sits alone in the middle, so there may be no separate lead guitar here."),
  }[found.reason] ?? "";
}

function guitarView() {
  $("guitarParts").hidden = $("guitarRule").hidden = preview || !song;
  if (!song || preview) return;
  const found = song.guitar_split, split = song.lead && found;
  $("guitarNote").textContent = split
    ? (found.suitable ? t("Gitar melodi dan ritem kini dua trek. Solo trek melodi untuk mempelajari solo; bisukan untuk memainkannya sendiri.",
                          "Lead and rhythm guitar are two tracks now. Solo the lead to learn it; mute it to play it yourself.")
                        + (found.method === "model" ? t(" Dipisahkan dengan model AI.", " Split with the AI model.") : t(" Dipisahkan menurut stereo.", " Split by the stereo mix."))
                      : guitarWarning(found))
    : t("Pisahkan stem gitar menjadi melodi (solo) dan ritem.", "Split the guitar stem into lead (solo) and rhythm.");
  $("mergeGuitar").hidden = $("againNote").hidden = !split;
  $("mergeGuitar").disabled = splittingGuitar;
  $("mergeGuitar").title = t("Gitar melodi dan ritem kembali menjadi satu trek Gitar; bisa dipisahkan lagi kapan saja.",
                             "Lead and rhythm become one Guitar track again; you can split it again any time.");
  const best = model("lead-rhythm");
  $("guitarBy").hidden = $("byNote").hidden = !best;
  for (const b of $("guitarBy").children) b.setAttribute("aria-checked", b.dataset.by === guitarBy);
  if (best) {
    $("byNote").textContent = guitarBy === "model"
      ? t("Model yang dilatih mengenali gitar melodi.", "A model trained to hear a lead guitar.")
        + (best.slow ? t(" Beberapa menit per lagu di komputer ini.", " A few minutes per song on this computer.") : t(" Sekitar satu menit per lagu.", " About a minute per song."))
        + (best.ready ? "" : t(" Unduhan 337 MB saat pertama kali.", " Downloads 337 MB the first time."))
        + t(" Lisensinya belum pasti, jadi pakai untuk keperluan pribadi saja.", " Its licence is unverified, so keep it to personal use.")
      : t("Menurut posisi di stereo: cepat, paling cocok untuk ritem gitar di kiri dan kanan dengan solo di tengah.",
          "By position in the stereo mix: quick, best with rhythm guitars left and right and the solo in the middle.");
  }
  $("splitGuitar").textContent = splittingGuitar ? t("Memisahkan…", "Splitting…") : split ? t("Pisahkan lagi", "Split again") : t("Pisahkan gitar", "Split the guitar");
  $("splitGuitar").disabled = splittingGuitar;
  const drumsep = model("drumsep");
  $("kickPanel").hidden = !drumsep || song.kick !== false;
  if (drumsep) {
    $("kickPanelNote").textContent = t("Pisahkan kick dari drum menjadi trek sendiri.", "Split the kick off the drums into a track of its own.")
      + (drumsep.slow ? t(" Beberapa menit di komputer ini.", " A few minutes on this computer.") : t(" Sekitar satu menit.", " About a minute."))
      + (drumsep.ready ? "" : t(" Unduhan 437 MB saat pertama kali.", " Downloads 437 MB the first time."))
      + t(" Lisensi DrumSep tidak diketahui, jadi pakai untuk keperluan pribadi saja.", " DrumSep's licence is unknown, so keep it to personal use.");
    $("splitKick").textContent = splittingKick ? t("Memisahkan…", "Splitting…") : t("Pisahkan kick", "Separate the kick");
    $("splitKick").disabled = splittingKick;
  }
}

async function splitKick() {
  if (!song || preview || song.kick || splittingKick) return;
  try {
    await ask("split_kick", { song: song.song });
    watchKick(song.song);
  } catch (code) {
    problem(code === "empty" ? t("Stem drum lagu ini kosong, jadi tidak ada kick untuk dipisahkan.", "This song's drum stem is silent, so there is no kick to split off.") : message(code));
  }
}

async function splitGuitar() {
  if (!song || preview || splittingGuitar) return;
  try {
    await ask("split_guitar", { song: song.song, by: model("lead-rhythm") ? guitarBy : "stereo" });
    watchLead(song.song, song.lead);
  } catch (code) {
    problem(code === "empty" ? t("Stem gitar lagu ini kosong, jadi tidak ada yang bisa dipisahkan.", "This song's guitar stem is silent, so there is nothing to split.") : message(code));
  }
}

async function watchKick(name) {
  if (song?.kick !== false) return;
  let job;
  try { job = await ask("kick_status", { song: name }); } catch { return; }
  // Chosen when the song was split, but cut short (the app quit): it starts again now.
  if (job.state !== "working" && job.state !== "done" && song?.planned?.includes("kick") && model("drumsep")) {
    try { job = await ask("split_kick", { song: name }); } catch { return; }
  }
  if (job.state === "done") return adoptKick(name); // finished while the song was closed
  if (job.state !== "working") return;
  splittingKick = true;
  try {
    while (job.state === "working") {
      if (song?.song !== name) return;
      kickProgress = { stage: job.stage, progress: job.progress };
      note(kickWaiting()); waitingText(); guitarView();
      await new Promise((r) => setTimeout(r, 400));
      try { job = await ask("kick_status", { song: name }); } catch { return; }
    }
  } finally {
    splittingKick = false;
    kickProgress = null;
  }
  if (song?.song !== name) return;
  if (job.state === "failed") return note(message(job.error ?? "internal"));
  adoptKick(name);
}

// The kick inherits the drums' level, mute, solo and outputs, and takes over with no gap.
async function adoptKick(name) {
  try {
    const fresh = await ask("song", { song: name });
    if (!fresh.kick || song?.song !== name) return;
    levels[6] = levels[0];
    if (muted.has(0)) muted.add(6);
    if (soloed.has(0)) soloed.add(6);
    if (!routes.kick && routes.drums) setRoutes({ ...routes, kick: routes.drums });
    song = { ...song, kick: true, peaks: fresh.peaks };
    afterStems(name, t("Kick sudah terpisah dari drum.", "The kick is now apart from the drums."), false);
  } catch { /* the song went away */ }
}

async function watchLead(name, again = false) {
  if (!again && song?.lead !== false) return;
  let job;
  try { job = await ask("guitar_status", { song: name }); } catch { return; }
  if (!again && job.state !== "working" && job.state !== "done" && song?.planned?.includes("lead") && model("lead-rhythm") && song?.lead === false) {
    try { job = await ask("split_guitar", { song: name, by: "model" }); } catch { return; }
  }
  if (job.state === "done" && !again) return adoptLead(name, false); // finished while closed
  if (job.state !== "working") return;
  splittingGuitar = true;
  if (!song.lead) lanes(); // the empty Lead guitar track, while it is split off
  try {
    while (job.state === "working") {
      if (song?.song !== name) return;
      leadProgress = { stage: job.stage, progress: job.progress };
      note(leadWaiting()); waitingText(); guitarView();
      await new Promise((r) => setTimeout(r, 400));
      try { job = await ask("guitar_status", { song: name }); } catch { return; }
    }
  } finally {
    splittingGuitar = false;
    leadProgress = null;
  }
  if (song?.song !== name) return;
  if (job.state === "failed") { guitarView(); return note(message(job.error ?? "internal")); }
  adoptLead(name, again);
}

// The lead is a stem of its own, and the guitar the rhythm; the first time, the lead inherits the guitar's settings.
async function adoptLead(name, again) {
  try {
    const fresh = await ask("song", { song: name });
    if (!fresh.lead || song?.song !== name) return;
    if (!again) {
      levels[7] = levels[3];
      if (muted.has(3)) muted.add(7);
      if (soloed.has(3)) soloed.add(7);
      if (!routes.lead && routes.guitar) setRoutes({ ...routes, lead: routes.guitar });
    }
    song = { ...song, lead: true, guitar_split: fresh.guitar_split, peaks: fresh.peaks };
    const said = fresh.guitar_split && !fresh.guitar_split.suitable ? guitarWarning(fresh.guitar_split)
      : t("Gitar melodi dan ritem kini terpisah.", "Lead and rhythm guitar are now apart.");
    afterStems(name, said, again);
  } catch { /* the song went away */ }
}

async function mergeGuitar() {
  if (!song?.lead || preview || splittingGuitar) return;
  const name = song.song;
  try {
    await ask("merge_guitar", { song: name });
    const fresh = await ask("song", { song: name });
    if (song?.song !== name) return;
    muted.delete(7); soloed.delete(7);
    song = { ...song, lead: false, guitar_split: null, planned: fresh.planned, peaks: fresh.peaks };
    afterStems(name, t("Gitar melodi dan ritem digabung kembali menjadi satu Gitar.", "Lead and rhythm are one guitar again."), true);
  } catch (code) {
    problem(message(code));
  }
}

// After the kick or lead arrived (or the guitar is one again): the tracks, the waveforms, and the files to play.
async function afterStems(name, said, other) {
  wave = null;
  hello = await ask("hello").catch(() => hello); // a model may be downloaded now
  lanes(); applyLevels(); guitarView(); redraw();
  loadWave(name);
  note(said);
  if (other) family += 1; // other audio after a new split: a short crossfade, not a cut
  const ready = await ask("practice", { song: name, speed: practice.speed, key: practice.key }).catch(() => null);
  if (song?.song !== name) return;
  if (ready?.state === "ready") {
    practiceFiles = practice.speed === 100 && practice.key === 0 ? null : ready.files;
    load(); // the first time, the same family: the new stems take over with no gap
  } else {
    want(practice.speed, practice.key); // another speed or key: rendered first
  }
}

// ---- tabs: a stem's tab, eight bars a page on the song's own bars (the Mac app's TabSheet)
const TUNINGS = { standard: [40, 45, 50, 55, 59, 64], half_down: [39, 44, 49, 54, 58, 63], drop_d: [38, 45, 50, 55, 59, 64],
                  bass: [28, 33, 38, 43], bass_half_down: [27, 32, 37, 42] };
const GUITAR_TUNINGS = ["standard", "half_down", "drop_d"], BASS_TUNINGS = ["bass", "bass_half_down"];
const TAB = { margin: 30, top: 18, gap: 15, rhythm: 38 };
const letter = (midi) => ["C", "C♯", "D", "E♭", "E", "F", "F♯", "G", "A♭", "A", "B♭", "B"][((midi % 12) + 12) % 12];
// The stems a tab is made from: the lead once it is apart (the whole guitar until then) and the bass.
const tabStems = () => [song?.lead ? "lead" : "guitar", "bass"];
const stemTitle = (stem) => (stem === "lead" ? name(7) : stem === "bass" ? name(1) : name(3));

function tuningName(n) {
  return { standard: t("Standar (E A D G B E)", "Standard (E A D G B E)"),
           half_down: t("Turun setengah (E♭ A♭ D♭ G♭ B♭ E♭)", "Half step down (E♭ A♭ D♭ G♭ B♭ E♭)"),
           drop_d: "Drop D (D A D G B E)", bass: t("Bas standar (E A D G)", "Standard bass (E A D G)"),
           bass_half_down: t("Bas turun setengah (E♭ A♭ D♭ G♭)", "Bass, half step down (E♭ A♭ D♭ G♭)") }[n] ?? n;
}
const shownTuning = () => tabs[tabStem]?.tuning_name ?? tabTuning[tabStem] ?? (tabStem === "bass" ? "bass" : "standard");
const shownTab = () => tabs[tabStem] ?? { tuning_name: shownTuning(), tuning: TUNINGS[shownTuning()] ?? [], notes: [] };

// Where a time falls in beats, and back (the Mac app's beatPlace and beatTime).
function beatPlace(time, beats) {
  const n = beats.length;
  if (n < 2) return time * 2;
  if (time <= beats[0]) return (time - beats[0]) / (beats[1] - beats[0]);
  if (time >= beats[n - 1]) return n - 1 + (time - beats[n - 1]) / (beats[n - 1] - beats[n - 2]);
  let lo = 0, hi = n;
  while (lo < hi) { const m = (lo + hi) >> 1; if (beats[m] < time) lo = m + 1; else hi = m; }
  return lo - 1 + (time - beats[lo - 1]) / (beats[lo] - beats[lo - 1]);
}
function beatTime(place, beats) {
  const n = beats.length;
  if (n < 2) return place / 2;
  if (place <= 0) return beats[0] + place * (beats[1] - beats[0]);
  if (place >= n - 1) return beats[n - 1] + (place - (n - 1)) * (beats[n - 1] - beats[n - 2]);
  const k = Math.floor(place);
  return beats[k] + (place - k) * (beats[k + 1] - beats[k]);
}
const slotOf = (note) => Math.round(beatPlace(note.t, line?.beats ?? []) * 4);
const timeOfSlot = (slot) => beatTime(slot / 4, line?.beats ?? []);

async function loadTabs(songName) {
  tabs = {}; tabPick = null; tabHistory = []; tabJob = null;
  if (!tabStems().includes(tabStem)) tabStem = tabStems()[0];
  tabView();
  const found = await ask("tabs", { song: songName }).catch(() => null);
  if (!found || song?.song !== songName) return;
  tabs = found.tabs;
  if (!tabs[tabStem]) tabStem = tabStems().find((s) => tabs[s]) ?? tabStem;
  tabView();
  watchTab(songName);
}

function showTab(stem) { tabStem = stem; tabPick = null; tabView(); }

async function transcribe() {
  if (!song || preview || tabJob) return;
  try {
    await ask("transcribe", { song: song.song, stem: tabStem, tuning: shownTuning() });
    watchTab(song.song, true);
  } catch (code) {
    problem(code === "empty" ? t("Stem ini kosong, jadi tidak ada nada yang bisa ditulis.", "This stem is silent, so there are no notes to write down.")
      : code === "not_found" ? t("Stem ini belum ada di lagu ini.", "This song has no such stem yet.") : message(code));
  }
}

// Follows a tab being transcribed, and shows it when it is done.
async function watchTab(songName, started = false) {
  let job = await ask("tab_status", { song: songName }).catch(() => null);
  if (!job || !(job.state === "working" || (started && job.state !== "none"))) return;
  while (job.state === "working") {
    if (song?.song !== songName) return;
    tabJob = job; tabView();
    await new Promise((r) => setTimeout(r, 300));
    const next = await ask("tab_status", { song: songName }).catch(() => null);
    if (!next) break;
    job = next;
  }
  tabJob = null;
  if (song?.song !== songName) return;
  if (job.state === "failed") { tabView(); return problem(message(job.error ?? "internal")); }
  const found = await ask("tabs", { song: songName }).catch(() => null);
  if (found && song?.song === songName) {
    if (job.stem) remember(job.stem);
    tabs = found.tabs;
    if (job.stem) tabStem = job.stem;
    hello = await ask("hello").catch(() => hello);
  }
  tabView();
}

// The same notes in another tuning; with no tab yet, the tuning for the next transcription.
async function chooseTuning(tuning) {
  if (!song || tuning === shownTuning()) return;
  if (!tabs[tabStem]) { tabTuning[tabStem] = tuning; return tabView(); }
  const stem = tabStem, songName = song.song;
  await flushTab();
  try {
    const tab = await ask("retune_tab", { song: songName, stem, tuning });
    if (song?.song !== songName) return;
    remember(stem);
    tabs[stem] = tab;
    tabPick = null;
  } catch (code) {
    problem(message(code));
  }
  tabView();
}

const tabNoteAt = (place) => shownTab().notes.findIndex((n) => n.string === place.string && slotOf(n) === place.slot);
function pickTab(place) { tabPick = place; tabTyped = null; tabView(); }

// A digit at the selected place: the fret there; two digits typed quickly make 10-24.
function typeFret(digit) {
  const place = tabPick;
  if (!place) return;
  let fret = digit;
  const k = tabNoteAt(place);
  if (tabTyped && tabTyped.place.slot === place.slot && tabTyped.place.string === place.string
      && performance.now() - tabTyped.at < 1000 && k >= 0 && shownTab().notes[k].fret * 10 + digit <= 24) {
    fret = shownTab().notes[k].fret * 10 + digit;
  }
  tabTyped = { place, at: performance.now() };
  changeTab((tab) => {
    const i = tab.notes.findIndex((n) => n.string === place.string && slotOf(n) === place.slot);
    if (i >= 0) tab.notes[i].fret = fret;
    else {
      tab.notes.push({ t: timeOfSlot(place.slot), string: place.string, fret });
      tab.notes.sort((a, b) => a.t - b.t || a.string - b.string);
    }
  });
}

function removeTabNote() {
  if (!tabPick || tabNoteAt(tabPick) < 0) return;
  const place = tabPick;
  tabTyped = null;
  changeTab((tab) => { tab.notes = tab.notes.filter((n) => !(n.string === place.string && slotOf(n) === place.slot)); });
}

// Moves the selection by 16ths and strings (up is the next higher string).
function moveTabPick(slots, strings) {
  if (!tabPick) return;
  const place = { slot: tabPick.slot + slots, string: Math.min(Math.max(0, tabPick.string + strings), shownTab().tuning.length - 1) };
  pickTab(place);
  if (!state.playing) seek(timeOfSlot(place.slot) - EDGE); // the page, and Space, follow
}

function undoTab() {
  const last = tabHistory.pop();
  if (!last || !song) return;
  tabStem = last.stem;
  tabPick = null;
  if (last.tab) { tabs[last.stem] = last.tab; saveTab(last.stem); }
  else { delete tabs[last.stem]; removeTab(last.stem); } // there was no tab before: none again
  tabView();
}

async function deleteTab() {
  if (!tabs[tabStem]) return;
  const sure = await window.__TAURI__.dialog.ask(
    t("Termasuk perbaikannya. Ctrl+Z mengembalikannya.", "Corrections and all. Ctrl+Z brings it back."),
    { title: t(`Hapus tab ${stemTitle(tabStem)}?`, `Delete the ${stemTitle(tabStem)} tab?`), kind: "warning",
      okLabel: t("Hapus", "Delete"), cancelLabel: t("Batal", "Cancel") }).catch(() => false);
  if (!sure) return;
  const stem = tabStem;
  remember(stem);
  delete tabs[stem];
  tabPick = null;
  removeTab(stem);
  tabView();
}

function removeTab(stem) {
  if (!song) return;
  clearTimeout(tabSaveTimer);
  tabSaveTimer = null;
  ask("delete_tab", { song: song.song, stem }).catch((code) => problem(message(code)));
}

function remember(stem) {
  tabHistory.push({ stem, tab: tabs[stem] ? JSON.parse(JSON.stringify(tabs[stem])) : null });
  if (tabHistory.length > 100) tabHistory.shift();
}

function changeTab(change) {
  const stem = tabStem, tab = JSON.parse(JSON.stringify(shownTab()));
  remember(stem);
  change(tab);
  tabs[stem] = tab;
  saveTab(stem);
  tabView();
}

// Saved shortly after the last change, so typing two digits is one save.
function saveTab(stem) {
  if (!song) return;
  const songName = song.song;
  clearTimeout(tabSaveTimer);
  tabSaveTimer = setTimeout(() => { tabSaveTimer = null; writeTab(songName, stem); }, 500);
}

async function flushTab() {
  if (!tabSaveTimer || !song) return;
  clearTimeout(tabSaveTimer);
  tabSaveTimer = null;
  for (const stem of Object.keys(tabs)) await writeTab(song.song, stem);
}

async function writeTab(songName, stem) {
  const tab = tabs[stem];
  if (!tab) return;
  try {
    await ask("save_tab", { song: songName, stem,
      tab: { tuning_name: tab.tuning_name, notes: tab.notes.map((n) => ({ t: n.t, string: n.string, fret: n.fret })) } });
  } catch (code) {
    problem(message(code));
  }
}

// A song's name as a search: "Guns N' Roses - Sweet Child O' Mine (Lyrics)" is "Guns N' Roses Sweet Child O' Mine".
function tabSearch(title) {
  let text = title.replace(/\([^)]*\)|\[[^\]]*\]|【[^】]*】/g, " ");
  text = text.replace(/\b(official\s+)?(lyrics?|lirik|lyric video|music video|audio|video)\s*$/i, " ");
  text = text.replace(/\s(feat|ft)\b.*$/i, " "); // featured artists
  text = text.replace(/\s+[-–—|]\s+/g, " ");
  return text.split(/\s+/).filter(Boolean).join(" ");
}

function findTab(site) {
  $("sites").hidden = true;
  if (!song) return;
  const query = encodeURIComponent(tabSearch(song.song));
  const url = site === "songsterr" ? `https://www.songsterr.com/?pattern=${query}`
                                   : `https://www.ultimate-guitar.com/search.php?search_type=title&value=${query}`;
  invoke("open_web", { url, title: site === "songsterr" ? "Songsterr" : "Ultimate Guitar" }).catch((code) => problem(String(code)));
}

// The page on show: where the selection is while editing, otherwise where the song is.
function tabPage() {
  const perBar = Math.max(1, line?.per_bar ?? 4), downbeat = line?.downbeat ?? 0;
  let bar;
  if (tabPick && !state.playing) bar = Math.floor((tabPick.slot / 4 - downbeat) / perBar);
  else { const beat = beatAt(state.position); bar = beat < downbeat ? 0 : Math.floor((beat - downbeat) / perBar); }
  return Math.floor(Math.max(0, bar) / 8);
}

function tabView() {
  $("tabSheet").hidden = preview || !song;
  if (!song || preview) return;
  const made = !!tabs[tabStem], perBar = Math.max(1, line?.per_bar ?? 4), page = tabPage();
  $("tabStems").replaceChildren(...tabStems().map((stem) => {
    const b = document.createElement("button");
    b.textContent = stemTitle(stem);
    b.setAttribute("role", "radio");
    b.setAttribute("aria-checked", stem === tabStem);
    b.onclick = () => showTab(stem);
    return b;
  }));
  if (document.activeElement !== $("tabTuning")) {
    $("tabTuning").replaceChildren(...(tabStem === "bass" ? BASS_TUNINGS : GUITAR_TUNINGS).map((n) => new Option(tuningName(n), n)));
    $("tabTuning").value = shownTuning();
  }
  $("tabTuning").title = t("Dengan tab yang sudah ada, nada yang sama diberi senar dan fret baru.", "With a tab already there, the same notes get new strings and frets.");
  $("tabJob").hidden = !tabJob;
  if (tabJob) {
    $("tabProgress").style.width = `${tabJob.progress * 100}%`;
    $("tabStage").textContent = tabJob.stage === "fetching" ? t("Mengunduh model nada…", "Downloading the note model…") : t("Mendengarkan nada…", "Listening for notes…");
  }
  // Only where this computer can run the note model; tabs found online work everywhere.
  $("transcribe").hidden = !!tabJob || !model("notes");
  $("transcribe").textContent = made ? t("Tulis ulang", "Transcribe again") : t("Tulis tab", "Transcribe");
  $("transcribe").disabled = splittingGuitar && tabStem !== "bass";
  $("transcribe").title = made ? t("Menggantikan tab ini, termasuk perbaikannya (Ctrl+Z membatalkan).", "Replaces this tab, corrections and all (Ctrl+Z undoes it).")
                               : t("Membuat draf tab dari stem ini.", "Makes a draft tab from this stem.");
  $("deleteTab").hidden = !!tabJob || !made;
  $("deleteTab").title = t("Hapus tab ini", "Delete this tab");
  $("deleteTab").setAttribute("aria-label", $("deleteTab").title);
  $("findTab").textContent = `🌐 ${word("tab.find")}`;
  $("findTab").title = t("Buka tab lagu ini di Songsterr atau Ultimate Guitar, di jendela tersendiri.", "Look up this song's tab on Songsterr or Ultimate Guitar, in a window of its own.");
  $("tabPager").hidden = !made;
  $("tabBars").textContent = t(`Birama ${page * 8 + 1}–${page * 8 + 8}`, `Bars ${page * 8 + 1}–${page * 8 + 8}`);
  $("tabPrev").disabled = page === 0;
  $("tabNext").disabled = (line?.beats?.length ?? 0) <= (line?.downbeat ?? 0) + (page + 1) * 8 * perBar;
  $("tabPrev").title = t("8 birama sebelumnya", "Previous 8 bars");
  $("tabNext").title = t("8 birama berikutnya", "Next 8 bars");
  $("tabHint").textContent = !made && !tabJob
    ? t("Belum ada tab untuk bagian ini. Tulis tab membuat draf dari stem-nya, atau cari tab online.", "No tab for this part yet. Transcribe makes a draft from its stem, or find a tab online.")
    : t("Draf otomatis, jadi periksa dengan telinga. Klik senar pada satu ketukan 1/16, ketik fret (dua angka untuk 10–24), Delete menghapus, panah berpindah (Shift: satu ketukan), Esc selesai, Ctrl+Z batal.",
        "An automatic draft: check it by ear. Click a string at a 16th, type the fret (two digits for 10–24), Delete removes, arrows move (Shift: a beat), Esc lets go, Ctrl+Z undoes.");
  $("tabRows").hidden = !made;
  if (made) [...$("tabRows").children].forEach((row, k) => drawTabRow(row, page * 8 + k * 4));
}

function turnTab(page) {
  tabPick = null;
  const perBar = Math.max(1, line?.per_bar ?? 4), at = (line?.downbeat ?? 0) + page * 8 * perBar;
  if (line?.beats?.[at] !== undefined) seek(line.beats[at] - EDGE);
  tabView();
}

// Four bars of tab: the strings, the bar lines, the rhythm, the frets and the selection.
function drawTabRow(row, firstBar) {
  const tab = shownTab(), strings = Math.max(1, tab.tuning.length);
  const perBar = Math.max(1, line?.per_bar ?? 4), first = ((line?.downbeat ?? 0) + firstBar * perBar) * 4, count = 16 * perBar;
  const el = row.querySelector("canvas");
  el.style.height = `${TAB.top + TAB.gap * (strings - 1) + TAB.rhythm}px`;
  const { g, w } = canvas(el);
  const step = (w - TAB.margin - 8) / count;
  Object.assign(row.dataset, { first, count, step, strings });
  const x = (slot) => TAB.margin + slot * step, y = (string) => TAB.top + (strings - 1 - string) * TAB.gap;
  const ink = css("--ink"), muted = css("--muted"), board = css("--board"), accent = css("--accent");
  g.font = font(11); g.textAlign = "center"; g.textBaseline = "middle";
  g.strokeStyle = muted; g.globalAlpha = 0.55; g.lineWidth = 1;
  g.beginPath();
  for (let s = 0; s < strings; s++) { g.moveTo(TAB.margin, y(s)); g.lineTo(x(count), y(s)); }
  g.stroke();
  g.globalAlpha = 1; g.fillStyle = muted;
  for (let s = 0; s < strings; s++) g.fillText(tab.tuning[s] !== undefined ? letter(tab.tuning[s]) : "", TAB.margin / 2, y(s));
  g.strokeStyle = ink; g.lineWidth = 1.2; g.textAlign = "left"; g.font = font(10);
  g.beginPath();
  for (let bar = 0; bar <= 4; bar++) {
    const at = x(bar * perBar * 4);
    g.moveTo(at, y(strings - 1)); g.lineTo(at, y(0));
    if (bar < 4) g.fillText(String(firstBar + bar + 1), at + 3, TAB.top - 11);
  }
  g.stroke();
  const notes = tab.notes.map((n) => [slotOf(n) - first, n]).filter(([slot]) => slot >= 0 && slot < count);
  const width = Math.max(step, 14);
  for (let bar = 0; bar < 4; bar++) {
    const start = bar * perBar * 4;
    const onsets = new Set(notes.map(([slot]) => slot).filter((slot) => slot >= start && slot < start + perBar * 4).map((slot) => slot - start));
    drawRhythm(g, rhythm(onsets, perBar), (slot) => x(start + slot) + width / 2, y(0) + 9, y(0) + TAB.rhythm - 6, ink);
  }
  const pick = tabPick && tabPick.slot >= first && tabPick.slot < first + count ? { slot: tabPick.slot - first, string: tabPick.string } : null;
  if (pick) {
    g.fillStyle = accent; g.globalAlpha = 0.3;
    g.fillRect(x(pick.slot), y(pick.string) - TAB.gap / 2, width, TAB.gap);
    g.globalAlpha = 1; g.strokeStyle = accent; g.lineWidth = 1;
    g.strokeRect(x(pick.slot), y(pick.string) - TAB.gap / 2, width, TAB.gap);
  }
  g.textAlign = "center"; g.font = `600 12px "Segoe UI Variable Text", "Segoe UI", system-ui, sans-serif`;
  for (const [slot, note] of notes) {
    const text = String(note.fret), middleX = x(slot) + width / 2, middleY = y(note.string), wide = text.length > 1 ? 15 : 9;
    if (!(pick && pick.slot === slot && pick.string === note.string)) { g.fillStyle = board; g.fillRect(middleX - wide / 2, middleY - 6, wide, 12); }
    g.fillStyle = ink;
    g.fillText(text, middleX, middleY);
  }
}

// How a bar's notes are written in time (the Mac app's rhythm): rests, long notes and beamed groups, in 16ths.
// A tab keeps only when notes start, so each lasts until the next one.
function rhythm(onsets, perBar) {
  const size = perBar * 4, sorted = [...onsets].filter((s) => s >= 0 && s < size).sort((a, b) => a - b), marks = [];
  const inBeat = (b) => sorted.filter((s) => s >= b * 4 && s < b * 4 + 4);
  let beat = 0;
  while (beat < perBar) {
    const start = beat * 4, inside = inBeat(beat);
    if (!inside.length) {
      let empty = 1;
      while (beat + empty < perBar && !inBeat(beat + empty).length) empty++;
      if (beat === 0 && empty === perBar) { marks.push({ rest: size / 2 - 1, length: 16 }); break; } // a whole bar's rest
      let left = empty;
      while (left > 0) {
        const two = left >= 2 && beat % 2 === 0 && perBar % 2 === 0;
        marks.push({ rest: beat * 4, length: two ? 8 : 4 });
        beat += two ? 2 : 1;
        left -= two ? 2 : 1;
      }
      continue;
    }
    if (inside.length === 1 && inside[0] === start) {
      const gap = (sorted.find((s) => s > start) ?? size) - start;
      if (gap >= 4) {
        const length = [16, 12, 8, 4].find((l) => l <= gap && (l < 8 || beat % 2 === 0) && (l < 12 || beat === 0)) ?? 4;
        marks.push({ long: start, length });
        beat += length / 4;
        continue;
      }
    }
    if (inside[0] > start) { // a rest before the first note in the beat: an eighth, a sixteenth, or both
      const gap = inside[0] - start;
      if (gap >= 2) marks.push({ rest: start, length: 2 });
      if (gap % 2 === 1) marks.push({ rest: start + gap - 1, length: 1 });
    }
    marks.push({ group: inside.map((slot, k) => ({ slot, length: (k + 1 < inside.length ? inside[k + 1] : start + 4) - slot })) });
    beat++;
  }
  return marks;
}

// Stems hang from `top`; beams sit at `bottom`. `x(slot)`: the middle of a 16th within the bar.
function drawRhythm(g, marks, x, top, bottom, ink) {
  g.strokeStyle = ink; g.fillStyle = ink; g.lineWidth = 1.2;
  const beam = (from, to, level) => g.fillRect(Math.min(from, to), bottom - 3 - level * 5, Math.abs(to - from) + 1.2, 3);
  const dot = (cx, cy) => { g.beginPath(); g.arc(cx + 4.6, cy, 1.6, 0, Math.PI * 2); g.fill(); };
  const stem = (cx, y1, y2) => { g.beginPath(); g.moveTo(cx, y1); g.lineTo(cx, y2); g.stroke(); };
  for (const mark of marks) {
    if (mark.rest !== undefined) restGlyph(g, mark.length, x(mark.rest), (top + bottom) / 2);
    else if (mark.long !== undefined) { // a quarter, half or whole: a stem, shorter for a half; none for a whole
      const at = x(mark.long);
      if (mark.length < 16) stem(at, top, mark.length >= 8 ? (top + bottom) / 2 : bottom);
      if (mark.length === 12 || mark.length === 6) dot(at, mark.length >= 8 ? (top + bottom) / 2 : bottom);
    } else { // the notes inside one beat, beamed together
      const notes = mark.group;
      for (const n of notes) stem(x(n.slot), top, bottom);
      if (notes.length === 1) { // alone: flags
        const at = x(notes[0].slot);
        for (let level = 0; level < (notes[0].length === 1 ? 2 : 1); level++) {
          const fy = bottom - level * 5;
          g.beginPath(); g.moveTo(at, fy); g.quadraticCurveTo(at + 6, fy - 2, at + 7, fy - 9); g.lineTo(at + 6, fy - 8);
          g.quadraticCurveTo(at + 4, fy - 3, at, fy - 3); g.closePath(); g.fill();
        }
        if (notes[0].length === 3) dot(at, bottom);
        continue;
      }
      beam(x(notes[0].slot), x(notes[notes.length - 1].slot), 0);
      notes.forEach((n, k) => {
        if (n.length === 3) dot(x(n.slot), bottom - 6);
        if (n.length !== 1) return;
        if (k + 1 < notes.length && notes[k + 1].length === 1) beam(x(n.slot), x(notes[k + 1].slot), 1);
        else if (!(k > 0 && notes[k - 1].length === 1)) beam(x(n.slot), x(n.slot) + (k === 0 ? 6 : -6), 1); // a short beam
      });
    }
  }
}

function restGlyph(g, length, cx, cy) {
  g.beginPath();
  if (length === 1 || length === 2) { // an eighth rest; a sixteenth has two hooks
    g.moveTo(cx + 3, cy - 6); g.lineTo(cx - 1, cy + 7); g.stroke();
    for (let hook = 0; hook < (length === 1 ? 2 : 1); hook++) {
      const hy = cy - 5 + hook * 5;
      g.beginPath(); g.arc(cx - 2.2, hy, 1.8, 0, Math.PI * 2); g.fill();
      g.beginPath(); g.moveTo(cx - 2, hy + 1); g.quadraticCurveTo(cx, hy + 2, cx + 3 - hook * 1.5, hy - 1); g.stroke();
    }
  } else if (length === 4) { // a quarter rest
    g.moveTo(cx - 2, cy - 8); g.lineTo(cx + 2, cy - 3); g.lineTo(cx - 2, cy + 1); g.lineTo(cx + 2, cy + 5);
    g.quadraticCurveTo(cx - 4, cy + 4, cx, cy + 9); g.stroke();
  } else { // a half rest sits on a line, a whole rest hangs from one
    g.moveTo(cx - 7, cy); g.lineTo(cx + 7, cy); g.stroke();
    g.fillRect(cx - 4.5, length >= 16 ? cy : cy - 3.5, 9, 3.5);
  }
}

// Where the song is, across the tab; moved many times a second, so on its own.
function tabPlayheads() {
  if ($("tabRows").hidden) return;
  const place = beatPlace(state.position + EDGE, line?.beats ?? []) * 4;
  for (const row of $("tabRows").children) {
    const head = row.querySelector(".tabplay"), at = place - Number(row.dataset.first);
    const shows = at >= 0 && at < Number(row.dataset.count);
    head.style.display = shows ? "block" : "none";
    if (shows) {
      head.style.left = `${TAB.margin + at * Number(row.dataset.step)}px`;
      head.style.top = `${TAB.top - 6}px`;
      head.style.height = `${TAB.gap * (Number(row.dataset.strings) - 1) + 12}px`;
    }
  }
}

for (const row of $("tabRows").children) {
  row.querySelector("canvas").addEventListener("pointerdown", (e) => {
    const box = e.currentTarget.getBoundingClientRect();
    const step = Number(row.dataset.step), first = Number(row.dataset.first), count = Number(row.dataset.count);
    const strings = Number(row.dataset.strings);
    const slot = (e.clientX - box.left - TAB.margin) / step;
    if (slot < 0 || slot >= count) return pickTab(null);
    const string = Math.min(Math.max(0, strings - 1 - Math.round((e.clientY - box.top - TAB.top) / TAB.gap)), strings - 1);
    document.activeElement?.blur(); // typed digits go to the tab, not a cue name
    pickTab({ slot: first + Math.floor(slot), string });
  });
}

// ---- tone clips: a few seconds of one stem, heard alone and saved as a file for TONE3000's search by audio
const CLIP_SHORTEST = 5, CLIP_LONGEST = 20, CLIP_FIRST = 10;

function makeClip(stem, time) {
  if (!song || preview || (stem === 6 && !song.kick) || (stem === 7 && !song.lead)) return;
  stopClipPreview();
  const length = Math.min(CLIP_FIRST, song.seconds), start = Math.min(Math.max(0, time), Math.max(0, song.seconds - length));
  changeClip({ stem, start, end: start + length });
}

function changeClip(fresh) {
  clip = fresh;
  clipView();
  prepareClipFile();
  if (previewingClip) loopClip();
}

function moveClip(start) {
  const length = clip.end - clip.start;
  const at = Math.min(Math.max(0, start), Math.max(0, song.seconds - length));
  changeClip({ ...clip, start: at, end: at + length });
}

// Moves one edge, keeping the clip 5 to 20 seconds long and inside the song.
function resizeClip(start, end) {
  const sized = { ...clip };
  if (start !== undefined) sized.start = Math.min(Math.max(0, start, sized.end - CLIP_LONGEST), sized.end - CLIP_SHORTEST);
  if (end !== undefined) sized.end = Math.max(Math.min(song.seconds, end, sized.start + CLIP_LONGEST), sized.start + CLIP_SHORTEST);
  changeClip(sized);
}

function removeClip() {
  stopClipPreview();
  clip = null;
  clipFile = null;
  clearTimeout(clipTimer);
  clipView();
}

function toggleClipPreview() { if (previewingClip) stopClipPreview(); else startClipPreview(); }

// The clip's track alone, round and round over the clip; the song's own loop, mute and solo come back after.
function startClipPreview() {
  if (!clip || previewingClip) return;
  loopBeforeClip = loop;
  previewingClip = true;
  loopClip();
  applyLevels();
  seek(clip.start);
  if (!state.playing && state.outputs > 0) invoke("play", { countIn: false });
  clipView();
}

function loopClip() { loop = [clip.start, clip.end]; load(); }

function stopClipPreview() {
  if (!previewingClip) return;
  invoke("pause");
  previewingClip = false;
  loop = loopBeforeClip;
  loopBeforeClip = null;
  applyLevels();
  load();
  clipView();
}

// The clip as a file, written a moment after it last changed: mono at 48 kHz, as TONE3000's search by audio takes it.
function prepareClipFile() {
  clearTimeout(clipTimer);
  clipFile = null;
  if (!clip || !song) return;
  const wanted = { ...clip }, songName = song.song;
  clipTimer = setTimeout(async () => {
    const stamp = (s) => { const whole = Math.round(s); return `${Math.floor(whole / 60)}m${String(whole % 60).padStart(2, "0")}s`; };
    try {
      const folder = await invoke("clip_folder");
      const file = `${songName} – ${name(wanted.stem)} ${stamp(wanted.start)}–${stamp(wanted.end)}.wav`.replace(/[\\/:*?"<>|]/g, "-");
      const path = await ask("export_clip", { song: songName, stem: CODES[wanted.stem], start: wanted.start, end: wanted.end,
                                              path: `${folder}/${file}`, search: true });
      if (clip && clip.stem === wanted.stem && clip.start === wanted.start && clip.end === wanted.end) { clipFile = path; clipView(); }
    } catch (code) {
      problem(message(code));
    }
  }, 300);
}

// The clip on its track (drag it, or an edge for 5 to 20 seconds), and its buttons on a line below.
function clipView() {
  document.querySelectorAll(".clipblock, .clipbar").forEach((el) => el.remove());
  if (!clip || !song) return;
  const track = document.querySelector(`.track.stem[data-stem="${clip.stem}"]`);
  if (!track) return;
  const content = track.querySelector(".content"), w = content.clientWidth;
  const block = document.createElement("div");
  block.className = `clipblock${previewingClip ? " on" : ""}`;
  block.innerHTML = '<i class="edge start"></i><i class="edge end"></i>';
  const left = xOf(clip.start, w), right = xOf(clip.end, w);
  block.style.left = `${left}px`;
  block.style.width = `${Math.max(12, right - left)}px`;
  block.addEventListener("pointerdown", (down) => {
    down.stopPropagation();
    down.preventDefault();
    const start = { ...clip }, perPixel = span() / Math.max(w, 1), edge = down.target.closest(".edge");
    const move = (e) => {
      const moved = (e.clientX - down.clientX) * perPixel;
      if (edge?.classList.contains("start")) resizeClip(start.start + moved, undefined);
      else if (edge) resizeClip(undefined, start.end + moved);
      else moveClip(start.start + moved);
    };
    const up = () => { removeEventListener("pointermove", move); removeEventListener("pointerup", up); };
    addEventListener("pointermove", move);
    addEventListener("pointerup", up);
  });
  content.append(block);
  const bar = document.createElement("div");
  bar.className = "clipbar";
  bar.innerHTML = `<div class="spacer"></div><div class="place-bar"><div class="box">
      <span class="muted digits"></span><button class="icon-small play"></button><button class="icon-small show"></button><button class="icon-small x">✕</button>
    </div></div>`;
  const box = bar.querySelector(".box");
  box.children[0].textContent = `${(clip.end - clip.start).toFixed(1)} s`;
  const play = box.querySelector(".play"), show = box.querySelector(".show"), x = box.querySelector(".x");
  play.textContent = previewingClip ? "■" : "▶";
  play.title = t("Dengarkan klip ini saja (Spasi)", "Hear this clip alone (Space)");
  play.onclick = toggleClipPreview;
  const windows = navigator.userAgent.includes("Windows");
  show.textContent = windows ? t("Tampilkan klip di Explorer", "Show clip in Explorer") : t("Tampilkan klip di Finder", "Show clip in Finder");
  show.title = t("Seret file klip ini ke Audio di kotak pencarian TONE3000 untuk mencari capture amp yang paling mirip",
                 "Drag the clip's file onto Audio in TONE3000's search box to find the amp captures that sound most like it");
  show.disabled = !clipFile;
  show.onclick = () => clipFile && invoke("reveal_file", { path: clipFile }).catch((code) => problem(message(code)));
  x.title = t("Hapus klip (Esc)", "Remove the clip (Esc)");
  x.onclick = removeClip;
  track.after(bar);
  box.style.left = `${Math.min(Math.max(0, left), Math.max(0, bar.querySelector(".place-bar").clientWidth - box.offsetWidth))}px`;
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
$("fetchCuda").onclick = fetchCuda;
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
$("addCue").onclick = addCue;
$("transcribe").onclick = transcribe;
$("deleteTab").onclick = deleteTab;
$("tabTuning").onchange = () => chooseTuning($("tabTuning").value);
$("tabPrev").onclick = () => turnTab(tabPage() - 1);
$("tabNext").onclick = () => turnTab(tabPage() + 1);
$("findTab").onclick = () => ($("sites").hidden = !$("sites").hidden);
for (const b of $("sites").children) b.onclick = () => findTab(b.dataset.site);
document.addEventListener("pointerdown", (e) => { if (!e.target.closest(".menu")) $("sites").hidden = true; });
$("saveMix").onclick = saveMix;
$("showFolder").onclick = () => song && invoke("show_folder", { path: song.folder }).catch((code) => problem(message(code)));
$("device").onchange = () => { deviceChoice = $("device").value; ask("save_settings", { change: { device: deviceChoice } }).catch(() => {}); openDevice = null; checkDevices(); };
$("stage").onclick = stageSetup;
$("allTo12").onclick = () => setRoutes({});
$("testOutputs").onclick = testOutputs;
$("splitKick").onclick = splitKick;
$("splitGuitar").onclick = splitGuitar;
$("mergeGuitar").onclick = mergeGuitar;
for (const b of $("guitarBy").children) b.onclick = () => { guitarBy = b.dataset.by; guitarView(); };
$("recCue").onclick = addCueAndRecord;
$("loopOn").onclick = toggleLoop;
$("voiceOn").onclick = toggleVoice;
$("cueLevel").oninput = () => { levels[CUE] = Number($("cueLevel").value); applyLevels(); };
$("half").onclick = () => edit("half");
$("double").onclick = () => edit("double");
$("halfHere").onclick = () => edit("half_here");
$("doubleHere").onclick = () => edit("double_here");
$("beatOne").onclick = () => edit("beat_one");
$("tap").onclick = tapTempo;
$("perBar").onchange = () => edit("meter", { per_bar: Number($("perBar").value) });
$("detectBeats").onclick = () => edit("detect_beats");
$("setTempo").onclick = setTempo;
$("evenOut").onclick = () => { const s = shownStretch(); removeTempoPoint(); edit("set_tempo", { from_bar: s.from, to_bar: s.to }); };
$("atPlayhead").onclick = () => { tempoPoint = null; const s = shownStretch(); setTempoPoint(s.from, s.to, s.bpm); };
$("undoBeats").onclick = () => edit("undo_beats");
$("tpSet").onclick = applyTempoPoint;
$("tpCancel").onclick = removeTempoPoint;
// Numbers taken at each keystroke, while the cursor is in the field: Enter sets the tempo, Esc leaves it.
for (const [id, which] of [["hbFrom", "from"], ["hbTo", "to"], ["hbBpm", "bpm"], ["tpBpm", "bpm"], ["tpUntil", "to"]]) {
  $(id).addEventListener("input", () => {
    const value = Number($(id).value.replace(/\D/g, ""));
    if (!value) return;
    const s = shownStretch();
    setTempoPoint(which === "from" ? value : s.from, which === "to" ? value : s.to, which === "bpm" ? value : s.bpm);
  });
  $(id).addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); $(id).blur(); setTempo(); }
    if (e.key === "Escape") { e.preventDefault(); $(id).blur(); removeTempoPoint(); }
  });
}
$("chordKind").onchange = setChord;
$("newChord").onclick = () => edit("new_chord");
$("removeChord").onclick = () => edit("remove_chord");
$("detectChords").onclick = () => edit("detect_chords");
$("keyMode").onchange = setKey;
$("sidebarOn").onclick = () => { sidebarOn = !sidebarOn; $("sidebar").hidden = !sidebarOn; requestAnimationFrame(redraw); };
seekable(document.querySelector(".track.tempo .content"));
seekable(document.querySelector(".track.cues .content"));
// Editing a tab: digits write the fret, Delete removes, arrows move (Shift: a beat), Esc lets go; Ctrl+Z undoes.
function tabKey(e) {
  if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "z") { undoTab(); return true; }
  if (!tabPick || e.ctrlKey || e.metaKey || e.altKey) return false;
  const shift = e.shiftKey;
  if (e.key === "Escape") pickTab(null);
  else if (e.key === "Backspace" || e.key === "Delete") removeTabNote();
  else if (e.key === "ArrowLeft") moveTabPick(shift ? -4 : -1, 0);
  else if (e.key === "ArrowRight") moveTabPick(shift ? 4 : 1, 0);
  else if (e.key === "ArrowUp") moveTabPick(0, 1);
  else if (e.key === "ArrowDown") moveTabPick(0, -1);
  else if (/^[0-9]$/.test(e.key) && !e.repeat) typeFret(Number(e.key));
  else return false;
  return true;
}

// No web page menu (Reload, Inspect Element) on a right-click; text fields keep theirs, for copy and paste.
document.addEventListener("contextmenu", (e) => {
  if (!e.target.closest("input:not([type=range]):not([type=checkbox]), textarea")) e.preventDefault();
});
document.addEventListener("keydown", (e) => {
  const typing = e.target.matches("input:not([type=range]):not([type=checkbox]), select");
  if (song && !preview && !$("mixer").hidden && !typing && tabKey(e)) { e.preventDefault(); return; }
  if (typing || e.metaKey || e.altKey || e.ctrlKey || e.repeat) return;
  if (!song || $("mixer").hidden) return;
  if (e.key === "Escape" && clip) { e.preventDefault(); return removeClip(); }
  if (e.key === " " && clip) { e.preventDefault(); return toggleClipPreview(); }
  if (preview && e.key !== " " && e.key !== "Enter") return;
  if (e.key === "Escape" && tempoPoint) { e.preventDefault(); return removeTempoPoint(); }
  if (e.key >= "1" && e.key <= "9") { e.preventDefault(); return jump(Number(e.key) - 1); }
  const keys = {
    " ": togglePlay, Enter: () => seek(0), m: () => $("clickOn").disabled || $("clickOn").click(),
    c: addCue, r: addCueAndRecord, l: toggleLoop, v: toggleVoice, t: tapTempo,
    "[": () => want(wanted.speed - 5), "]": () => want(wanted.speed + 5),
    "=": () => zoomTo(zoom * 2), "+": () => zoomTo(zoom * 2), "-": () => zoomTo(zoom * 0.5), "0": fit,
    g: () => { gridOn = !gridOn; $("gridOn").checked = gridOn; drawGrid(); },
  };
  const action = keys[e.key.length === 1 ? e.key.toLowerCase() : e.key];
  if (action) { e.preventDefault(); action(); }
});
new ResizeObserver(() => song && redraw()).observe($("board"));
new ResizeObserver(() => !$("start").hidden && ink()).observe($("ink"));

// ---- the menus: Open Song… and the language, as on the Mac
async function setLanguage(chosen) {
  lang = chosen;
  ask("save_settings", { change: { lang } }).catch(() => {});
  invoke("menu_language", { lang }).catch(() => {});
  translate();
  if (song && !$("mixer").hidden) enterMixer();
  else if (!$("start").hidden) home();
}

window.__TAURI__.event.listen("menu", ({ payload }) => {
  if (payload === "open" && !$("start").hidden) choose();
  else if (payload === "open" && song && !preview) { home().then(choose); }
  else if (payload === "lang-id") setLanguage("id");
  else if (payload === "lang-en") setLanguage("en");
});

(async () => {
  // The splitting engine did not start: say why, instead of an app that does nothing.
  const why = await invoke("helper_problem").catch(() => null);
  if (why) {
    lang = navigator.language.startsWith("id") ? "id" : "en";
    translate();
    $("setupWhy").textContent = why;
    $("setupLog").textContent = t("Rinciannya ada di StemSplitterZ.log, di folder data aplikasi.", "Details are in StemSplitterZ.log, in the app's data folder.");
    show("setup");
    return;
  }
  try {
    hello = await ask("hello");
    lang = hello.settings.lang ?? (navigator.language.startsWith("id") ? "id" : "en");
    invoke("menu_language", { lang }).catch(() => {});
    routes = hello.settings.routes ?? {};
    deviceChoice = hello.settings.device ?? "";
  } catch (code) {
    problem(message(code));
  }
  translate();
  await checkDevices();
  home();
  tick();
})();
