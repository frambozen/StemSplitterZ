"""The app's hidden helper: one JSON request per line in, one reply per line out.

There is no network server. The app starts this process and owns both pipes;
when the app goes away its pipe closes, and the helper stops too.
"""
import json
import logging
import os
import threading
from pathlib import Path

from . import __version__, ALL_STEMS, STEMS, audio, cuda, engine, paths, settings, timeline, voice
from .jobs import Studio
from .practice import Practice

log = logging.getLogger("stemsplitterz")


BEAT_EDITS = ("set_tempo", "half_here", "double_here", "half", "double", "beat_one", "meter", "detect_beats")
UNDOS = 20  # changes to a song's beats that can be undone, while the helper runs


class Helper:
    def __init__(self):
        self.studio = Studio()
        self.editing = threading.Lock()
        self.earlier = {}  # song: the beats before each of the last few changes to them, for undo_beats
        self.cuda_download = cuda.Download()

    def hello(self):
        return {"version": __version__, "output": str(paths.OUTPUT), "max_minutes": audio.MAX_SECONDS // 60,
                "max_megabytes": audio.MAX_BYTES >> 20, "extensions": sorted(e[1:] for e in audio.EXTENSIONS),
                "settings": settings.load(), "models": engine.models()}

    def songs(self):
        return self.studio.songs()

    def save_settings(self, change):
        return settings.save(change)

    # ---- splitting
    def split(self, path):
        source = Path(path)
        if source.suffix.lower() not in audio.EXTENSIONS:
            raise audio.StemError("format")
        if not source.is_file():
            raise audio.StemError("unreadable")
        if source.stat().st_size > audio.MAX_BYTES:
            raise audio.StemError("too_big")
        return self.studio.submit(source, source.name, keep=True)

    # ---- GPU support on Windows: CUDA for an NVIDIA card, DirectML for an AMD or Intel one (cuda.py)
    def cuda(self):
        which = cuda.kind()
        return {"wanted": cuda.wanted(), "installed": cuda.installed(), "kind": which,
                "card": engine.directx_card() if which == "directml" else None,
                "megabytes": cuda.MEGABYTES[which or "cuda"], **self.cuda_download.status()}

    def fetch_cuda(self):
        return self.cuda_download.start()

    def split_url(self, url):
        return self.studio.submit_url(url)

    def job(self, id):
        job = self.studio.get(id)
        if job is None:
            raise KeyError(id)
        return job

    def focus(self, id, seconds):
        return self.studio.focus(id, seconds)

    def cancel(self, id):
        return self.studio.cancel(id)

    # ---- one song
    def song(self, song):
        data = self.studio.song(song)
        return {"song": song, "folder": data["folder"], "seconds": data["frames"] / data["rate"],
                "peaks": [data["peaks"].get(s, []) for s in ALL_STEMS], "kick": "kick" in data["peaks"],
                "lead": "lead" in data["peaks"], "url": data.get("url"), "planned": data.get("planned", []),
                "guitar_split": self.studio.guitar_split(song)}

    def split_guitar(self, song, by="stereo"):
        return self.studio.split_guitar(song, by)

    def merge_guitar(self, song):
        return self.studio.merge_guitar(song)

    def guitar_status(self, song):
        return self.studio.guitar_status(song)

    def export_clip(self, song, stem, start, end, path, search=False):
        return self.studio.export_clip(song, stem, start, end, path, search)

    def split_kick(self, song):
        return self.studio.split_kick(song)

    def kick_status(self, song):
        return self.studio.kick_status(song)

    def tabs(self, song):
        return self.studio.tabs(song)

    def transcribe(self, song, stem, tuning):
        return self.studio.transcribe(song, stem, tuning)

    def tab_status(self, song):
        return self.studio.tab_status(song)

    def save_tab(self, song, stem, tab):
        return self.studio.save_tab(song, stem, tab)

    def delete_tab(self, song, stem):
        return self.studio.delete_tab(song, stem)

    def retune_tab(self, song, stem, tuning):
        return self.studio.retune_tab(song, stem, tuning)

    def cue_voice(self, song, index, path, key=0):
        with self.editing:
            return self._view(song, self.studio.cue_voice(song, index, path), key)

    def wave(self, song):
        return self.studio.wave(song)

    def _view(self, song, line, key):
        """What the window draws, and how many changes to the beats can be undone."""
        return {**timeline.view(line, key), "undo": len(self.earlier.get(song, []))}

    def view(self, song, key=0):
        return self._view(song, self.studio.timeline(song), key)

    def edit(self, song, action, key=0, at=0.0, **given):
        with self.editing:  # quick clicks arrive on separate threads
            if action in BEAT_EDITS:
                before = self.studio.timeline(song)
                stack = self.earlier.setdefault(song, [])
                stack.append({k: before.get(k, False) for k in ("beats", "downbeat", "per_bar", "sure", "meter_set")})
                del stack[:-UNDOS]
            if action == "undo_beats":
                line = self.studio.timeline(song)
                if self.earlier.get(song):
                    line = self.studio.save_timeline(song, {**line, **self.earlier[song].pop()})
            elif action == "detect_beats":
                line = self.studio.redetect(song, given.get("bpm"))
            elif action == "meter":
                line = self.studio.set_meter(song, given["per_bar"])
            elif action == "detect_chords":
                line = self.studio.redetect_chords(song)
            else:
                given = {**given, "key": key} if action in ("set_chord", "set_key") else given
                try:
                    line = self.studio.save_timeline(song, timeline.edit(self.studio.timeline(song), action, at, **given))
                except Exception:
                    if action in BEAT_EDITS:
                        self.earlier[song].pop()  # nothing changed
                    raise
            return self._view(song, line, key)

    def practice(self, song, speed, key):
        """Files for this speed and key, rendering them first if needed."""
        speed, key = Practice.check(speed, key)
        folder = self.studio.folder(song)
        state = self.studio.practice.status(folder, speed, key)
        files = self.studio.practice.files(folder, speed, key) if state["state"] == "ready" else {}
        # Eight files in the engine's order; "" for a kick or lead a song has not got yet.
        return {"state": state["state"], "progress": state["progress"],
                "files": [str(files[s]) if s in files else "" for s in ALL_STEMS] if files else []}

    def voice(self, text, lang):
        return str(voice.file(text, lang))

    def save_mix(self, song, gains, click, cue, speed, key, routes, lang):
        speed, key = Practice.check(speed, key)
        return self.studio.export_mix(song, dict(zip(ALL_STEMS, gains)), click, speed, key, cue, routes, lang)


