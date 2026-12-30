// StemSplitterZ's window: the helper does the splitting (ask), the engine the sound (invoke), as in the Mac app.
const { invoke } = window.__TAURI__.core;
const { open } = window.__TAURI__.dialog;

const STEMS = ["drums", "bass", "vocals", "guitar", "piano", "other", "kick", "lead"]; // the engine's order
const CLICK = 8;
const $ = (id) => document.getElementById(id);

let lang = "en";
let hello = null;
let song = null; // the song in the mixer: the helper's "song" reply
let job = null;
const mix = STEMS.map(() => ({ level: 1, mute: false, solo: false }));
let clickOn = false;

// ---- words, in English and Indonesian, as the Mac app has them
const WORDS = {
  "start.title": ["Pisahkan lagu menjadi stem", "Split a song into stems"],
  "start.what": ["Drum, bas, vokal, gitar, piano, dan lainnya, masing-masing dengan volumenya sendiri.",
                 "Drums, bass, vocals, guitar, piano and the rest, each with its own volume."],
  "start.choose": ["Pilih lagu…", "Choose a song…"],
  "start.recent": ["Lagu terakhir", "Recent songs"],
  "start.none": ["Belum ada lagu yang dipisahkan.", "No songs split yet."],
  "split.cancel": ["Batal", "Cancel"],
  "mixer.click": ["Metronom", "Metronome"],
  "mixer.off": ["Mati", "Off"],
  "mixer.on": ["Nyala", "On"],
};
const NAMES = {
  drums: ["Drum", "Drums"], bass: ["Bas", "Bass"], vocals: ["Vokal", "Vocals"], guitar: ["Gitar", "Guitar"],
  piano: ["Piano", "Piano"], other: ["Lainnya", "Other"], kick: ["Kick", "Kick"], lead: ["Melodi", "Lead"],
};
const t = (id, en) => (lang === "id" ? id : en);
const word = (key) => t(...WORDS[key]);

function translate() {
  document.documentElement.lang = lang;
  $("language").textContent = lang === "id" ? "ID" : "EN";
  for (const el of document.querySelectorAll("[data-t]")) el.textContent = word(el.dataset.t);
  $("clicker").textContent = word(clickOn ? "mixer.on" : "mixer.off");
  if (hello) {
    $("limits").textContent = t(
      `${hello.extensions.join(", ").toUpperCase()}. Maksimal ${hello.max_minutes} menit dan ${hello.max_megabytes} MB.`,
      `${hello.extensions.join(", ").toUpperCase()}. Up to ${hello.max_minutes} minutes and ${hello.max_megabytes} MB.`);
  }
}

// The helper's error codes, said as the Mac app says them.
function message(code) {
  const said = {
    format: ["Format ini tidak didukung.", "This format isn't supported."],
    too_long: ["Lagu ini terlalu panjang. Potong dulu, lalu coba lagi.", "This song is too long. Trim it, then try again."],
    too_big: ["File ini terlalu besar. Coba versi FLAC atau MP3.", "This file is too large. Try a FLAC or MP3 version."],
    unreadable: ["Lagu ini tidak bisa dibaca.", "This song can't be read."],
    model: ["Model belum bisa dimuat. Sambungkan internet untuk mengunduhnya, lalu coba lagi.",
            "The model couldn't be loaded. Connect to the internet to download it, then try again."],
    memory: ["Memori tidak cukup.", "Not enough memory."],
    gpu: ["Kartu grafis ini tidak bisa menjalankan model ini; model ini tidak ditawarkan lagi.",
          "This graphics card couldn't run this model, so it won't be offered again."],
    helper: ["Mesin pemisah tidak berjalan. Rinciannya ada di StemSplitterZ.log.",
             "The splitting engine isn't running. Details are in StemSplitterZ.log."],
  }[code];
  return said ? t(...said) : t("Ada yang gagal: ", "Something failed: ") + code;
}

let problemTimer;
function problem(text) {
  $("problem").textContent = text;
  $("problem").hidden = false;
  clearTimeout(problemTimer);
  problemTimer = setTimeout(() => ($("problem").hidden = true), 6000);
}

async function ask(method, params = {}) {
  return invoke("ask", { method, params });
}

const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

function show(screen, where = "") {
  for (const id of ["start", "splitting", "mixer"]) $(id).hidden = id !== screen;
  $("where").textContent = where;
}

// ---- start
async function home() {
  invoke("pause");
  song = null;
  show("start");
  try {
    const songs = await ask("songs");
    $("songs").replaceChildren(...songs.map((s) => {
      const item = document.createElement("li");
      const button = document.createElement("button");
      button.innerHTML = `<span></span><span class="length">${clock(s.seconds)}</span>`;
      button.firstChild.textContent = s.song;
      button.onclick = () => openSong(s.song);
      item.append(button);
      return item;
    }));
    $("nosongs").hidden = songs.length > 0;
  } catch (code) {
    problem(message(code));
  }
}

async function choose() {
  const path = await open({ multiple: false, filters: [{ name: t("Audio", "Audio"), extensions: hello?.extensions ?? ["wav", "mp3", "flac", "m4a"] }] });
  if (!path) return;
  try {
    job = await ask("split", { path });
    follow();
  } catch (code) {
    problem(message(code));
  }
}

// ---- splitting
const STAGES = {
  waiting: ["Menunggu", "Waiting"], reading: ["Membaca lagu", "Reading the song"], model: ["Menyiapkan model", "Preparing the model"],
  fetching: ["Mengunduh model (sekali saja)", "Downloading the model (only once)"],
  separating: ["Memisahkan stem", "Splitting stems"], saving: ["Menyimpan stem, ketukan, dan akor", "Saving stems, beats and chords"],
};

