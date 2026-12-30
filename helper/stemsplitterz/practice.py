"""Slower or faster playback at the same pitch, and other keys.

Each stem is re-rendered with Signalsmith Stretch into a cache folder. The work
runs in separate processes: it would otherwise freeze the app.
"""
import hashlib
import multiprocessing
import os
import shutil
import sys
import threading
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import soundfile as sf

from . import STEMS

SPEEDS, KEYS = range(50, 126, 5), range(-6, 7)
PARTS = ("kick", "lead")  # split off the drums and the guitar; rendered along with the stems once they exist
UNPITCHED = ("drums", "kick")  # a new key leaves these alone
KEEP_BYTES = 3 << 30


def render(source: str, target: str, speed: int, key: int) -> None:
    """Runs in a worker process."""
    import python_stretch
    audio, rate = sf.read(source, dtype="float32", always_2d=True)
    stretch = python_stretch.Signalsmith.Stretch(1)  # fixed seed: same result every time
    stretch.preset(2, rate)
    stretch.timeFactor = speed / 100
    if key:
        stretch.setTransposeSemitones(key, 8000 / rate)  # keep "air" above 8 kHz natural
    out = stretch.process(audio.T.copy())
    sf.write(target + ".part", out.T, rate, subtype="PCM_16", format="WAV")
    os.replace(target + ".part", target)



def _spawning():
    """Worker processes started afresh. On Windows with pythonw.exe beside python.exe: it opens no console window."""
    context = multiprocessing.get_context("spawn")
    if sys.platform == "win32":
        quiet = Path(sys.executable).with_name("pythonw.exe")
        if quiet.is_file():
            context.set_executable(str(quiet))
    return context

class Practice:
    def __init__(self, cache: Path):
        self.cache = cache
        self.lock = threading.Lock()
        self.pool = None
        self.jobs = {}
        shutil.rmtree(cache, ignore_errors=True)

    def _workers(self, frames, speed):
        """As many as the processor and memory allow, at most one per stem."""
        need = frames * 8 * (1 + 100 / speed) * 1.4
        from .engine import physical_memory
        return max(1, min(len(STEMS), (os.cpu_count() or 2) - 1, int(physical_memory() * 0.35 / need)))

    def _where(self, folder: Path, speed: int, key: int) -> Path:
        # Splitting off the kick or the lead rewrites the drums or the guitar: renders of before must not be reused.
        times = [(folder / f"{s}.wav").stat().st_mtime_ns if (folder / f"{s}.wav").is_file() else 0
                 for s in ("drums", "guitar", *PARTS)]
        stamp = f"{folder}|{times}|{speed}|{key}"
        return self.cache / hashlib.sha256(stamp.encode()).hexdigest()[:24]

    @staticmethod
    def check(speed, key):
        speed, key = int(speed), int(key)
        if speed not in SPEEDS or key not in KEYS:
            raise ValueError("speed or key out of range")
        return speed, key

    def files(self, folder: Path, speed: int, key: int) -> dict:
        """Stem files for this speed and key. KeyError until they are ready."""
        original = {s: folder / f"{s}.wav" for s in (*STEMS, *PARTS) if (folder / f"{s}.wav").is_file()}
        if speed == 100 and key == 0:
            return original
        place = self._where(folder, speed, key)
        files = {s: place / f"{s}.wav" for s in original}
        if speed == 100:
            for s in UNPITCHED:
                if s in original:
                    files[s] = original[s]  # drums have no key
        if not all(f.is_file() for f in files.values()):
            raise KeyError("not rendered")
        return files

    def status(self, folder: Path, speed: int, key: int) -> dict:
        """Start rendering if needed, and say how far it is."""
        frames = sf.info(str(folder / "drums.wav")).frames
        try:
            files = self.files(folder, speed, key)
            if speed != 100 or key:
                os.utime(files["bass"].parent)
            return {"state": "ready", "progress": 1,
                    "frames": min(sf.info(str(f)).frames for f in files.values())}
        except KeyError:
            pass
        place = self._where(folder, speed, key)
        with self.lock:
            job = self.jobs.get(place)
            if job and any(f.done() and not f.cancelled() and f.exception() for f in job):
                del self.jobs[place]
                self._stop()
                return {"state": "failed", "progress": 0, "frames": 0}
            # Finished, yet files are missing: the guitar was split after this render. Render what is missing.
            if job is None or any(f.cancelled() for f in job) or all(f.done() for f in job):
                self._stop()  # only the newest choice matters
                self._tidy()
                place.mkdir(parents=True, exist_ok=True)
                self.pool = ProcessPoolExecutor(self._workers(frames, speed), _spawning())
                parts = [s for s in (*STEMS, *PARTS) if (folder / f"{s}.wav").is_file()]
                job = [self.pool.submit(render, str(folder / f"{s}.wav"),
                                        str(place / f"{s}.wav"), speed, 0 if s in UNPITCHED else key)
                       for s in parts if not (s in UNPITCHED and speed == 100)
                       if not (place / f"{s}.wav").is_file()]
                self.jobs = {place: job}
            done = sum(f.done() for f in job)
            return {"state": "working", "progress": done / max(1, len(job)), "frames": 0}

    def _tidy(self):
        if not self.cache.is_dir():
            return
        size = 0
        for place in sorted(self.cache.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            size += sum(f.stat().st_size for f in place.iterdir())
            if size > KEEP_BYTES:
                shutil.rmtree(place, ignore_errors=True)

    def _stop(self):
        if self.pool:
            workers = list((getattr(self.pool, "_processes", None) or {}).values())
            self.pool.shutdown(wait=False, cancel_futures=True)
            for worker in workers:
                worker.terminate()
        self.pool, self.jobs = None, {}

    def close(self):
        with self.lock:
            self._stop()
        time.sleep(0.05)
        shutil.rmtree(self.cache, ignore_errors=True)
