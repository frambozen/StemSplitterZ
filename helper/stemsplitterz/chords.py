"""Name the chords of a song from its pitched stems.

1. Spectrum: how strong each pitch is, about 10 times a second.
2. Notes: every real note also sounds at its overtones. Explain the spectrum
   as a sum of notes *with* their overtones, which removes the false ones
   (non-negative factorisation).
3. Fold the notes into the 12 pitch classes, averaged over each beat, with the
   bass stem kept apart because it usually plays the root.
4. Score every chord on every beat, then pick the best path through the song;
   changing chord costs something, and less at the start of a bar (Viterbi).
"""
import numpy as np

RATE = 44100
DOWN = 4                      # work at 11 kHz: chords live below 2 kHz
SR = RATE // DOWN
SIZE, HOP = 4096, 1024
LOW, NOTES = 28, 68           # E1 upwards
SHARP = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
FLAT = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
# notes in the chord, and how much evidence the name must beat a plainer one by
QUALITIES = {"": ((0, 4, 7), 0.0), "m": ((0, 3, 7), 0.0), "7": ((0, 4, 7, 10), 0.035),
             "maj7": ((0, 4, 7, 11), 0.035), "m7": ((0, 3, 7, 10), 0.035),
             "sus4": ((0, 5, 7), 0.045), "dim": ((0, 3, 6), 0.05), "5": ((0, 7), 0.06)}
