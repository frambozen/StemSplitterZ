"""Runs the splitting model.

htdemucs_6s: MLX on Apple silicon, PyTorch elsewhere (on a GPU where there is one good enough). The default.
bs-roformer-sw: BS-RoFormer SW on MLX on Apple silicon, or in PyTorch on a good enough GPU: an Intel Mac's AMD
Radeon (Metal) or an NVIDIA card with 4 GB or more (CUDA, on Windows). Clearer stems,
slower, and 699 MB fetched the first time it is chosen. Its weights' licence is unknown.
"""
import contextlib
import hashlib
import importlib.metadata
import importlib.util
import json
import logging
import math
import os
import platform
import re
import subprocess
import sys
from functools import lru_cache
import urllib.request

import numpy as np

from . import STEMS, paths

log = logging.getLogger("stemsplitterz")
MODEL = "htdemucs_6s"
OVERLAP = 0.25
MODELS = ("htdemucs_6s", "bs-roformer-sw")

# BS-RoFormer SW, already converted for MLX. One revision, checked by hash, so the
# files cannot change underneath the app.
SW_DIR = paths.MODELS / "bs-roformer-sw"
SW_URL = ("https://huggingface.co/ssmall256/mlx-audio-separator/resolve/"
          "679ec88c16a262170d617b02ee7f25da6dd137eb/models/bs-roformer-sw/")
SW_FILES = {  # name: (bytes, sha256)
    "config.json": (4282, "386a86c2061536d2dca349943f1027f3ac5472ccb22b0e18bd528519b90f8931"),
    "model.safetensors": (698841589, "f95907cd5bfdbc783c1cb32f6aafc49b8b6a598477a9d4a48b4f9191c5167707"),
}
SW_CHECKED = SW_DIR / ".checked"  # hashes matched once; not worth 700 MB of reading each time


class Cancelled(Exception):
    pass


def default_engine() -> str:
    forced = os.environ.get("SSZ_ENGINE")
    if forced:
        return forced
    return "mlx" if sys.platform == "darwin" and platform.machine() == "arm64" else "torch"


# What each model did on this computer's GPU: NAME.works after a whole run there; NAME.trying during its first
# runs, left behind if the helper stopped in one; NAME.unusable after a failure there, or after it stopped in its
# first runs twice (once may be the app quitting), and then the model is not offered on this computer again.
GPU_DIR = paths.MODELS / "gpu"
_trying = set()  # first runs going on in this helper


CUDA_MEMORY = 4000  # MB an NVIDIA card needs: High quality takes about 2.8 GB at its peak
DIRECTX_MEMORY = 4000  # and an AMD or Intel card, through DirectML: the same models
GPU_NAMES = {"mps": "AMD GPU", "cuda": "NVIDIA GPU"}
# Windows' display adapters (a Radeon's or an Arc's driver), with their own memory: what DirectML could use.
ADAPTERS = ("Get-ItemProperty 'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\Class\\"
            "{4d36e968-e325-11ce-bfc1-08002be10318}\\0*' -ErrorAction SilentlyContinue | "
            "ForEach-Object { \"$($_.DriverDesc)|$($_.'HardwareInformation.qwMemorySize')\" }")


@lru_cache(maxsize=None)
def gpu_kind():
    """The GPU PyTorch could use here, found without loading PyTorch: "mps" for an Intel Mac's AMD Radeon (what
    PyTorch's Metal backend supports on Intel Macs; Intel's own graphics run Metal slowly, unsupported), "cuda"
    for an NVIDIA card with CUDA_MEMORY or more (nvidia-smi comes with its driver) and a PyTorch built with CUDA,
    "dml" for an AMD Radeon or Intel Arc card on Windows with DirectML downloaded (cuda.py), or None: the processor.
    SSZ_GPU=0, 1 (or mps), cuda or dml says so instead, for tests."""
    forced = os.environ.get("SSZ_GPU")
    if forced:
        return {"0": None, "1": "mps"}.get(forced, forced)
    if default_engine() != "torch":
        return None
    try:
        if sys.platform == "darwin":
            found = subprocess.run(["/usr/sbin/system_profiler", "SPDisplaysDataType", "-json"],
                                   capture_output=True, text=True, timeout=20).stdout
            gpus = json.loads(found).get("SPDisplaysDataType", [])
            return "mps" if any("radeon" in g.get("sppci_model", "").lower()
                                or "amd" in g.get("spdisplays_vendor", "").lower() for g in gpus) else None
        if "+cu" in importlib.metadata.version("torch"):  # PyTorch built with CUDA ("2.8.0+cu126")
            return "cuda" if nvidia() else None
        if importlib.util.find_spec("torch_directml") is not None:
            return "dml" if directx_card() else None
        return None
    except (OSError, subprocess.SubprocessError, ValueError, importlib.metadata.PackageNotFoundError):
        return None


