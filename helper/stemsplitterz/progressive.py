"""Splitting a song piece by piece, so it can be heard before it is finished.

The song is divided into cells of CELL seconds. Each run splits a few cells,
with MARGIN seconds of extra sound on both sides so the model hears what comes
before and after. The stems go straight into float WAV files of the song's
full length, which the app's player reads while they are being written.

Runs meet with a short crossfade (BLEND), so a join cannot be heard even where
two runs gave slightly different results. The model itself only ever works on
7.8-second pieces, so the stems are practically the same as a whole-song split.
"""
import os
import struct

import numpy as np

from . import STEMS

RATE = 44100
CELL = 10.0       # seconds; what the app is told is ready or not
MARGIN = 2.5      # seconds of context each side of a run
BLEND = 0.25      # seconds of crossfade where runs meet
FIRST, LATER = 1, 3  # cells per run: a quick first one, then longer ones
BINS = 800        # waveform resolution, as in audio.peaks


def create(path, frames):
    """A float32 stereo WAV of `frames` frames, silent, and a writable view of it."""
    size = frames * 8
    header = (b"RIFF" + struct.pack("<I", 36 + size) + b"WAVEfmt " +
              struct.pack("<IHHIIHH", 16, 3, 2, RATE, RATE * 8, 8, 32) + b"data" + struct.pack("<I", size))
    with open(path, "wb") as out:
        out.write(header)
        out.truncate(len(header) + size)  # sparse: nothing is written yet
    return np.memmap(path, dtype="<f4", mode="r+", offset=len(header), shape=(frames, 2))


def next_run(ready, focus_cell, first):
    """(first cell, count) of the next run: from the place being listened to if that
    still needs splitting, else the earliest cell that does. None when all are done."""
    todo = [i for i, done in enumerate(ready) if not done]
    if not todo:
        return None
    later = [i for i in todo if focus_cell is not None and i >= focus_cell]
    start = later[0] if later else todo[0]
    count = 1
    while count < (FIRST if first else LATER) and start + count < len(ready) and not ready[start + count]:
        count += 1
    return start, count


def place(view, piece, start, before_ready, after_ready):
    """Write `piece` (frames, 2) from frame `start`. The last BLEND seconds of the
    piece run past the run's own cells. Where a neighbour is already ready, the two
    are crossfaded so the join is smooth."""
    blend = int(BLEND * RATE)
    piece = piece.copy()
    end = start + len(piece)
    if before_ready and start > 0:
        n = min(blend, len(piece))
        ramp = np.linspace(0, 1, n, endpoint=False, dtype=np.float32)[:, None]
        piece[:n] = view[start:start + n] * (1 - ramp) + piece[:n] * ramp
    if after_ready and len(piece) > blend:
        ramp = np.linspace(0, 1, blend, endpoint=False, dtype=np.float32)[:, None]
        piece[-blend:] = piece[-blend:] * (1 - ramp) + view[end - blend:end] * ramp
    view[start:end] = piece


def peaks(views, frames):
    """Waveform peaks per stem, as audio.peaks would give for the finished files."""
    edges = np.linspace(0, frames, min(BINS, frames) + 1, dtype=np.int64)
    return [[round(float(v), 3) for v in np.maximum.reduceat(np.abs(view).max(1), edges[:-1])] for view in views]


class _Moved(Exception):
    """The listener jumped to a part this run is not splitting."""


class Run:
    """Splits `mix` (2, frames) with `separate(window, step) -> {stem: (2, n)}` into
    `folder`. `progress(ready, fraction)` hears about each finished run; `focus()`
    says which second is being listened to, or None."""

    def __init__(self, folder, mix):
        self.mix, self.frames = mix, mix.shape[1]
        self.cell = int(CELL * RATE)
        self.ready = [False] * max(1, -(-self.frames // self.cell))
        os.makedirs(folder, exist_ok=True)
        self.files = [os.path.join(folder, f"{s}.wav") for s in STEMS]
        self.views = [create(f, self.frames) for f in self.files]

    def go(self, separate, progress, focus):
        first = True
        while True:
            seconds = focus()
            choice = next_run(self.ready, None if seconds is None else int(seconds // CELL), first)
            if choice is None:
                return
            start, count = choice
            a, b = start * self.cell, min(self.frames, (start + count) * self.cell)
            margin, blend = int(MARGIN * RATE), int(BLEND * RATE)
            low, high = max(0, a - margin), min(self.frames, b + margin)
            done = sum(self.ready)

            def step(fraction):
                # A jump to an unready part elsewhere is worth more than finishing this run.
                now = focus()
                if now is not None and now != seconds:
                    cell = min(int(now // CELL), len(self.ready) - 1)
                    if not self.ready[cell] and not start <= cell < start + count:
                        raise _Moved
                progress(None, (done + count * fraction) / len(self.ready))

            try:
                stems = separate(np.ascontiguousarray(self.mix[:, low:high]), step)
            except _Moved:
                continue
            tail = min(high, b + blend)
            after = start + count < len(self.ready) and self.ready[start + count]
            for view, stem in zip(self.views, STEMS):
                place(view, stems[stem][:, a - low:tail - low].T, a, start > 0 and self.ready[start - 1], after)
                view.flush()  # on disk before anyone is told it is ready
            for i in range(start, start + count):
                self.ready[i] = True
            first = False
            progress(list(self.ready), sum(self.ready) / len(self.ready))

    def stems(self):
        """The finished stems as (2, frames) arrays, without copying them."""
        return {s: view.T for s, view in zip(STEMS, self.views)}
