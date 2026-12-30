"""One separation at a time, on one long-lived thread that owns the model."""
import json
import logging
import math
import queue
import re
import shutil
import tempfile
import threading
import uuid
from datetime import datetime
from pathlib import Path

import numpy as np
import soundfile as sf

from . import ALL_STEMS, STEMS, audio, beats, chords, drums, engine, guitar, paths, progressive, settings, tabs, voice
from .practice import Practice

log = logging.getLogger("stemsplitterz")
META = ".stemsplitterz.json"
WAVE_RATE = 50  # detailed waveform peaks per second
TIMELINE = ".ssz-timeline.json"  # beats, chords and cues, editable
GUITAR = ".ssz-guitar.json"  # how the guitar stem split into lead and rhythm
VOICES = ".ssz-voices"  # cue names recorded in the user's own voice
TABS = ".ssz-tabs.json"  # tabs by stem, as transcribed and then corrected
VOICE_NAME = re.compile(r"^[0-9a-f]{24}\.wav$")
VOICE_SECONDS = 6
CLIP_SHORTEST, CLIP_LONGEST = 5.0, 20.0  # seconds a tone clip may last
SEARCH_RATE = 48000  # a tone clip for an audio search: mono at this rate


def safe_name(name: str) -> str:
    name = re.sub(r'[\x00-\x1f/\\:*?"<>|]+', " ", Path(name).stem)
    return re.sub(r"\s+", " ", name).strip(" .")[:80] or "Song"


