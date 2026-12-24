"""Download audio from a URL using yt-dlp.

yt-dlp runs as a subprocess: the helper never imports it, so the app does not
load yt-dlp's 20 MB of Python at startup, and version changes in yt-dlp cannot
break the helper itself.
"""
import json
import logging
import os
import re
import shutil
import subprocess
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


def _ytdlp_path() -> str:
    """Return the path to the yt-dlp binary, or raise if it is missing."""
    path = shutil.which("yt-dlp")
    if path:
        return path
    # Also check the app's own venv, where requirements.txt is installed.
    venv_bin = paths.SUPPORT / "venv" / "bin" / "yt-dlp"
    if venv_bin.is_file() and os.access(venv_bin, os.X_OK):
        return str(venv_bin)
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
    ytdlp = _ytdlp_path()
    cmd = [ytdlp, "--no-download", "--print", '{"title":%(title)j,"duration":%(duration)j}',
           "--no-playlist", "--no-warnings", "--", url]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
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


def download(url: str, target_dir: str, on_progress=None, cancel=None) -> Path:
    """Download audio from *url* as a WAV file inside *target_dir*.

    *on_progress(fraction)* is called with values between 0 and 1.
    *cancel* is a ``threading.Event``; when set the download is aborted.

    Returns the path to the downloaded WAV file.
    """
    ytdlp = _ytdlp_path()
    target = Path(target_dir) / "audio.%(ext)s"

    cmd = [
        ytdlp,
        "--no-playlist",
        "--no-warnings",
        "--newline",              # one progress line per update
        "-x",                     # extract audio only
        "--audio-format", "wav",  # convert to WAV (readable by soundfile)
        "--audio-quality", "0",   # best quality
        "-o", str(target),
        "--", url,
    ]

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, bufsize=1)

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

    if cancel is not None and cancel.is_set():
        from .engine import Cancelled
        raise Cancelled

    if proc.returncode != 0:
        raise DownloadError(" | ".join(tail) or "yt-dlp exited with an error")

    # Find the output file (yt-dlp may have changed the extension).
    wavs = list(Path(target_dir).glob("audio.*"))
    if not wavs:
        raise DownloadError("no audio file was produced")

    result = wavs[0]
    if result.stat().st_size > audio.MAX_BYTES:
        result.unlink(missing_ok=True)
        raise audio.StemError("too_big")

    return result
