"""PyTorch's CUDA build, for an NVIDIA card on Windows: downloaded once (about 2.5 GB) from PyTorch's own site, each
file checked against its published hash by pip, into the app's own folder (paths.CUDA), where it is found before
the processor-only build the installer brings. The installed app is left as it is. High quality, the kick and the
lead then run on the card, once the helper has started again."""
import os
import re
import shutil
import subprocess
import sys
import threading
import uuid

from . import engine, paths

VERSION, BUILD = "2.8.0", "cu126"  # the same version as requirements.txt's, built for CUDA 12.6
INDEX = f"https://download.pytorch.org/whl/{BUILD}"
MEGABYTES = 2600


def installed() -> bool:
    return (paths.CUDA / "torch").is_dir()


def wanted() -> bool:
    """Worth offering: Windows, an NVIDIA card with enough memory, and no CUDA build here yet."""
    forced = os.environ.get("SSZ_CUDA_OFFER")  # for tests: 1 offers it anywhere
    if forced:
        return forced == "1" and not installed()
    return sys.platform == "win32" and not installed() and engine.nvidia()


def progress_of(line: str):
    """pip's raw progress ("Progress 1048576 of 2516582400"), as a fraction; None for any other line."""
    found = re.match(r"Progress (\d+) of (\d+)", line.strip())
    return int(found.group(1)) / max(1, int(found.group(2))) if found else None


def command(target) -> list:
    return [sys.executable, "-m", "pip", "install", "--no-deps", "--no-cache-dir", "--disable-pip-version-check",
            "--progress-bar", "raw", "--target", str(target), "--index-url", INDEX,
            f"torch=={VERSION}+{BUILD}", f"torchaudio=={VERSION}+{BUILD}"]


class Download:
    """One download at a time: its state ("none", "working", "done", "failed"), progress and error."""

    def __init__(self):
        self.lock = threading.Lock()
        self.job = {"state": "done" if installed() else "none", "progress": 1.0 if installed() else 0.0, "error": None}

    def status(self) -> dict:
        with self.lock:
            return dict(self.job)

    def start(self) -> dict:
        with self.lock:
            if self.job["state"] == "working" or installed():
                return dict(self.job)
            self.job = {"state": "working", "progress": 0.0, "error": None}
        threading.Thread(target=self._run, daemon=True).start()
        return self.status()

    def _run(self):
        # Into a folder of its own first: a download cut short leaves nothing half there.
        part = paths.SUPPORT / f"cuda-{uuid.uuid4().hex}.part"
        try:
            process = subprocess.Popen(command(part), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                       bufsize=1, **paths.QUIET)
            said = []
            for line in process.stdout:
                fraction = progress_of(line)
                if fraction is not None:
                    with self.lock:
                        self.job["progress"] = round(min(fraction, 0.99), 4)
                elif line.strip():
                    said = (said + [line.strip()])[-3:]
            if process.wait() != 0 or not (part / "torch").is_dir():
                raise OSError(" ".join(said) or "pip failed")
            shutil.rmtree(paths.CUDA, ignore_errors=True)
            part.replace(paths.CUDA)
            with self.lock:
                self.job = {"state": "done", "progress": 1.0, "error": None}
        except Exception as problem:  # no network, no room: said, and nothing left behind
            shutil.rmtree(part, ignore_errors=True)
            with self.lock:
                self.job = {"state": "failed", "progress": 0.0, "error": "download", "detail": str(problem)[:300]}
