"""GPU support on Windows, downloaded once into the app's own folder, where it is found before the processor-only
PyTorch the installer brings (the installed app is left as it is). High quality, the kick and the lead then run on
the card, once the helper has started again.

- An NVIDIA card: PyTorch's CUDA build (about 2.5 GB) from PyTorch's own site, each file checked by pip against
  the hash the site publishes, into paths.CUDA.
- An AMD Radeon or Intel Arc card: PyTorch 2.4.1 with Microsoft's DirectML (about 210 MB) from PyPI, each file
  checked against the hash written here, into paths.DIRECTML. DirectML's last release needs exactly PyTorch 2.4.1.
"""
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
MEGABYTES = {"cuda": 2600, "directml": 210}
# The DirectML set, for the app's Python (3.12, 64-bit Windows): the files and their sha256 on PyPI.
DIRECTML = {
    "torch==2.4.1": "ebea70ff30544fc021d441ce6b219a88b67524f01170b1c538d7d3ebb5e7f56c",
    "torchaudio==2.4.1": "d721b186aae7bd8752c9ad95213f5d650926597bb9060728dfe476986a1ff570",
    "torch-directml==0.2.5.dev240914": "ea19d11e33e9450b290311c06f7eb10924dd25c555e504d367b7b437d3eb24d0",
}
SIGN = {"cuda": "torch", "directml": "torch_directml"}  # in the folder once it is all there


def folder(which):
    return {"cuda": paths.CUDA, "directml": paths.DIRECTML}[which]


def kind():
    """Which GPU support this PC's card takes: "cuda" (NVIDIA), "directml" (AMD Radeon, Intel Arc) or None.
    SSZ_GPU_SUPPORT says so instead, for tests."""
    forced = os.environ.get("SSZ_GPU_SUPPORT")
    if forced is not None:
        return forced or None
    if sys.platform != "win32":
        return None
    if engine.nvidia():
        return "cuda"
    return "directml" if engine.directx_card() else None


def installed() -> bool:
    return any((folder(k) / SIGN[k]).is_dir() for k in SIGN)


def wanted() -> bool:
    """Worth offering: Windows, a card one of them is for, and none downloaded yet."""
    forced = os.environ.get("SSZ_CUDA_OFFER")  # for tests: 1 offers it anywhere
    if forced:
        return forced == "1" and not installed()
    return kind() is not None and not installed()


def progress_of(line: str):
    """pip's raw progress ("Progress 1048576 of 2516582400"), as a fraction; None for any other line."""
    found = re.match(r"Progress (\d+) of (\d+)", line.strip())
    return int(found.group(1)) / max(1, int(found.group(2))) if found else None


def command(target, which="cuda") -> list:
    pip = [sys.executable, "-m", "pip", "install", "--no-deps", "--no-cache-dir", "--disable-pip-version-check",
           "--progress-bar", "raw", "--target", str(target)]
    if which == "directml":
        # Only these files, each with its hash: anything else, or a file changed on PyPI, and pip refuses.
        wanted = target.parent / f"{target.name}.txt"
        wanted.write_text("".join(f"{spec} --hash=sha256:{digest}\n" for spec, digest in DIRECTML.items()))
        return pip + ["--only-binary", ":all:", "--require-hashes", "-r", str(wanted)]
    return pip + ["--index-url", INDEX, f"torch=={VERSION}+{BUILD}", f"torchaudio=={VERSION}+{BUILD}"]


class Download:
    """One download at a time: its state ("none", "working", "done", "failed"), progress and error."""

    def __init__(self):
        self.lock = threading.Lock()
        self.job = {"state": "done" if installed() else "none", "progress": 1.0 if installed() else 0.0, "error": None}

    def status(self) -> dict:
        with self.lock:
            return dict(self.job)

    def start(self) -> dict:
        which = kind() or ("cuda" if os.environ.get("SSZ_CUDA_OFFER") == "1" else None)
        with self.lock:
            if self.job["state"] == "working" or installed() or which is None:
                return dict(self.job)
            self.job = {"state": "working", "progress": 0.0, "error": None}
        threading.Thread(target=self._run, args=(which,), daemon=True).start()
        return self.status()

    def _run(self, which):
        # Into a folder of its own first: a download cut short leaves nothing half there.
        part = paths.SUPPORT / f"{which}-{uuid.uuid4().hex}.part"
        try:
            paths.SUPPORT.mkdir(parents=True, exist_ok=True)
            process = subprocess.Popen(command(part, which), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                       text=True, bufsize=1, **paths.QUIET)
            said = []
            for line in process.stdout:
                fraction = progress_of(line)
                if fraction is not None:
                    with self.lock:
                        self.job["progress"] = round(min(fraction, 0.99), 4)
                elif line.strip():
                    said = (said + [line.strip()])[-3:]
            if process.wait() != 0 or not (part / SIGN[which]).is_dir():
                raise OSError(" ".join(said) or "pip failed")
            shutil.rmtree(folder(which), ignore_errors=True)
            part.replace(folder(which))
            with self.lock:
                self.job = {"state": "done", "progress": 1.0, "error": None}
        except Exception as problem:  # no network, no room: said, and nothing left behind
            shutil.rmtree(part, ignore_errors=True)
            with self.lock:
                self.job = {"state": "failed", "progress": 0.0, "error": "download", "detail": str(problem)[:300]}
        finally:
            (paths.SUPPORT / f"{part.name}.txt").unlink(missing_ok=True)