class Studio:
    def __init__(self):
        self.lock = threading.Lock()
        self.jobs = {}
        self.queue = queue.Queue()
        self.engine, self.engine_model = None, None
        self.gpu = threading.Lock()  # one model on the GPU at a time: a song split, or a guitar split
        self.lead_model = None
        self.guitar_jobs = {}  # song: {"state", "stage", "progress", "error", "result"}
        self.kick_model = None
        self.kick_jobs = {}  # song: {"state", "stage", "progress", "error"}
        self.note_model = None
        self.tab_jobs = {}  # song: {"state", "stage", "progress", "error", "stem"}
        self.tab_lock = threading.Lock()
        self.meta_lock = threading.RLock()  # the kick and the lead split may both update a song's peaks
        self.timeline_lock = threading.Lock()
        self.practice = Practice(paths.CACHE)
        shutil.rmtree(paths.PREVIEW, ignore_errors=True)  # left by an earlier run
        threading.Thread(target=self._work, daemon=True).start()

    # ---- jobs -----------------------------------------------------------
    def busy(self) -> bool:
        with self.lock:
            return any(j["state"] in ("waiting", "working") for j in self.jobs.values())

    def submit(self, source: Path, name: str, keep: bool = False) -> dict:
        job = {"id": uuid.uuid4().hex, "name": safe_name(name), "state": "waiting",
               "stage": "waiting", "progress": 0.0, "error": None, "song": None,
               "preview": None, "_focus": None, "_source": source, "_keep": keep, "_cancel": threading.Event(),
               "_model": engine.usable(settings.load()["model"])}
        with self.lock:
            self.jobs[job["id"]] = job
        self.queue.put(job)
        return self.public(job)

    def submit_url(self, url: str) -> dict:
        """Download audio from a URL with yt-dlp, then split it."""
        from . import ytdlp
        url = ytdlp.validate_url(url)
        info = ytdlp.probe(url)
        name = safe_name(info["title"])
        paths.CACHE.mkdir(parents=True, exist_ok=True)
        tmpdir = tempfile.mkdtemp(prefix="ssz-dl-", dir=str(paths.CACHE))
        job = {"id": uuid.uuid4().hex, "name": name, "state": "waiting",
               "stage": "downloading", "progress": 0.0, "error": None, "song": None,
               "preview": None, "_focus": None, "_source": None, "_keep": False,
               "_cancel": threading.Event(), "_url": url, "_tmpdir": tmpdir, "_model": engine.usable(settings.load()["model"])}
        with self.lock:
            self.jobs[job["id"]] = job
        self.queue.put(job)
        return self.public(job)

    @staticmethod
    def public(job: dict) -> dict:
        return {k: v for k, v in job.items() if not k.startswith("_")}

    def get(self, job_id: str):
        with self.lock:
            job = self.jobs.get(job_id)
            return self.public(job) if job else None

    def focus(self, job_id: str, seconds) -> bool:
        """The listener moved: split that part next."""
        with self.lock:
            job = self.jobs.get(job_id)
        if not job:
            return False
        job["_focus"] = None if seconds is None else max(0.0, float(seconds))
        return True

    def cancel(self, job_id: str) -> bool:
        with self.lock:
            job = self.jobs.get(job_id)
        if not job:
            return False
        job["_cancel"].set()
        return True

    def _work(self):
        while True:
            job = self.queue.get()
            try:
                if "_url" in job:
                    self._download_and_process(job)
                else:
                    self._process(job)
            except engine.Cancelled:
                job["state"] = "cancelled"
            except audio.StemError as exc:
                log.warning("Job failed (%s): %s", exc.code, exc)
                job.update(state="failed", error=exc.code)
            except MemoryError:
                job.update(state="failed", error="memory")
            except Exception:
                log.exception("Separation failed")
                job.update(state="failed",
                           error="model" if job["stage"] in ("model", "fetching") else "internal")
            finally:
                if not job["_keep"] and job.get("_source"):
                    Path(job["_source"]).unlink(missing_ok=True)
                tmpdir = job.get("_tmpdir")
                if tmpdir:
                    shutil.rmtree(tmpdir, ignore_errors=True)

    def _download_and_process(self, job):
        """Download audio from a URL, then run the normal split pipeline."""
        from . import ytdlp

        job.update(state="working", stage="downloading")

        def on_progress(fraction):
            if job["_cancel"].is_set():
                raise engine.Cancelled
            job["progress"] = round(float(fraction) * 0.1, 4)  # download is 0–10%

        def on_fetch(fraction):  # the first song from a URL, without ffmpeg on the Mac
            if job["_cancel"].is_set():
                raise engine.Cancelled
            job.update(stage="ffmpeg", progress=round(float(fraction), 4))

        audio_path = ytdlp.download(
            job["_url"], job["_tmpdir"],
            on_progress=on_progress, cancel=job["_cancel"], on_fetch=on_fetch)
        job["stage"] = "downloading"
        job["_source"] = audio_path
        job["_keep"] = False  # temp file, delete after split
        self._process(job)

    def _process(self, job):
        def step(fraction):
            if job["_cancel"].is_set():
                raise engine.Cancelled
            job["progress"] = round(float(fraction), 4)

        step(0)
        job.update(state="working", stage="reading")
        mix = audio.load(job["_source"])
        step(0)
        if self.engine is None or self.engine_model != job["_model"]:
            self.engine = None  # the old model's memory goes before the new one arrives
            job["stage"] = "model"

            def fetching(fraction):  # the first time BS-RoFormer SW is chosen
                step(0)  # cancelled?
                job.update(stage="fetching", progress=round(float(fraction), 4))

            self.engine = engine.load(job["_model"], fetching)
            self.engine_model = job["_model"]
        job["stage"] = "separating"
        # Only the newest preview is kept: the app may still be playing it.
        shutil.rmtree(paths.PREVIEW, ignore_errors=True)
        folder = paths.PREVIEW / job["id"]
        run = progressive.Run(str(folder), mix)
        level = (float(mix.mean()), float(mix.mean(0).std()) + 1e-8)

        def separate(window, part):
            def inner(fraction):
                step(0)  # cancelled?
                part(fraction)
            with self.gpu:
                return self.engine.run(window, inner, level)

        def progress(ready, fraction):
            step(min(fraction, 0.98))
            if ready is not None:
                job["preview"] = {"files": run.files, "seconds": mix.shape[1] / audio.RATE,
                                  "cell": progressive.CELL, "ready": ready,
                                  "peaks": progressive.peaks(run.views, mix.shape[1])}

        try:
            run.go(separate, progress, lambda: job["_focus"])
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        step(0.99)
        job["stage"] = "saving"
        job["song"] = self._save(job["name"], run.stems(), step, job.get("_url"))
        # The kick job starts before the song is called done, so whoever asks right after
        # "done" finds it already working; it runs in the background, the song is ready without it.
        chosen = settings.load()
        for wanted, possible, start in ((chosen["kick"], self.kick_possible, self.split_kick),
                                        (chosen["lead"], self.lead_possible, lambda song: self.split_guitar(song, "model"))):
            if wanted and possible():
                try:
                    start(job["song"])
                except audio.StemError:
                    pass  # a silent drum or guitar stem: nothing to split
        job.update(progress=1.0, state="done")

    def _save(self, name, stems, step, url=None) -> str:
        paths.OUTPUT.mkdir(parents=True, exist_ok=True)
        folder, n = paths.OUTPUT / name, 2
        while folder.exists():
            folder, n = paths.OUTPUT / f"{name} {n}", n + 1
        work = paths.OUTPUT / f".{uuid.uuid4().hex}.partial"
        work.mkdir()
        try:
            scale = audio.shared_scale(stems)
            peaks = {}
            for stem in STEMS:
                step(0.99)
                data = stems[stem] * scale
                audio.write(work / f"{stem}.wav", data)
                peaks[stem] = audio.peaks(data)
            step(0.99)
            try:
                timeline = {**beats.detect(stems), "cues": []}
                timeline |= self._find_chords(stems, timeline)
                (work / TIMELINE).write_text(json.dumps(timeline))
            except Exception:  # never lose finished stems over the metronome
                log.exception("Beat or chord detection failed")
            meta = {"title": folder.name, "frames": int(data.shape[1]), "rate": audio.RATE,
                    "engine": self.engine.label, "peaks": peaks,
                    "created": datetime.now().isoformat(timespec="seconds")}
            if url:
                meta["url"] = url  # where the song came from, shown under its title
            # What is split off after this song, chosen now: it resumes when reopened only if it was
            # cut short (the app quit), and songs made before never start splitting by themselves.
            chosen = settings.load()
            meta["planned"] = [part for part, wanted, possible in (("kick", chosen["kick"], self.kick_possible),
                                                                   ("lead", chosen["lead"], self.lead_possible))
                               if wanted and possible()]
            (work / META).write_text(json.dumps(meta))
            work.rename(folder)  # the finished folder appears all at once
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return folder.name

    # ---- finished songs -------------------------------------------------
    def folder(self, song: str) -> Path:
        """Resolve a song name from the app; only direct children count."""
        folder = paths.OUTPUT / song
        if not song or song != Path(song).name or song.startswith(".") \
                or not (folder / META).is_file():
            raise KeyError(song)
        old_lead, old_rhythm = folder / "guitar-lead.wav", folder / "guitar-rhythm.wav"
        if old_lead.is_file() and old_rhythm.is_file() and not (folder / "lead.wav").exists():
            with self.meta_lock:  # requests come on several threads; only one renames
                if old_lead.is_file() and not (folder / "lead.wav").exists():
                    # Split before lead and rhythm were stems of their own: the same two files, renamed.
                    old_lead.replace(folder / "lead.wav")
                    old_rhythm.replace(folder / "guitar.wav")
                    self._set_peaks(folder, ("lead", "guitar"))
        return folder

    def _set_peaks(self, folder, stems):
        """The saved waveform of `stems` again, from their files."""
        with self.meta_lock:
            meta = json.loads((folder / META).read_text())
            for stem in stems:
                meta["peaks"][stem] = audio.peaks(sf.read(str(folder / f"{stem}.wav"), dtype="float32", always_2d=True)[0].T)
            (folder / f"{META}.part").write_text(json.dumps(meta))
            (folder / f"{META}.part").replace(folder / META)

    def songs(self) -> list:
        found = []
        if paths.OUTPUT.is_dir():
            for meta in paths.OUTPUT.glob(f"*/{META}"):
                try:
                    data = json.loads(meta.read_text())
                    found.append({"song": meta.parent.name, "created": data["created"],
                                  "seconds": data["frames"] / data["rate"]})
                except (ValueError, KeyError, OSError):
                    continue
        return sorted(found, key=lambda s: s["created"], reverse=True)[:30]

    def song(self, song: str) -> dict:
        folder = self.folder(song)
        return {**json.loads((folder / META).read_text()), "song": song, "folder": str(folder)}

    def guitar_split(self, song: str):
        """The report of an earlier lead/rhythm split, or None."""
        folder = self.folder(song)
        try:
            if (folder / "lead.wav").is_file():
                return json.loads((folder / GUITAR).read_text())
        except (OSError, ValueError):
            pass
        return None

    @staticmethod
    def lead_possible() -> bool:
        return any(m["id"] == "lead-rhythm" and m["available"] for m in engine.models())

    def split_guitar(self, song: str, by: str = "stereo") -> dict:
        """Starts splitting the guitar stem into lead and rhythm, by "stereo" (the mix) or by "model"
        (the lead guitar model); `guitar_status` follows it. Afterwards lead.wav is the lead and
        guitar.wav the rhythm, which add back up to the whole guitar."""
        if by not in ("stereo", "model"):
            raise ValueError("unknown method")
        folder = self.folder(song)
        stem = sf.read(str(folder / "guitar.wav"), dtype="float32", always_2d=True)[0].T
        if (folder / "lead.wav").is_file():  # split again: from the whole guitar, not the last rhythm
            stem = stem + sf.read(str(folder / "lead.wav"), dtype="float32", always_2d=True)[0].T
        if np.abs(stem).max() < 1e-4:
            raise audio.StemError("empty")  # this song's guitar stem is silent
        with self.lock:
            job = self.guitar_jobs.get(song)
            if job and job["state"] == "working":
                return dict(job)
            job = self.guitar_jobs[song] = {"state": "working", "stage": "splitting", "progress": 0.0,
                                            "error": None, "result": None}
        threading.Thread(target=self._split_guitar, args=(folder, stem, by, job), daemon=True).start()
        return dict(job)

    def merge_guitar(self, song: str) -> dict:
        """Lead and rhythm back into one guitar stem: the whole guitar as it was split from the song."""
        folder = self.folder(song)
        with self.lock:
            job = self.guitar_jobs.get(song)
            if job and job["state"] == "working":
                raise ValueError("the guitar is being split")
        if not (folder / "lead.wav").is_file():
            return {"merged": False}  # one guitar already
        with self.meta_lock:
            whole = sum(sf.read(str(folder / f"{name}.wav"), dtype="float32", always_2d=True)[0] for name in ("guitar", "lead"))
            audio.write(folder / ".guitar.part.wav", whole.T, "FLOAT")
            (folder / ".guitar.part.wav").replace(folder / "guitar.wav")
            (folder / "lead.wav").unlink()
            (folder / GUITAR).unlink(missing_ok=True)
            meta = json.loads((folder / META).read_text())
            meta["peaks"].pop("lead", None)
            meta["peaks"]["guitar"] = audio.peaks(whole.T)
            meta["planned"] = [part for part in meta.get("planned", []) if part != "lead"]  # not split again on reopening
            (folder / f"{META}.part").write_text(json.dumps(meta))
            (folder / f"{META}.part").replace(folder / META)
        with self.lock:
            self.guitar_jobs.pop(song, None)
        return {"merged": True}

    def guitar_status(self, song: str) -> dict:
        self.folder(song)
        with self.lock:
            job = self.guitar_jobs.get(song)
            return dict(job) if job else {"state": "none", "stage": "", "progress": 0.0, "error": None,
                                          "result": self.guitar_split(song)}

    def _split_guitar(self, folder, stem, by, job):
        try:
            if by == "stereo":
                lead, rhythm, found = guitar.split(stem)
            else:
                if self.lead_model is None:
                    def fetching(fraction):  # the first time: download it
                        job.update(stage="fetching", progress=round(float(fraction), 4))
                    self.lead_model = guitar.lead_model(fetching)
                job.update(stage="splitting", progress=0.0)
                with self.gpu:
                    lead = self.lead_model.lead(stem, lambda f: job.update(progress=round(float(f), 4)))
                rhythm = stem - lead
                found = {"suitable": True, "reason": "", "wide": 0.0, "middle": 0.0, "side": 0.0}
            found["method"] = by
            for name, part in (("lead", lead), ("guitar", rhythm)):
                # Float: a part may peak past full scale where the whole guitar did not; 24 bits would clip it.
                audio.write(folder / f".{name}.part.wav", part, "FLOAT")
            (folder / GUITAR).write_text(json.dumps(found))
            # The lead first: a crash before the guitar is replaced leaves the lead twice, never none.
            (folder / ".lead.part.wav").replace(folder / "lead.wav")
            (folder / ".guitar.part.wav").replace(folder / "guitar.wav")
            self._set_peaks(folder, ("lead", "guitar"))
            job.update(state="done", progress=1.0, result=found)
        except audio.StemError as problem:
            log.warning("Guitar split failed (%s): %s", problem.code, problem)
            job.update(state="failed", error=problem.code)
        except Exception:
            log.exception("Guitar split failed")
            job.update(state="failed", error="model" if job["stage"] == "fetching" else "internal")

    # ---- the kick, split off the drums --------------------------------
    @staticmethod
    def kick_possible() -> bool:
        return any(m["id"] == "drumsep" and m["available"] for m in engine.models())

    def split_kick(self, song: str) -> dict:
        """Starts splitting the kick off the drum stem; `kick_status` follows it. Afterwards
        kick.wav is the kick and drums.wav the rest, which add back up to the old drums."""
        folder = self.folder(song)
        if (folder / "kick.wav").is_file():
            return {"state": "done", "stage": "", "progress": 1.0, "error": None}  # already apart
        stem = sf.read(str(folder / "drums.wav"), dtype="float32", always_2d=True)[0].T
        if np.abs(stem).max() < 1e-4:
            raise audio.StemError("empty")
        with self.lock:
            job = self.kick_jobs.get(song)
            if job and job["state"] == "working":
                return dict(job)
            job = self.kick_jobs[song] = {"state": "working", "stage": "splitting", "progress": 0.0, "error": None}
        threading.Thread(target=self._split_kick, args=(folder, stem, job), daemon=True).start()
        return dict(job)

    def kick_status(self, song: str) -> dict:
        folder = self.folder(song)
        with self.lock:
            job = self.kick_jobs.get(song)
            if job:
                return dict(job)
        done = (folder / "kick.wav").is_file()
        return {"state": "done" if done else "none", "stage": "", "progress": 1.0 if done else 0.0, "error": None}

    def _split_kick(self, folder, stem, job):
        try:
            if self.kick_model is None:
                def fetching(fraction):  # the first time: download it
                    job.update(stage="fetching", progress=round(float(fraction), 4))
                self.kick_model = drums.model(fetching)
            job.update(stage="splitting", progress=0.0)
            with self.gpu:
                kick = self.kick_model.kick(stem, lambda f: job.update(progress=round(float(f), 4)))
            kit = stem - kick
            for name, part in (("kick", kick), ("drums", kit)):
                # Float: a part may peak past full scale where the whole kit did not; 24 bits would clip it.
                audio.write(folder / f".{name}.part.wav", part, "FLOAT")
            # The kick first: a crash before the drums are replaced leaves a kick twice, never none.
            (folder / ".kick.part.wav").replace(folder / "kick.wav")
            (folder / ".drums.part.wav").replace(folder / "drums.wav")
            self._set_peaks(folder, ("kick", "drums"))
            job.update(state="done", progress=1.0)
        except audio.StemError as problem:
            log.warning("Kick split failed (%s): %s", problem.code, problem)
            job.update(state="failed", error=problem.code)
        except Exception:
            log.exception("Kick split failed")
            job.update(state="failed", error="model" if job["stage"] == "fetching" else "internal")

    # ---- tabs, transcribed from a guitar or bass stem, then corrected by hand ----------
    def tabs(self, song: str) -> dict:
        """Every tab of a song, by stem: {"tabs": {stem: {"tuning_name", "tuning", "notes"}}}."""
        folder = self.folder(song)
        try:
            found = json.loads((folder / TABS).read_text()).get("tabs", {})
        except (OSError, ValueError):
            found = {}
        return {"tabs": {stem: tab for stem, tab in found.items() if stem in tabs.STEMS}}

    def _write_tab(self, folder, stem, name, notes) -> dict:
        tab = {"tuning_name": name, "tuning": tabs.TUNINGS[name], "notes": notes}
        with self.tab_lock:
            try:
                every = json.loads((folder / TABS).read_text())
            except (OSError, ValueError):
                every = {"tabs": {}}
            every.setdefault("tabs", {})[stem] = tab
            (folder / f"{TABS}.part").write_text(json.dumps(every))
            (folder / f"{TABS}.part").replace(folder / TABS)
        return tab

    @staticmethod
    def _tab_strings(stem):
        return 4 if stem == "bass" else 6

    def transcribe(self, song: str, stem: str, tuning: str) -> dict:
        """Starts making a tab of `stem` ("lead", "guitar" or "bass") in `tuning`; `tab_status` follows it.
        It replaces that stem's tab, edits and all."""
        folder = self.folder(song)
        if stem not in tabs.STEMS or tuning not in tabs.TUNINGS or len(tabs.TUNINGS[tuning]) != self._tab_strings(stem):
            raise ValueError("unknown stem or tuning")
        if not tabs.available() and engine.default_engine() != "fake":
            raise audio.StemError("model", "the note model needs ONNX Runtime")
        if not (folder / f"{stem}.wav").is_file():
            raise KeyError(stem)
        sound = sf.read(str(folder / f"{stem}.wav"), dtype="float32", always_2d=True)
        if np.abs(sound[0]).max() < 1e-4:
            raise audio.StemError("empty")
        with self.lock:
            job = self.tab_jobs.get(song)
            if job and job["state"] == "working":
                return dict(job)
            job = self.tab_jobs[song] = {"state": "working", "stage": "listening", "progress": 0.0, "error": None, "stem": stem}
        threading.Thread(target=self._transcribe, args=(song, folder, stem, tuning, sound, job), daemon=True).start()
        return dict(job)

    def tab_status(self, song: str) -> dict:
        self.folder(song)
        with self.lock:
            job = self.tab_jobs.get(song)
            return dict(job) if job else {"state": "none", "stage": "", "progress": 0.0, "error": None, "stem": None}

    def _transcribe(self, song, folder, stem, tuning, sound, job):
        try:
            if self.note_model is None:
                def fetching(fraction):  # the first time: download it (230 KB)
                    job.update(stage="fetching", progress=round(float(fraction), 4))
                fake = engine.default_engine() == "fake"
                self.note_model = tabs.ToneNotes() if fake else tabs.NoteModel(fetching)
            job.update(stage="listening", progress=0.0)
            line = self.timeline(song)
            notes = tabs.transcribe(self.note_model, sound[0].T, sound[1], line["beats"], tabs.TUNINGS[tuning],
                                    bass=stem == "bass", step=lambda f: job.update(progress=round(float(f) * 0.9, 4)))
            self._write_tab(folder, stem, tuning, notes)
            job.update(state="done", progress=1.0)
        except audio.StemError as problem:
            log.warning("Tab failed (%s): %s", problem.code, problem)
            job.update(state="failed", error=problem.code)
        except Exception:
            log.exception("Tab failed")
            job.update(state="failed", error="model" if job["stage"] == "fetching" else "internal")

    def save_tab(self, song: str, stem: str, tab: dict) -> dict:
        """A tab as corrected in the app."""
        folder = self.folder(song)
        if stem not in tabs.STEMS:
            raise ValueError("unknown stem")
        name, notes = tabs.check(tab, self._tab_strings(stem))
        return self._write_tab(folder, stem, name, notes)

    def delete_tab(self, song: str, stem: str) -> dict:
        """A stem's tab gone; the song's other tabs, as `tabs` gives them."""
        folder = self.folder(song)
        if stem not in tabs.STEMS:
            raise ValueError("unknown stem")
        with self.tab_lock:
            try:
                every = json.loads((folder / TABS).read_text())
            except (OSError, ValueError):
                every = {"tabs": {}}
            if every.get("tabs", {}).pop(stem, None) is not None:
                (folder / f"{TABS}.part").write_text(json.dumps(every))
                (folder / f"{TABS}.part").replace(folder / TABS)
        return self.tabs(song)

    def retune_tab(self, song: str, stem: str, tuning: str) -> dict:
        """The same notes in another tuning, each given a string and fret again."""
        folder = self.folder(song)
        old = self.tabs(song)["tabs"].get(stem)
        if old is None:
            raise KeyError(stem)
        if tuning not in tabs.TUNINGS or len(tabs.TUNINGS[tuning]) != self._tab_strings(stem):
            raise ValueError("unknown tuning")
        _, notes = tabs.check(old, self._tab_strings(stem))
        return self._write_tab(folder, stem, tuning, tabs.retune(notes, tabs.TUNINGS[old["tuning_name"]], tabs.TUNINGS[tuning]))

    def export_clip(self, song: str, stem: str, start: float, end: float, path: str, search: bool = False) -> str:
        """A few seconds of one stem, as it was split (normal speed and key), as a 24-bit WAV at `path`:
        a tone clip, for instance to search for the closest amp captures. For an audio search (`search`),
        mono at 48 kHz, as TONE3000's search by audio takes it."""
        folder = self.folder(song)
        if stem not in ALL_STEMS or not (folder / f"{stem}.wav").is_file():
            raise KeyError(stem)
        target = Path(path).expanduser()
        if target.suffix.lower() != ".wav" or not target.parent.is_dir():
            raise ValueError("a clip is saved as a .wav file in an existing folder")
        start, end = float(start), float(end)
        info = sf.info(str(folder / f"{stem}.wav"))
        if not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end <= info.frames / info.samplerate + 0.01
                and CLIP_SHORTEST - 0.01 <= end - start <= CLIP_LONGEST + 0.01):
            raise ValueError(f"a clip lasts {CLIP_SHORTEST:g} to {CLIP_LONGEST:g} seconds, inside the song")
        a, b = int(start * info.samplerate), min(info.frames, int(round(end * info.samplerate)))
        data = sf.read(str(folder / f"{stem}.wav"), dtype="float32", always_2d=True, start=a, stop=b)[0]
        rate = info.samplerate
        if search:
            import soxr
            data, rate = soxr.resample(data.mean(1), rate, SEARCH_RATE), SEARCH_RATE
        part = target.with_name(f".{target.stem}.part.wav")
        sf.write(str(part), np.clip(data, -1, 1), rate, subtype="PCM_24")
        part.replace(target)
        return str(target)

    def cue_voice(self, song: str, index: int, path: str) -> dict:
        """Gives cue `index` the voice recorded at `path`, or its spoken name again when `path` is empty."""
        folder = self.folder(song)
        line = self.timeline(song)
        cues = [dict(c) for c in line["cues"]]
        index = int(index)
        if not 0 <= index < len(cues):
            raise KeyError(index)  # the cue is gone
        cue = cues[index]
        cue.pop("voice", None)
        if path:
            try:
                data, rate = sf.read(path, dtype="float32", always_2d=True)
            except (OSError, sf.LibsndfileError):
                raise audio.StemError("unreadable")
            data = data.mean(1)
            if not len(data) or np.abs(data).max() < 1e-3:
                raise audio.StemError("empty")
            loud = np.flatnonzero(np.abs(data) > 0.1 * np.abs(data).max())
            # From just before the first sound to just after the last, so it lands on time.
            start, end = max(0, loud[0] - int(0.02 * rate)), min(len(data), loud[-1] + int(0.08 * rate))
            data = data[start:end][:VOICE_SECONDS * rate]
            if rate != audio.RATE:
                import soxr
                data = soxr.resample(data, rate, audio.RATE)
            fade = min(len(data), int(0.01 * audio.RATE))
            data[len(data) - fade:] *= np.linspace(1, 0, fade)
            (folder / VOICES).mkdir(exist_ok=True)
            name = uuid.uuid4().hex[:24] + ".wav"
            sf.write(str(folder / VOICES / name), 0.8 * data / np.abs(data).max(), audio.RATE, subtype="PCM_16")
            cue["voice"] = name
        cues[index] = cue
        return self.save_timeline(song, {**line, "cues": cues})

    def wave(self, song: str, rate: int = WAVE_RATE) -> dict:
        """Detailed waveform peaks, `rate` per second, for zooming in."""
        folder = self.folder(song)
        peaks = []
        for stem in ALL_STEMS:
            if not (folder / f"{stem}.wav").is_file():
                peaks.append([])  # no kick of its own yet
                continue
            info = sf.info(str(folder / f"{stem}.wav"))
            data = sf.read(str(folder / f"{stem}.wav"), dtype="float32", always_2d=True)[0].T
            peaks.append(audio.peaks(data, max(1, round(info.frames / info.samplerate * rate))))
        return {"rate": rate, "peaks": peaks}

    # ---- beats and cues -------------------------------------------------
    def timeline(self, song: str) -> dict:
        """Saved beats and cues; songs split by older versions get them now."""
        folder = self.folder(song)
        with self.timeline_lock:
            try:
                found = json.loads((folder / TIMELINE).read_text())
            except (OSError, ValueError):
                found = {**beats.detect(self._parts(folder)), "cues": []}
                self._write_timeline(folder, found)
            if "chords" not in found:
                found |= self._find_chords(self._parts(folder), found)
                self._write_timeline(folder, found)
            return found

    @staticmethod
    def _find_chords(stems, line) -> dict:
        return chords.detect(stems, line["beats"], line["downbeat"], line["per_bar"])

    def redetect_chords(self, song: str) -> dict:
        found = self.timeline(song)
        folder = self.folder(song)
        with self.timeline_lock:
            found |= self._find_chords(self._parts(folder), found)
            self._write_timeline(folder, found)
        return found

    def redetect(self, song: str, bpm) -> dict:
        """Find the beats again, optionally near a tapped tempo. Keeps cues and chords, the beats per bar if
        they were chosen by hand (found again otherwise), and the bar line where it was (set with "This is
        beat 1", perhaps): a bar starts at the new beat nearest the old bar 1."""
        before = self.timeline(song)
        kept = {k: v for k, v in before.items() if k in ("cues", "chords", "key", "meter_set")}
        per_bar = before["per_bar"] if before.get("meter_set") else None
        folder = self.folder(song)
        if bpm is not None:
            bpm = min(max(float(bpm), 30.0), 300.0)
        with self.timeline_lock:
            found = {**beats.detect(self._parts(folder), bpm, per_bar), **kept}
            old, new = before.get("beats") or [], found["beats"]
            if old and len(new) > 1 and before.get("downbeat", 0) < len(old):
                bar_one = old[before.get("downbeat", 0)]
                i = int(np.argmin(np.abs(np.array(new) - bar_one)))
                if abs(new[i] - bar_one) < 0.5 * float(np.median(np.diff(new))):
                    found["downbeat"] = i % found["per_bar"]
            self._write_timeline(folder, found)
        return found

    def set_meter(self, song: str, per_bar: int) -> dict:
        """Beats per bar chosen by hand: kept when the beats are found again, and bar 1 found again for it."""
        line = self.timeline(song)
        per_bar = min(max(int(per_bar), 2), 7)
        downbeat = line["downbeat"] % per_bar
        if len(line["beats"]) > 2 * per_bar:
            downbeat = beats.bar_line(self._parts(self.folder(song)), line["beats"], per_bar)
        return self.save_timeline(song, {**line, "per_bar": per_bar, "downbeat": downbeat, "meter_set": True})

    def save_timeline(self, song: str, data: dict) -> dict:
        folder = self.folder(song)
        meta = json.loads((folder / META).read_text())
        seconds = meta["frames"] / meta["rate"]

        def moment(value):
            value = float(value)
            if not (math.isfinite(value) and 0 <= value <= seconds):
                raise ValueError("time outside the song")
            return round(value, 4)

        # A grid moved by "This is beat 1" may reach past the end: those beats are simply dropped.
        marks = sorted({moment(b) for b in data["beats"] if float(b) <= seconds})

        def recorded(c):
            name = c.get("voice")
            return {"voice": name} if isinstance(name, str) and VOICE_NAME.match(name) \
                and (folder / VOICES / name).is_file() else {}

        cues = sorted(({"t": moment(c["t"]), "name": str(c["name"])[:60], **recorded(c)}
                       for c in data["cues"]), key=lambda c: c["t"])
        named = {}
        for c in data["chords"]:
            root = None if c["root"] is None else int(c["root"]) % 12
            if c["kind"] not in chords.QUALITIES:
                raise ValueError("unknown chord")
            named[moment(c["t"])] = {"root": root, "kind": c["kind"] if root is not None else ""}
        key = data["key"]
        if key is not None:
            key = {"root": int(key["root"]) % 12, "mode": "minor" if key["mode"] == "minor" else "major"}
        per_bar = int(data["per_bar"])
        if len(marks) > 6000 or len(cues) > 200 or len(named) > 6000 or not 2 <= per_bar <= 7:
            raise ValueError("timeline too large")
        clean = {"beats": marks, "cues": cues, "per_bar": per_bar,
                 "downbeat": int(data["downbeat"]) % per_bar, "sure": bool(data["sure"]),
                 "meter_set": bool(data.get("meter_set", False)),
                 "chords": [{"t": t, **named[t]} for t in sorted(named)], "key": key}
        with self.timeline_lock:
            self._write_timeline(folder, clean)
            # Recordings of cues that are gone.
            kept = {c["voice"] for c in cues if "voice" in c}
            for old in (folder / VOICES).glob("*.wav"):
                if old.name not in kept:
                    old.unlink(missing_ok=True)
        return clean

    @staticmethod
    def _write_timeline(folder, data):
        part = folder / (TIMELINE + ".part")
        part.write_text(json.dumps(data))
        part.replace(folder / TIMELINE)

    @staticmethod
    def _parts(folder) -> dict:
        """Mono stems from disk; guitar, piano and other together, to save memory."""
        parts = {}
        for stem in STEMS:
            data = sf.read(str(folder / f"{stem}.wav"), dtype="float32", always_2d=True)[0].mean(1)
            if stem in ("drums", "bass", "vocals"):
                parts[stem] = data
            else:
                parts["rest"] = parts["rest"] + data if "rest" in parts else data
        if (folder / "kick.wav").is_file():  # beats are found in the whole kit; the kick on its own tells double time
            parts["kick"] = sf.read(str(folder / "kick.wav"), dtype="float32", always_2d=True)[0].mean(1)
            parts["drums"] = parts["drums"] + parts["kick"]
        if (folder / "lead.wav").is_file():  # and chords in the whole guitar
            parts["rest"] = parts["rest"] + sf.read(str(folder / "lead.wav"), dtype="float32", always_2d=True)[0].mean(1)
        return parts

    def pcm(self, song: str, start: int, count: int, speed: int = 100, key: int = 0) -> bytes:
        """All six stems, one after another, as interleaved stereo int16."""
        folder = self.folder(song)
        count = max(0, min(count, audio.RATE * 10))
        files = self.practice.files(folder, speed, key)
        blocks = []
        for stem in STEMS:
            with sf.SoundFile(str(files[stem])) as f:
                f.seek(max(0, min(start, f.frames)))
                blocks.append(f.read(count, dtype="int16", always_2d=True))
        return b"".join(b.astype("<i2").tobytes() for b in blocks)

    def export_mix(self, song: str, gains: dict, click: float = 0.0, speed: int = 100, key: int = 0,
                   cue: float = 0.0, routes: dict | None = None, lang: str = "en") -> str:
        """Save what is heard now. With outputs assigned, one file channel per output."""
        folder = self.folder(song)
        files = self.practice.files(folder, speed, key)
        gains = {s: min(max(float(gains.get(s, 0)), 0.0), 1.5) for s in ALL_STEMS if s in files}
        click, cue = (min(max(float(v), 0.0), 1.5) for v in (click, cue))
        used = [s for s in gains if gains[s] > 0]
        if not used:
            raise audio.StemError("silent_mix")
        line = self.timeline(song) if click or cue else {"beats": [], "cues": []}
        click = click if line["beats"] else 0
        cue = cue if line["cues"] else 0
        routes = settings.clean_routes(routes or {})
        playing = used + ["click"] * (click > 0) + ["cue"] * (cue > 0)
        routes = {name: routes.get(name, [1, 2]) for name in playing}
        channels = max(2, *(n for outputs in routes.values() for n in outputs))
        length = min(sf.info(str(files[s])).frames for s in used)
        total = np.zeros((length, channels), np.float32)

        def add(name, sound, start=0):
            """`sound` is (samples, 2) or (samples,)."""
            place = total[start:start + len(sound)]
            sound = sound[:len(place)]
            outputs = routes[name]
            if sound.ndim == 1:
                for n in outputs:
                    place[:, n - 1] += sound
            elif len(outputs) == 2:
                for side, n in enumerate(outputs):
                    place[:, n - 1] += sound[:, side]
            else:
                place[:, outputs[0] - 1] += sound.mean(1)

        for stem in used:
            data = sf.read(str(files[stem]), dtype="float32", always_2d=True)[0]
            add(stem, data * gains[stem])
        pace = speed / 100
        marks = [b / pace for b in line["beats"]]
        if click:
            add("click", click * beats.click_track(marks, line["downbeat"], line["per_bar"], length))
        if cue:
            for mark in line["cues"]:
                own = folder / VOICES / mark["voice"] if mark.get("voice") else None
                word = cue * (sf.read(str(own), dtype="float32")[0] if own and own.is_file()
                              else voice.speak(mark["name"], lang))
                at = beats.announce_at(mark["t"] / pace, marks, line["per_bar"], len(word) / audio.RATE)
                add("cue", word, int(at * audio.RATE))
        peak = float(np.abs(total).max())
        if peak > 0.999:
            total *= 0.999 / peak
        missing = [s for s in gains if s not in used]
        if not missing:
            label = "mix"
        elif len(missing) <= 2:
            label = "mix without " + " and ".join(missing)
        else:
            label = "mix " + " ".join(used)
        if click:
            label += " + click"
        if cue:
            label += " + cues"
        if speed != 100:
            label += f" {speed}%"
        if key:
            label += f" key {key:+d}"
        if any(outputs != [1, 2] for outputs in routes.values()):
            label += f" outputs 1-{channels}"
        target, n = folder / f"{label}.wav", 2
        while target.exists():
            target, n = folder / f"{label} {n}.wav", n + 1
        audio.write(target, total.T)
        return target.name