METHODS = {m for m in vars(Helper) if not m.startswith("_")}


def answer(helper, request):
    try:
        if request["method"] not in METHODS:
            raise ValueError("unknown method")
        return {"id": request["id"], "result": getattr(helper, request["method"])(**request.get("params", {}))}
    except audio.StemError as exc:
        log.warning("%s failed (%s): %s", request.get("method"), exc.code, exc)
        code = exc.code
    except KeyError:
        code = "not_found"
    except (ValueError, TypeError) as exc:
        log.warning("Bad request %s: %s", request.get("method"), exc)
        code = "bad_request"
    except Exception:
        log.exception("Request failed: %s", request.get("method"))
        code = "internal"
    return {"id": request["id"], "error": code}


def run():
    # Replies own the real output; anything a library prints goes to the log.
    replies = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)
    lock, helper = threading.Lock(), Helper()

    def serve(request):
        reply = json.dumps(answer(helper, request), ensure_ascii=False)
        try:
            with lock:
                replies.write(reply + "\n")
                replies.flush()
        except (BrokenPipeError, ValueError):
            pass

    try:
        for text in open(0, encoding="utf-8", closefd=False):
            try:
                request = json.loads(text)
                request["id"]
            except (ValueError, KeyError, TypeError):
                continue
            threading.Thread(target=serve, args=(request,), daemon=True).start()
    finally:
        helper.studio.practice.close()
        os._exit(0)  # do not wait for a split nobody will see