@lru_cache(maxsize=None)
def nvidia() -> bool:
    """An NVIDIA card with CUDA_MEMORY or more (nvidia-smi comes with its driver), whatever PyTorch is installed."""
    try:
        found = subprocess.run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                               capture_output=True, text=True, timeout=20, **paths.QUIET).stdout
        return any(float(line) >= CUDA_MEMORY for line in found.split() if line.strip())
    except (OSError, subprocess.SubprocessError, ValueError):
        return False  # no NVIDIA driver, say


@lru_cache(maxsize=None)
def directx_card():
    """The name of an AMD Radeon or Intel Arc card on Windows with DIRECTX_MEMORY or more of its own, for DirectML;
    None if there is none (an NVIDIA card goes through CUDA instead; graphics built into the processor share its
    memory, and are slower than it). SSZ_DIRECTX_CARD names one instead, for tests."""
    forced = os.environ.get("SSZ_DIRECTX_CARD")
    if forced is not None:
        return forced or None
    if sys.platform != "win32":
        return None
    try:
        found = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ADAPTERS],
                               capture_output=True, text=True, timeout=20, **paths.QUIET).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return _card(found)


def _card(adapters):
    """From ADAPTERS' lines ("name|bytes of its own memory"), the first Radeon or Arc with enough memory."""
    for line in adapters.splitlines():
        name, _, memory = line.strip().rpartition("|")
        try:
            megabytes = int(memory or 0) / 2**20
        except ValueError:
            continue
        if re.search(r"radeon|\barc\b", name, re.I) and megabytes >= DIRECTX_MEMORY:
            return name
    return None


def gpu_name(device) -> str:
    """How a device is shown: "NVIDIA GPU", "AMD GPU", "Intel GPU"."""
    if device.type == "privateuseone":  # DirectML
        return "Intel GPU" if re.search(r"\barc\b|intel", directx_card() or "", re.I) else "AMD GPU"
    return GPU_NAMES[device.type]


def _directml():
    """DirectML's device for the card directx_card() found (a laptop may also have graphics built into its
    processor, which come first), or its default one."""
    import torch_directml
    if torch_directml.device_count() < 1:  # asked for a device then, it crashes the whole process
        raise RuntimeError("DirectML has no device here (the card's driver may be too old)")
    card = (directx_card() or "").lower()
    for index in range(torch_directml.device_count()):
        if card and torch_directml.device_name(index).strip().lower() == card.strip():
            return torch_directml.device(index)
    return torch_directml.device()


@lru_cache(maxsize=None)
def gpu():
    """PyTorch's device for this GPU, if there is one and PyTorch can use it; None: the processor."""
    kind = gpu_kind()
    if kind is None:
        return None
    import torch
    try:
        if kind == "dml":
            device = _directml()
        else:
            usable = torch.backends.mps.is_available() if kind == "mps" else torch.cuda.is_available()
            if not usable:  # on Windows, PyTorch built without CUDA, or a driver too old for it
                return None
            device = torch.device(kind)
        (torch.ones(4, device=device) * 2).cpu()
    except Exception as problem:  # there, but not working
        log.warning("The GPU does not work, the processor instead: %s", problem)
        return None
    return device


def free_gpu():
    """What the GPU kept from the last piece, given back for the next one (Metal and CUDA keep it otherwise)."""
    torch = sys.modules.get("torch")
    try:
        if torch is not None and torch.backends.mps.is_available():
            torch.mps.empty_cache()
        if torch is not None and torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:  # a GPU in trouble; never in the way of the reason a run failed
        pass


def _attempts(trying) -> int:
    try:
        return int(trying.read_text() or 0)
    except (OSError, ValueError):
        return 0


