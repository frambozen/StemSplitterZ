"""ffmpeg, which turns a site's best audio into WAV for songs from a URL. The one on the Mac if there is one;
otherwise downloaded once, the first time a song comes from a URL, as the models are: a pinned build, checked by
hash, kept with the models. Not inside the app, so the DMG does not carry it.
"""
import gzip
import os
import platform
import shutil
import sys

from . import engine, paths
from .audio import StemError

FFMPEG_DIR = paths.SUPPORT / "ffmpeg"
# ffmpeg-static b6.1.1 (ffmpeg 6.0, LGPL/GPL), one revision, checked by hash.
FFMPEG_URL = "https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1/"
FFMPEG_FILES = {  # chip: {name: (bytes, sha256)}
    "arm64": {
        "ffmpeg-darwin-arm64.gz": (19246198, "8923876afa8db5585022d7860ec7e589af192f441c56793971276d450ed3bbfa"),
        "ffprobe-darwin-arm64.gz": (19207077, "d986a8ec7b030899fe66a8a288ed809a3543338705a3ce178cfb85869c5d80be"),
    },
    "x86_64": {
        "ffmpeg-darwin-x64.gz": (25296431, "929b375c1182d956c51f7ac25e0b2b0411fb01f6f407aa15c9758efeb4242106"),
        "ffprobe-darwin-x64.gz": (25239438, "d4da574d6e2e197bd259b47d69cf262df9e312af24ad960444f6d806d3d4c186"),
    },
    "windows": {
        "ffmpeg-win32-x64.gz": (29581307, "8883a3dffbd0a16cf4ef95206ea05283f78908dbfb118f73c83f4951dcc06d77"),
        "ffprobe-win32-x64.gz": (29521644, "f309e6223ad89d2fe54bccd420a7709b66fd27540674e92309578ed491a43c8d"),
    },
}
EXE = ".exe" if sys.platform == "win32" else ""
PROGRAMS = ("ffmpeg" + EXE, "ffprobe" + EXE)  # yt-dlp uses both


def _build():
    """Which of FFMPEG_FILES this computer runs."""
    if sys.platform == "win32":
        return "windows"
    return "arm64" if platform.machine() == "arm64" else "x86_64"


def own_ready() -> bool:
    """The downloaded ffmpeg is there."""
    return all(os.access(FFMPEG_DIR / name, os.X_OK) for name in PROGRAMS)


def available() -> bool:
    """ffmpeg can be used: the Mac's own, or the one downloaded before."""
    return shutil.which("ffmpeg") is not None or own_ready()


def location():
    """The folder to hand yt-dlp (--ffmpeg-location): the downloaded one, or None for the Mac's own on PATH."""
    return None if shutil.which("ffmpeg") else (str(FFMPEG_DIR) if own_ready() else None)


def fetch(progress=None):
    """Download ffmpeg and ffprobe once. `progress(fraction)` may raise to stop it."""
    if own_ready():
        return
    files = FFMPEG_FILES[_build()]
    checked = FFMPEG_DIR / ".checked"
    try:
        engine.fetch(FFMPEG_DIR, FFMPEG_URL, files, checked, progress, "ffmpeg")
    except StemError as problem:
        raise StemError("download", f"ffmpeg could not be downloaded: {problem}") from problem
    for name in files:
        program = FFMPEG_DIR / (name.split("-")[0] + EXE)  # ffmpeg-darwin-arm64.gz -> ffmpeg
        part = program.with_suffix(".part")
        with gzip.open(FFMPEG_DIR / name) as packed, open(part, "wb") as out:
            shutil.copyfileobj(packed, out)
        part.chmod(0o755)
        part.replace(program)
        (FFMPEG_DIR / name).unlink()  # the packed copy is not needed again
    checked.unlink(missing_ok=True)