BASS, PLAIN, STEADY = 0.22, 1.0, 1.3  # weight of the bass, of plain names, of not changing
MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def _spectrum(mono):
    taps = np.arange(-32, 33)
    kernel = np.sinc(taps / DOWN * 0.9) * np.hanning(65)
    small = np.convolve(mono, kernel / kernel.sum(), "same")[::DOWN].astype(np.float32)
    frames = len(small) // HOP + 1
    padded = np.pad(small, (SIZE // 2, SIZE))
    window = np.hanning(SIZE).astype(np.float32)
    out = np.empty((frames, SIZE // 2 + 1), np.float32)
    for a in range(0, frames, 512):
        index = np.arange(a, min(a + 512, frames))[:, None] * HOP + np.arange(SIZE)
        out[a:a + 512] = np.abs(np.fft.rfft(padded[index] * window))
    return out


def _tuning(spectrum):
    """How far the band is tuned from A=440, in semitones (-0.5 to 0.5)."""
    lo, hi = int(100 * SIZE / SR), int(1500 * SIZE / SR)
    mean = spectrum[:: max(1, len(spectrum) // 600)]
    a, b, c = mean[:, lo - 1:hi - 1], mean[:, lo:hi], mean[:, lo + 1:hi + 1]
    peak = (b > a) & (b > c) & (b > 0.1 * mean.max(1, keepdims=True)) & (b > 1e-3)
    if not peak.any():
        return 0.0
    la, lb, lc = (np.log(x[peak] + 1e-9) for x in (a, b, c))
    place = np.nonzero(peak)[1] + lo + 0.5 * (la - lc) / (la - 2 * lb + lc - 1e-9)
    pitch = 69 + 12 * np.log2(place * SR / SIZE / 440)
    angle = np.angle((b[peak] * np.exp(2j * np.pi * pitch)).sum())
    return float(angle / (2 * np.pi))


def _notes(spectrum, tuning):
    """Strength of each of NOTES semitones, overtones explained away."""
    steps = 3
    pitches = LOW - 1 + tuning + np.arange((NOTES + 14) * steps) / steps
    places = 440 * 2 ** ((pitches - 69) / 12) * SIZE / SR
    index = np.minimum(places.astype(int), spectrum.shape[1] - 2)
    part = (places - index).astype(np.float32)
    lines = spectrum[:, index] * (1 - part) + spectrum[:, index + 1] * part
    # Even out tone colour: divide by the local average over an octave.
    kernel = np.hanning(12 * steps + 3)[1:-1]
    kernel /= kernel.sum()
    around = np.apply_along_axis(lambda r: np.convolve(r, kernel, "same"), 1, lines)
    lines = lines / (around + 0.02 * around.max() + 1e-6) ** 0.6

    # One column per note: its fundamental and overtones as the window smears them.
    shapes = np.zeros((len(pitches), NOTES), np.float32)
    for note in range(NOTES):
        base = 440 * 2 ** ((LOW + tuning + note - 69) / 12) * SIZE / SR
        for k in range(1, 9):
            away = np.abs(places - base * k)
            shapes[:, note] += 0.7 ** (k - 1) * np.maximum(0, 1 - away / 2) ** 1.0
    shapes /= np.linalg.norm(shapes, axis=0) + 1e-9
    fit, both = lines @ shapes, shapes.T @ shapes
    notes = np.full_like(fit, fit.mean() + 1e-6)
    for _ in range(40):
        notes *= fit / (notes @ both + 1e-6 + 0.02 * fit.max(1, keepdims=True))
    return notes


def _per_beat(notes, edges):
    rows = np.empty((len(edges) - 1, notes.shape[1]))
    for i, (a, b) in enumerate(zip(edges, edges[1:])):
        # Skip the blur from the previous beat at the window's edge.
        first = int(np.ceil((a + 0.06) * SR / HOP))
        rows[i] = notes[min(first, len(notes) - 1):max(first + 1, int((b + 0.02) * SR / HOP))].mean(0) \
            if first < len(notes) else 0
    return rows


def _fold(notes, low, high):
    out = np.zeros((len(notes), 12))
    for n in range(notes.shape[1]):
        if low <= LOW + n < high:
            out[:, (LOW + n) % 12] += notes[:, n]
    return out


def _unit(x):
    return x / (np.linalg.norm(x, axis=1, keepdims=True) + 1e-9)


def find_key(chroma):
    total = chroma.sum(0)
    if total.sum() <= 0:
        return None
    best = max((np.corrcoef(np.roll(shape, root), total)[0, 1], root, mode)
               for shape, mode in ((MAJOR, "major"), (MINOR, "minor")) for root in range(12))
    return {"root": best[1], "mode": best[2]}


def chord_key(chords, seconds):
    """The key whose own chords fill the most time, favouring its home chord."""
    ends = [c["t"] for c in chords[1:]] + [seconds]
    played = [(c["root"], c["kind"], e - c["t"]) for c, e in zip(chords, ends) if c["root"] is not None]
    if not played:
        return None
    minorish = {"m": 1, "m7": 1, "": 0, "7": 0, "maj7": 0}
    home = {"major": {0: 0, 2: 1, 4: 1, 5: 0, 7: 0, 9: 1}, "minor": {0: 1, 3: 0, 5: 1, 7: 1, 8: 0, 10: 0}}
    best = None
    for mode, steps in home.items():
        for root in range(12):
            total = 0
            for i, (r, kind, length) in enumerate(played):
                step, fits = (r - root) % 12, 0
                if step in steps:
                    fits = 1 if minorish.get(kind, steps[step]) == steps[step] else 0
                    if mode == "minor" and step == 7 and kind in ("", "7"):
                        fits = 1  # the major V of a minor key
                if step == 0 and fits:
                    fits += 0.35 + 0.5 * (i in (0, len(played) - 1))
                total += fits * length
            if best is None or total > best[0]:
                best = (total, root, mode)
    return {"root": best[1], "mode": best[2]}


def uses_flats(key) -> bool:
    if not key:
        return False
    major = key["root"] if key["mode"] == "major" else (key["root"] + 3) % 12
    return major in (5, 10, 3, 8, 1)


def detect(stems, beats, downbeat=0, per_bar=4):
    """Return {"chords": [{"t", "root", "kind"}], "key"}; root None = no chord."""
    mono = {k: v.mean(0) if v.ndim == 2 else v for k, v in stems.items() if k not in ("drums", "kick")}
    bass = mono.pop("bass")
    voice = mono.pop("vocals", 0)
    upper = sum(mono.values()) + 0.25 * voice
    seconds = len(bass) / RATE
    nothing = {"chords": [], "key": None}
    if seconds < 1:
        return nothing
    high, low = _spectrum(upper + 0.5 * bass), _spectrum(bass)
    loud = np.sqrt(np.square(high).mean(1))
    if np.percentile(loud, 95) < 1e-2:
        return nothing
    if len(beats) >= 4:
        edges = np.unique(np.concatenate([[0], beats, [seconds]]))
        first = 1 if beats[0] > 0 else 0
    else:
        edges, first = np.append(np.arange(0, seconds, 0.5), seconds), 0
    tuning = _tuning(high)
    treble = _fold(_per_beat(_notes(high, tuning), edges), 45, 90)
    root = _fold(_per_beat(_notes(low, tuning), edges), 28, 60)
    levels = np.interp((edges[:-1] + edges[1:]) / 2, np.arange(len(loud)) * HOP / SR, loud)
    treble, root = _unit(treble ** 0.7), _unit(root)

    names, shapes, basses, costs = [], [], [], []
    for r in range(12):
        for kind, (tones, cost) in QUALITIES.items():
            shape, under = np.zeros(12), np.zeros(12)
            for tone in tones:
                shape[(r + tone) % 12] = 0.75 if tone in (10, 11) else 1
            under[(r + np.array(tones)) % 12] = 0.25
            under[r] = 1
            names.append((r, kind))
            shapes.append(shape / np.linalg.norm(shape))
            basses.append(under)
            costs.append(cost)
    key = find_key(treble)
    scale = {(key["root"] + s) % 12 for s in
             ((0, 2, 4, 5, 7, 9, 11) if key["mode"] == "major" else (0, 2, 3, 5, 7, 8, 10))} if key else set()
    foreign = np.array([sum((r + t) % 12 not in scale for t in QUALITIES[k][0]) for r, k in names])
    score = (treble @ np.array(shapes).T + BASS * root @ np.array(basses).T
             - PLAIN * np.array(costs) - 0.012 * foreign)
    silent = levels < 0.04 * np.percentile(levels, 90)
    none = np.where(silent, 3.0, 0.45)
    score = np.column_stack([score, none])

    position = (np.arange(len(score)) - first - downbeat) % per_bar
    change = np.where(position == 0, 0.10, np.where((per_bar == 4) & (position == 2), 0.17, 0.30))
    if len(beats) < 4:
        change[:] = 0.2
    best, back = score[0].copy(), []
    for i in range(1, len(score)):
        top = int(best.argmax())
        move = best[top] - STEADY * change[i]
        back.append(np.where(best >= move, np.arange(len(best)), top))
        best = np.maximum(best, move) + score[i]
    path = [int(best.argmax())]
    for pointers in reversed(back):
        path.append(int(pointers[path[-1]]))
    out = []
    for t, state in zip(edges, path[::-1]):
        r, kind = names[state] if state < len(names) else (None, "")
        if not out or (out[-1]["root"], out[-1]["kind"]) != (r, kind):
            out.append({"t": round(float(t), 4), "root": r, "kind": kind})
    return {"chords": out, "key": chord_key(out, seconds) or key}


def name(root, kind, flats=False):
    return "N" if root is None else (FLAT if flats else SHARP)[root % 12] + kind