def _unusable(name, why):
    log.warning("%s does not work on this Mac's GPU, and is not offered again: %s", name, why)
    GPU_DIR.mkdir(parents=True, exist_ok=True)
    (GPU_DIR / f"{name}.unusable").write_text(why)
    (GPU_DIR / f"{name}.trying").unlink(missing_ok=True)


def gpu_usable(name) -> bool:
    """Model `name` has not failed on this computer's GPU."""
    if (GPU_DIR / f"{name}.unusable").exists():
        return False
    trying = GPU_DIR / f"{name}.trying"
    if name not in _trying and _attempts(trying) >= 2:
        _unusable(name, "the helper stopped twice while it ran there for the first time")
        return False
    return True


def on_gpu(name) -> bool:
    """Model `name` can run on this computer's GPU: there is one good enough, and the model never failed on it."""
    if default_engine() != "torch" or gpu_kind() is None or not gpu_usable(name):
        return False
    # DirectML downloaded may still have no device (a driver too old): only then is PyTorch loaded to find out.
    return gpu_kind() != "dml" or gpu() is not None


@contextlib.contextmanager
def trial(name, label):
    """Runs model `name` on the GPU. If it fails there (out of memory, an operation this GPU cannot do), it is
    not offered on this computer again, and StemError("gpu") says so; a crash in its first runs is found next time."""
    from .audio import StemError
    trying = GPU_DIR / f"{name}.trying"
    first = not (GPU_DIR / f"{name}.works").exists()
    if first:
        GPU_DIR.mkdir(parents=True, exist_ok=True)
        trying.write_text(str(_attempts(trying) + 1))
        _trying.add(name)
    try:
        yield
    except (Cancelled, StemError):
        raise
    except Exception as problem:
        _unusable(name, f"{type(problem).__name__}: {problem}"[:300])
        raise StemError("gpu", f"{label} failed on the GPU: {problem}") from problem
    else:
        if first:
            (GPU_DIR / f"{name}.works").touch()
    finally:
        free_gpu()
        if first:
            trying.unlink(missing_ok=True)
            _trying.discard(name)


def physical_memory() -> int:
    """Bytes of memory this computer has (os.sysconf has no answer on Windows: GlobalMemoryStatusEx there)."""
    if sys.platform == "win32":
        import ctypes

        class Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + \
                       [(name, ctypes.c_ulonglong) for name in ("physical", "free", "page_file", "free_page_file",
                                                                "virtual", "free_virtual", "free_extended")]
        status = Status(length=ctypes.sizeof(Status))
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
        return status.physical
    return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")


class MLXEngine:
    label = "MLX (Apple GPU)"

    def __init__(self):
        import mlx.core as mx
        from demucs_mlx import Separator

        # MLX otherwise keeps gigabytes of freed buffers for reuse.
        mx.set_cache_limit(1 << 30)
        self.batch = 2 if physical_memory() > 12 << 30 else 1
        self.model = Separator(MODEL).model
        self.sources = list(self.model.sources)

    def run(self, mix: np.ndarray, step, level=None) -> dict:
        import mlx.core as mx
        from demucs_mlx.apply_mlx import apply_model

        inner = getattr(self.model, "models", [self.model])[0]
        stride = int((1 - OVERLAP) * int(inner.samplerate * inner.segment))
        total = math.ceil(math.ceil(mix.shape[1] / stride) / self.batch)
        calls = 0

        def tick():  # called by demucs-mlx before each batch
            nonlocal calls
            calls += 1
            step(min(calls / (total + 2), 0.98))

        out = apply_model(self.model, mx.array(mix)[None], shifts=0, overlap=OVERLAP,
                          batch_size=self.batch, _check_cancel=tick)
        mx.eval(out)
        result = np.array(out[0])
        del out
        mx.clear_cache()
        return dict(zip(self.sources, result))