async function follow() {
  show("splitting");
  $("splitname").textContent = job.name;
  while (job && (job.state === "waiting" || job.state === "working")) {
    const stage = STAGES[job.stage] ? t(...STAGES[job.stage]) : job.stage;
    $("stage").textContent = `${stage} ${Math.round(job.progress * 100)}%`;
    $("progress").style.width = `${job.progress * 100}%`;
    await new Promise((r) => setTimeout(r, 400));
    try { job = await ask("job", { id: job.id }); } catch (code) { problem(message(code)); return home(); }
  }
  if (!job) return;
  if (job.state === "done") return openSong(job.song);
  if (job.state === "failed") problem(message(job.error));
  home();
}

async function cancel() {
  if (job) await ask("cancel", { id: job.id }).catch(() => {});
  job = null;
  home();
}

// ---- mixer
async function openSong(name) {
  try {
    song = await ask("song", { song: name });
    const view = await ask("view", { song: name }).catch(() => null);
    const files = STEMS.map((stem) => ((stem === "kick" && !song.kick) || (stem === "lead" && !song.lead)) ? "" : `${song.folder}/${stem}.wav`);
    await invoke("load", { files, beats: view?.beats ?? [], downbeat: view?.downbeat ?? 0, perBar: view?.per_bar ?? 4, speed: 100, family: 0 });
    show("mixer", name);
    $("length").textContent = clock(song.seconds);
    $("seek").max = song.seconds;
    $("facts").textContent = view ? `${Math.round(view.bpm)} BPM · ${view.key_letter} ${t(view.key_mode === "minor" ? "minor" : "mayor", view.key_mode)}` : "";
    rows();
    applyMix();
  } catch (code) {
    problem(message(code));
    home();
  }
}

function rows() {
  const present = STEMS.map((stem) => !((stem === "kick" && !song.kick) || (stem === "lead" && !song.lead)));
  $("rows").replaceChildren(...STEMS.map((stem, i) => {
    if (!present[i]) return document.createComment(stem);
    const row = document.createElement("div");
    row.className = "row";
    row.dataset.stem = i;
    row.innerHTML = `<span class="name"></span><canvas></canvas>
      <button class="toggle mute" title="Mute">M</button><button class="toggle solo" title="Solo">S</button>
      <input type="range" min="0" max="1.5" step="0.01" value="${mix[i].level}" aria-label="Volume">`;
    row.querySelector(".name").textContent = t(...NAMES[stem]);
    row.querySelector(".mute").onclick = () => { mix[i].mute = !mix[i].mute; applyMix(); };
    row.querySelector(".solo").onclick = () => { mix[i].solo = !mix[i].solo; applyMix(); };
    row.querySelector("input").oninput = (e) => { mix[i].level = Number(e.target.value); applyMix(); };
    requestAnimationFrame(() => draw(row.querySelector("canvas"), song.peaks[i] ?? []));
    return row;
  }));
}

function draw(canvas, peaks) {
  const scale = window.devicePixelRatio || 1;
  const width = canvas.clientWidth, height = canvas.clientHeight;
  canvas.width = width * scale;
  canvas.height = height * scale;
  const g = canvas.getContext("2d");
  g.scale(scale, scale);
  g.fillStyle = getComputedStyle(document.documentElement).getPropertyValue("--wave-on");
  const top = Math.max(...peaks, 0.001);
  for (let x = 0; x < width; x++) {
    const p = peaks[Math.floor((x / width) * peaks.length)] ?? 0;
    const h = Math.max(1, (p / top) * (height - 4));
    g.fillRect(x, (height - h) / 2, 1, h);
  }
}

function applyMix() {
  const soloing = mix.some((m) => m.solo);
  mix.forEach((m, i) => {
    const on = !m.mute && (!soloing || m.solo);
    invoke("mix", { source: i, level: m.level, on });
    const row = document.querySelector(`.row[data-stem="${i}"]`);
    if (row) {
      row.classList.toggle("silent", !on);
      row.querySelector(".mute").classList.toggle("on", m.mute);
      row.querySelector(".solo").classList.toggle("on", m.solo);
    }
  });
  invoke("mix", { source: CLICK, level: 1, on: clickOn });
  $("clicker").classList.toggle("on", clickOn);
  $("clicker").textContent = word(clickOn ? "mixer.on" : "mixer.off");
}

let seeking = false;
async function tick() {
  if (song) {
    const s = await invoke("status");
    $("play").textContent = s.playing ? "❚❚" : "▶";
    if (!seeking) $("seek").value = s.position;
    $("time").textContent = clock(s.position);
  }
  setTimeout(tick, 100);
}

async function toggle() {
  if (!song) return;
  const s = await invoke("status");
  if (s.playing) invoke("pause"); else invoke("play", { countIn: false });
}

// ---- wiring
$("home").onclick = home;
$("choose").onclick = choose;
$("cancel").onclick = cancel;
$("play").onclick = toggle;
$("seek").oninput = () => { seeking = true; $("time").textContent = clock(Number($("seek").value)); };
$("seek").onchange = () => { invoke("seek", { time: Number($("seek").value) }); seeking = false; };
$("clicker").onclick = () => { clickOn = !clickOn; applyMix(); };
$("language").onclick = () => {
  lang = lang === "id" ? "en" : "id";
  ask("save_settings", { change: { lang } }).catch(() => {});
  translate();
  if (song) rows(), applyMix();
};
document.addEventListener("keydown", (e) => {
  if (e.code === "Space" && e.target.tagName !== "INPUT") { e.preventDefault(); toggle(); }
});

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
