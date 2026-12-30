"""Decode any supported song to 44.1 kHz stereo float32, and write stems."""
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

from . import paths

RATE = 44100
MAX_SECONDS = 10 * 60
MAX_BYTES = 200 * 1024 * 1024
EXTENSIONS = {".wav", ".flac", ".mp3", ".m4a", ".aac", ".ogg", ".aif", ".aiff"}


class StemError(Exception):
    """An expected failure. `code` is translated by the interface."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code


def _convert(source: Path, target: Path) -> bool:
    """Convert with macOS's own afconvert, or ffmpeg when it is installed."""
    commands = []
    if shutil.which("afconvert"):
        commands.append(["afconvert", "-f", "WAVE", "-d", "LEF32", str(source), str(target)])
    if shutil.which("ffmpeg"):
        commands.append(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(source), "-vn",
                         "-t", str(MAX_SECONDS + 1), "-c:a", "pcm_f32le", str(target)])
    for command in commands:
        try:
            done = subprocess.run(command, capture_output=True, timeout=180, **paths.QUIET)
        except subprocess.TimeoutExpired:
            continue
        if done.returncode == 0 and target.exists():
            return True
    return False


def _read(path: Path) -> np.ndarray:
    info = sf.info(str(path))
    if info.frames <= 0:
        raise StemError("empty")
    if info.frames / info.samplerate > MAX_SECONDS:
        raise StemError("too_long")
    data, rate = sf.read(str(path), dtype="float32", always_2d=True)
    if len(data) == 0:
        raise StemError("empty")
    # Mono becomes two equal channels; surround files keep front left and right.
    data = np.repeat(data, 2, axis=1) if data.shape[1] == 1 else data[:, :2]
    if rate != RATE:
        import soxr
        data = soxr.resample(data, rate, RATE)
    return np.nan_to_num(np.ascontiguousarray(data.T, dtype=np.float32))


def load(path: Path) -> np.ndarray:
    """Return (2, samples) float32 at 44.1 kHz."""
    path = Path(path)
    if path.suffix.lower() not in EXTENSIONS:
        raise StemError("format")
    if path.stat().st_size > MAX_BYTES:
        raise StemError("too_big")
    try:
        return _read(path)
    except sf.LibsndfileError:
        pass  # M4A and AAC are not handled by libsndfile
    with tempfile.TemporaryDirectory() as folder:
        wav = Path(folder) / "audio.wav"
        if not _convert(path, wav):
            raise StemError("unreadable")
        try:
            return _read(wav)
        except sf.LibsndfileError as exc:
            raise StemError("unreadable", str(exc)) from exc


def shared_scale(stems: dict) -> float:
    """One gain for all stems: prevents clipping and keeps their balance."""
    peak = max(float(np.abs(s).max()) for s in stems.values())
    return 1.0 if peak <= 0.999 else 0.999 / peak


def write(path: Path, audio: np.ndarray, subtype: str = "PCM_24") -> None:
    # WAVEX is WAV's form for more than two channels.
    sf.write(str(path), audio.T, RATE, subtype=subtype, format="WAV" if len(audio) <= 2 else "WAVEX")


def peaks(audio: np.ndarray, bins: int = 800) -> list:
    mono = np.abs(audio).max(axis=0)
    edges = np.linspace(0, len(mono), min(bins, len(mono)) + 1, dtype=np.int64)
    return [round(float(v), 3) for v in np.maximum.reduceat(mono, edges[:-1])]