class TorchEngine:
    def __init__(self):
        from demucs.pretrained import get_model
        self.model = get_model(MODEL)
        self.sources = list(self.model.sources)
        self.device = (gpu() if on_gpu(MODEL) else None) or "cpu"
        if self.device != "cpu" and self.device.type == "privateuseone":
            _demucs_ffts_on_processor()

    @property
    def label(self):
        return "PyTorch (CPU)" if self.device == "cpu" else f"PyTorch ({gpu_name(self.device)})"

    def run(self, mix: np.ndarray, step, level=None) -> dict:
        if self.device != "cpu":
            from .audio import StemError
            try:
                with trial(MODEL, "The standard model"):
                    return self._run(mix, step, level)
            except StemError as problem:
                if problem.code != "gpu":
                    raise
                log.warning("The processor from now on")
                self.device = "cpu"
                self.model.cpu()
        return self._run(mix, step, level)

    def _run(self, mix, step, level):
        import inspect

        import torch
        from demucs import apply

        length = mix.shape[1]
        wav = torch.from_numpy(mix)
        # Pieces of one song share the whole song's level.
        mean, std = level or (wav.mean(), wav.mean(0).std() + 1e-8)
        options = dict(shifts=0, split=True, overlap=OVERLAP, device=self.device)
        if "callback" in inspect.signature(apply.apply_model).parameters:  # demucs 4.1
            def callback(info):
                if info["state"] == "end":
                    step(min(info["segment_offset"] / length, 0.98))
            options["callback"] = callback
            follow = None
        else:  # demucs 4.0.1, on Intel Macs: its progress bar, counted instead of drawn
            options["progress"] = True
            follow = _Progress(step)
        with torch.no_grad(), (follow.borrowing(apply) if follow else contextlib.nullcontext()):
            out = apply.apply_model(self.model, ((wav - mean) / std)[None], **options)[0]
        return dict(zip(self.sources, (out * std + mean).cpu().numpy()))


def _demucs_ffts_on_processor():
    """demucs takes its FFTs and complex numbers to the processor on Apple's and Intel's GPUs, which have neither,
    but not on DirectML ("privateuseone"), which has neither too: there, the same, around HTDemucs's own steps.
    The spectrum is made on the processor (_spec), and the network's output turned back into sound there
    (_mask, _ispec), back on the card for what follows."""
    from demucs import htdemucs
    model = htdemucs.HTDemucs
    if getattr(model, "_ffts_on_processor", False):
        return
    spec, mask, ispec, forward = model._spec, model._mask, model._ispec, model.forward

    def on_card(t):
        return t.device.type == "privateuseone"

    def _spec(self, x):
        return spec(self, x.cpu())

    def _mask(self, z, m):
        return mask(self, z.cpu(), m.cpu())

    def _ispec(self, z, length=None, scale=0):
        x = ispec(self, z.cpu(), length, scale)
        return x.to(self._card) if self._card is not None else x

    def _forward(self, mix):
        self._card = mix.device if on_card(mix) else None
        return forward(self, mix)

    for name, wrapped in (("_spec", _spec), ("_mask", _mask), ("_ispec", _ispec), ("forward", _forward)):
        setattr(model, name, wrapped)
    model._card = None
    model._ffts_on_processor = True


class _Progress:
    """demucs 4.0.1 shows progress only through tqdm: while splitting, its tqdm is this, which hands each piece
    done to `step` as a fraction instead of drawing a bar."""

    def __init__(self, step):
        self.step = step

    def tqdm(self, pieces, **_):
        pieces = list(pieces)
        for done, piece in enumerate(pieces, 1):
            yield piece
            self.step(min(done / max(len(pieces), 1), 0.98))

    def borrowing(self, module):
        """While in use, `module`'s tqdm is this."""
        import contextlib

        @contextlib.contextmanager
        def borrowed():
            real, module.tqdm = module.tqdm, self
            try:
                yield
            finally:
                module.tqdm = real
        return borrowed()


def sw_ready() -> bool:
    return ready(SW_DIR, SW_FILES, SW_CHECKED)


def fetch_sw(progress=None):
    """Download BS-RoFormer SW once. `progress(fraction)` may raise to stop it."""
    fetch(SW_DIR, SW_URL, SW_FILES, SW_CHECKED, progress, "BS-RoFormer SW")


def ready(folder, files, checked) -> bool:
    return checked.exists() and all((folder / name).is_file() for name in files)


