"""Download audio from a URL using yt-dlp.

yt-dlp runs as a subprocess: the helper never imports it, so the app does not
load yt-dlp's 20 MB of Python at startup, and version changes in yt-dlp cannot
break the helper itself.
"""
import importlib.util
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from . import audio, paths

log = logging.getLogger("stemsplitterz")

# Domains that are most likely to work.  yt-dlp supports many more, so the
# allow-list is intentionally generous: any URL that yt-dlp can handle is fine.
_URL_PATTERN = re.compile(r"^https?://", re.IGNORECASE)

# Maximum download duration in seconds (10 minutes, same as audio.MAX_SECONDS).
_MAX_DURATION = audio.MAX_SECONDS


class DownloadError(audio.StemError):
    """yt-dlp failed or the URL is not supported."""

    def __init__(self, detail: str = ""):
        super().__init__("download", detail)


def _ytdlp_command() -> list:
    """How to run yt-dlp: with the helper's own Python first (the one inside the app from the DMG, or
    install.sh's), which has the yt-dlp requirements.txt installed and keeps it up to date with the app;
    then install.sh's, then one installed on its own (an old one there must not win over the app's)."""
    if importlib.util.find_spec("yt_dlp") is not None:  # found, not imported
        return [sys.executable, "-m", "yt_dlp"]
    venv_bin = paths.SUPPORT / "venv" / "bin" / "yt-dlp"
    if venv_bin.is_file() and os.access(venv_bin, os.X_OK):
        return [str(venv_bin)]
    path = shutil.which("yt-dlp")
    if path:
        return [path]
    raise DownloadError("yt-dlp is not installed")


def validate_url(url: str) -> str:
    """Minimal validation: must look like an HTTP(S) URL."""
    url = url.strip()
    if not _URL_PATTERN.match(url):
        raise DownloadError("not a valid URL")
    return url


def probe(url: str) -> dict:
    """Fetch metadata (title, duration) without downloading.

    Returns {"title": str, "duration": float | None}.
    """
    cmd = [*_ytdlp_command(), "--no-download", "--print", '{"title":%(title)j,"duration":%(duration)j}',
           "--no-playlist", "--no-warnings", "--", url]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30, **paths.QUIET)
    except subprocess.TimeoutExpired:
        raise DownloadError("timed out fetching metadata")
    if result.returncode != 0:
        stderr = result.stderr.strip().split("\n")[-1] if result.stderr else "unknown error"
        raise DownloadError(stderr)
    try:
        info = json.loads(result.stdout.strip().split("\n")[0])
    except (json.JSONDecodeError, IndexError):
        raise DownloadError("could not read metadata")
    duration = info.get("duration")
    if duration is not None:
        duration = float(duration)
        if duration > _MAX_DURATION:
            raise audio.StemError("too_long")
    return {"title": info.get("title") or "download", "duration": duration}


def _run(cmd, on_progress, cancel):
    """One run of yt-dlp: (exit code, the last lines it printed, to explain a failure)."""
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, bufsize=1, **paths.QUIET)

    def _watch_cancel():
        """Kill the subprocess if the job is cancelled."""
        if cancel is not None:
            cancel.wait()
            try:
                proc.terminate()
            except OSError:
                pass

    if cancel is not None:
        threading.Thread(target=_watch_cancel, daemon=True).start()

    tail = []  # last lines of output, to explain a failure
    try:
        for line in proc.stdout:
            line = line.strip()
            if line and not re.match(r"\[download\]\s+[\d.]+%", line):
                tail = (tail + [line])[-5:]
            if on_progress and "[download]" in line:
                # Lines look like: [download]  42.3% of  3.21MiB at  1.23MiB/s ETA 00:02
                match = re.search(r"(\d+(?:\.\d+)?)%", line)
                if match:
                    pct = float(match.group(1)) / 100.0
                    on_progress(min(pct, 0.99))
        proc.wait(timeout=10)
    except Exception:
        proc.kill()
        proc.wait()
        raise

    return proc.returncode, tail


def _tries(cmd, target_dir, on_progress, cancel):
    """Run yt-dlp, again after RETRIES seconds when YouTube refuses (HTTP 403); a DownloadError if it fails."""
    for wait in (*RETRIES, None):
        code, tail = _run(cmd, on_progress, cancel)
        if cancel is not None and cancel.is_set():
            from .engine import Cancelled
            raise Cancelled
        if code == 0:
            return
        refused = any(re.search(r"HTTP Error 403|403 Forbidden", line) for line in tail)
        if not refused or wait is None:
            raise DownloadError(" | ".join(tail) or "yt-dlp exited with an error")
        log.info("Download refused (HTTP 403); trying again in %d s", wait)
        for left in Path(target_dir).glob("audio.*"):  # a part from the try that failed
            left.unlink(missing_ok=True)
        if (cancel or threading.Event()).wait(wait):  # cancelled while waiting
            from .engine import Cancelled
            raise Cancelled


RETRIES = (3, 8)  # seconds to wait before each new try when YouTube refuses a download (HTTP 403)
# Audio as a site offers it that the app reads on its own (M4A through macOS's afconvert): no ffmpeg needed.
READABLE = "bestaudio[ext=m4a]/bestaudio[ext=mp3]/bestaudio[ext=flac]/bestaudio[ext=wav]"


def download(url: str, target_dir: str, on_progress=None, cancel=None, on_fetch=None) -> Path:
    """Download audio from *url* into *target_dir*, as a file audio.load reads.

    *on_progress(fraction)* is called with values between 0 and 1.
    *cancel* is a ``threading.Event``; when set the download is aborted.
    *on_fetch(fraction)* hears about downloading ffmpeg, the first time a song comes from a URL.

    Always with ffmpeg: the best audio a site has (on YouTube, Opus rather than its M4A), as WAV. The Mac's own
    ffmpeg, or one the app downloaded once, as a model is. If that download fails (no way to GitHub, say), the
    audio as the site offers it, if the app reads that on its own (YouTube always offers M4A), so YouTube still
    works; other sites then need ffmpeg.

    YouTube sometimes refuses a download for a few moments (HTTP 403); it is tried again then, after
    RETRIES seconds, before giving up.

    Returns the path to the downloaded file.
    """
    from . import tools

    target = Path(target_dir) / "audio.%(ext)s"
    base = [
        *_ytdlp_command(),
        "--no-playlist",
        "--no-warnings",
        "--newline",              # one progress line per update
        "-o", str(target),
    ]

    def converted():
        where = tools.location()
        return [*base, *(["--ffmpeg-location", where] if where else []),
                "-x",                     # extract audio only
                "--audio-format", "wav",  # convert to WAV (readable by soundfile)
                "--audio-quality", "0",   # best quality
                "--", url]

    if not tools.available():
        try:
            tools.fetch(on_fetch)
        except audio.StemError as problem:  # a song should not wait on GitHub
            log.warning("%s; the audio as the site offers it instead", problem)
    if tools.available():
        _tries(converted(), target_dir, on_progress, cancel)
    else:
        try:
            _tries([*base, "-f", READABLE, "--", url], target_dir, on_progress, cancel)
        except DownloadError as problem:
            if "Requested format is not available" in str(problem):
                raise DownloadError("this site's audio needs ffmpeg, which could not be downloaded") from problem
            raise

    # Find the output file (yt-dlp may have changed the extension).
    wavs = list(Path(target_dir).glob("audio.*"))
    if not wavs:
        raise DownloadError("no audio file was produced")

    result = wavs[0]
    if result.stat().st_size > audio.MAX_BYTES:
        result.unlink(missing_ok=True)
        raise audio.StemError("too_big")

    return result
