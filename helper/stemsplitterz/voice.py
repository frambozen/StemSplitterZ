"""Spoken cue names, made by macOS's own `say` command. Nothing goes online."""
import hashlib
import re
import shutil
import subprocess
import tempfile
import uuid
from functools import lru_cache
from pathlib import Path

import numpy as np
import soundfile as sf

from . import paths
from .audio import RATE


@lru_cache
def _voice(lang: str):
    """A plain voice for the language, or None for the Mac's default voice."""
    try:
        listing = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    voices = re.findall(r"^(.+?)\s+([a-z]{2,3}_\w+)\s+#", listing, re.M)
    wanted = "Damayanti" if lang == "id" else "Samantha"
    if any(name == wanted for name, _ in voices):
        return wanted
    # Several English voices are novelty ones, so only pick by language for Indonesian.
    return next((name for name, code in voices if lang == "id" and code == "id_ID"), None)


def _beeps() -> np.ndarray:
    """Used when there is no speech: three rising notes, unlike the click."""
    t = np.arange(int(0.12 * RATE)) / RATE
    return np.concatenate([0.5 * np.sin(2 * np.pi * f * t) * np.sin(np.pi * t / 0.12)
                           for f in (520, 660, 880)]).astype(np.float32)


def _made(text: str, lang: str):
    """Speech as mono 44.1 kHz, or None where the Mac cannot provide it."""
    if not text or not shutil.which("say"):
        return None
    voice = _voice(lang)
    with tempfile.TemporaryDirectory() as temp:
        made = Path(temp) / "voice.wav"
        command = ["say", "-o", str(made), "--file-format=WAVE", "--data-format=LEI16@22050"]
        command += ["-v", voice] if voice else []
        try:
            subprocess.run(command, input=text, text=True, capture_output=True, timeout=20, check=True)
            data, rate = sf.read(str(made), dtype="float32", always_2d=True)
        except (OSError, subprocess.SubprocessError, sf.LibsndfileError):
            return None
    data = data.mean(1)
    loud = np.flatnonzero(np.abs(data) > 0.01)
    if not len(loud):
        return None
    import soxr
    data = soxr.resample(data[loud[0]:loud[-1] + 1], rate, RATE)  # no silence, so it lands on time
    return 0.8 * data / np.abs(data).max()


def file(text: str, lang: str = "en") -> Path:
    """A WAV of the words, kept so each is only made once."""
    lang = "id" if lang == "id" else "en"
    # [[...]] would be read by `say` as a command, not as words.
    text = re.sub(r"[\[\]\x00-\x1f]+", " ", text).strip()[:60]
    folder = paths.SUPPORT / "voice"
    folder.mkdir(parents=True, exist_ok=True)
    kept = folder / (hashlib.sha256(f"{lang}|{text}".encode()).hexdigest()[:24] + ".wav")
    if kept.is_file():
        return kept
    data = _made(text, lang)
    if data is None:
        kept = folder / "beeps.wav"
        data = _beeps()
    part = kept.with_name(f"{uuid.uuid4().hex}.part")
    sf.write(str(part), data, RATE, subtype="PCM_16", format="WAV")
    part.replace(kept)
    return kept


def speak(text: str, lang: str = "en") -> np.ndarray:
    """Mono float32 at 44.1 kHz."""
    return sf.read(str(file(text, lang)), dtype="float32")[0]