def fetch(folder, url, files, checked, progress=None, label="model"):
    """Download `files` {name: (bytes, sha256)} from `url` into `folder` once, each checked
    against its hash. `progress(fraction)` may raise to stop it."""
    if ready(folder, files, checked):
        return
    from .audio import StemError
    folder.mkdir(parents=True, exist_ok=True)
    total, done = sum(size for size, _ in files.values()), 0
    for name, (size, digest) in files.items():
        target, part = folder / name, folder / (name + ".part")
        made = hashlib.sha256()
        try:
            if target.is_file() and target.stat().st_size == size:  # fetched before, not yet checked
                with open(target, "rb") as kept:
                    for block in iter(lambda: kept.read(1 << 20), b""):
                        made.update(block)
                if made.hexdigest() == digest:
                    done += size
                    continue
                made = hashlib.sha256()
            with urllib.request.urlopen(url + name, timeout=60) as reply, open(part, "wb") as out:
                for block in iter(lambda: reply.read(1 << 20), b""):
                    out.write(block)
                    made.update(block)
                    done += len(block)
                    if progress:
                        progress(min(done / total, 1.0))
        except OSError as problem:  # no network, or the host is down
            part.unlink(missing_ok=True)
            raise StemError("model", f"{label} download failed: {problem}")
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        if made.hexdigest() != digest:
            part.unlink(missing_ok=True)
            raise StemError("model", f"{label} {name} does not match its published hash")
        if part.exists():
            part.replace(target)
    checked.touch()


def demix(mix: np.ndarray, forward, chunk: int, overlap: int, step=None) -> np.ndarray:
    """(stems, 2, n) from `mix` (2, n): `forward` splits (b, 2, chunk) into (b, stems, 2, chunk).
    Windows of `chunk` frames, `overlap` of them over each point, crossfaded, with the
    ends mirrored so the first and last sounds get as much context as the rest
    (as in ZFTurbo's Music-Source-Separation-Training)."""
    stride, length = chunk // overlap, mix.shape[1]
    border = chunk - stride
    mirrored = length > 2 * border
    padded = np.pad(mix, ((0, 0), (border, border)), mode="reflect") if mirrored else mix
    total = padded.shape[1]
    starts = list(range(0, max(1, total - chunk + stride), stride))
    fade = chunk // 10
    window = np.ones(chunk, np.float32)
    window[:fade], window[-fade:] = np.linspace(0, 1, fade), np.linspace(1, 0, fade)
    out, weight = None, np.zeros(total, np.float32)
    for done, start in enumerate(starts):
        if step:
            step(done / len(starts))
        piece = padded[:, start:start + chunk]
        n = piece.shape[1]
        result = forward(np.pad(piece, ((0, 0), (0, chunk - n)))[None])[0]
        if out is None:
            out = np.zeros((result.shape[0], 2, total), np.float32)
        here = window[:n].copy()
        if start == 0:
            here[:fade] = 1  # nothing earlier to blend with
        if start + chunk >= total:
            here[-min(fade, n):] = 1  # nothing later either
        out[:, :, start:start + n] += result[:, :, :n] * here
        weight[start:start + n] += here
    out /= np.maximum(weight, 1e-8)
    return out[:, :, border:border + length] if mirrored else out[:, :, :length]


class RoformerEngine:
    label = "BS-RoFormer SW, MLX (Apple GPU)"

    def __init__(self, fetching=None):
        fetch_sw(fetching)
        import mlx.core as mx
        from mlx_audio_separator.separator.models.roformer.loader import (
            convert_torch_to_mlx_weights, create_bs_roformer_mlx)

        mx.set_cache_limit(1 << 30)
        config = json.loads((SW_DIR / "config.json").read_text())
        model = create_bs_roformer_mlx(config)
        # The file keeps PyTorch's weight names. Unconverted, none would load, and
        # strict=False would hide that behind random weights.
        weights = convert_torch_to_mlx_weights(mx.load(str(SW_DIR / "model.safetensors")))
        model.load_weights(list(weights.items()), strict=True)
        model.eval()
        mx.eval(model.parameters())
        self.model = model
        self.chunk, self.overlap = config["audio"]["chunk_size"], config["inference"]["num_overlap"]
        self.sources = list(config["training"]["instruments"])

    def run(self, mix: np.ndarray, step, level=None) -> dict:
        import mlx.core as mx

        def forward(pieces):
            out = self.model(mx.array(pieces))
            mx.eval(out)
            return np.array(out)

        result = demix(np.ascontiguousarray(mix, dtype=np.float32), forward, self.chunk, self.overlap,
                       lambda fraction: step(min(fraction, 0.98)))
        mx.clear_cache()
        return dict(zip(self.sources, result))


class TorchRoformerEngine:
    """BS-RoFormer SW in PyTorch, on a GPU (on a processor it would take 20 minutes a song)."""

    def __init__(self, fetching=None):
        fetch_sw(fetching)
        from . import roformer
        self.device = gpu()
        self.label = f"BS-RoFormer SW, PyTorch ({gpu_name(self.device)})"
        config = json.loads((SW_DIR / "config.json").read_text())
        model = roformer.BSRoformer(config["model"])
        model.load_state_dict(roformer.read_safetensors(SW_DIR / "model.safetensors"), strict=True)
        self.model = model.eval()  # onto the GPU in run(), where a failure is caught
        self.chunk, self.overlap = config["audio"]["chunk_size"], config["inference"]["num_overlap"]
        self.sources = list(config["training"]["instruments"])

    def run(self, mix: np.ndarray, step, level=None) -> dict:
        import torch

        def forward(pieces):
            with torch.no_grad():
                out = self.model(torch.from_numpy(pieces)).numpy()
            free_gpu()
            return out

        with trial("bs-roformer-sw", "High quality"):
            self.model.to(self.device)
            result = demix(np.ascontiguousarray(mix, dtype=np.float32), forward, self.chunk, self.overlap,
                           lambda fraction: step(min(fraction, 0.98)))
        return dict(zip(self.sources, result))


def on_mlx() -> bool:
    """The MLX models run here: Apple silicon (or the test engine)."""
    kind = default_engine()
    return kind == "fake" or (kind == "mlx" and importlib.util.find_spec("mlx_audio_separator") is not None)


def high_quality() -> bool:
    """BS-RoFormer SW runs here: MLX on Apple silicon, or a good enough GPU it has not failed on."""
    return on_mlx() or on_gpu("bs-roformer-sw")


def models() -> list:
    """What this Mac can split with, and whether it is on disk yet."""
    kind = default_engine()
    slow = kind == "torch" and gpu_kind() != "cuda"  # an Intel Mac's GPU is; an NVIDIA card with 4 GB is not
    from . import drums, guitar, tabs
    return [{"id": "htdemucs_6s", "available": True, "ready": True},
            {"id": "bs-roformer-sw", "available": high_quality(), "ready": kind == "fake" or sw_ready(), "slow": slow},
            {"id": "lead-rhythm", "available": on_mlx() or on_gpu("lead-rhythm"),
             "ready": kind == "fake" or guitar.lead_ready(), "slow": slow},
            {"id": "drumsep", "available": on_mlx() or on_gpu("drumsep"),
             "ready": kind == "fake" or drums.kick_ready(), "slow": slow},
            {"id": "notes", "available": kind == "fake" or tabs.available(), "ready": kind == "fake" or tabs.ready()}]


def usable(model: str) -> str:
    """`model` if this Mac can split with it, else the standard one: settings can come from another Mac."""
    return model if any(m["id"] == model and m["available"] for m in models()) else MODEL


class ToneEngine:
    """Test double: six quiet copies that sum to the input. Not a separator."""
    label = "TEST ENGINE, not real separation"

    def run(self, mix, step, level=None):
        import time
        for i in range(10):
            step(i / 10)
            time.sleep(float(os.environ.get("SSZ_FAKE_DELAY", "0")))
        return {name: mix * ((i + 1) / 21) for i, name in enumerate(STEMS)}


def load(model=MODEL, fetching=None):
    """The engine for `model`. `fetching(fraction)` hears about a first download."""
    paths.prepare_environment()
    kind = default_engine()
    if kind == "fake":
        return ToneEngine()
    if model == "bs-roformer-sw":
        if kind == "mlx":
            return RoformerEngine(fetching)
        if gpu() is None or not high_quality():
            from .audio import StemError
            raise StemError("model", "BS-RoFormer SW needs Apple silicon or a good enough GPU")
        return TorchRoformerEngine(fetching)
    engine = {"mlx": MLXEngine, "torch": TorchEngine}[kind]()
    paths.READY.touch()
    return engine
