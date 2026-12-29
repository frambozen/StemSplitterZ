"""Tab from a guitar or bass stem: the notes it plays, one melody line on the song's beat grid,
and a string and fret for each note.

Notes come from Spotify's Basic Pitch model (Apache-2.0), run with ONNX Runtime. Its note decoding
is ported here (from basic_pitch/note_creation.py, v0.4.0) so that librosa, TensorFlow and the rest
of its package are not needed. A draft to correct by hand: on two songs checked against tabs players
verified, 85-88% of notes came out on the right 16th, string and fret; against Ultimate Guitar's
official Sweet Child O' Mine tabs, 83% of the lead's notes at the right pitch (83% of those on the
official string and fret) and 73% of the bass's (79%).
"""
import importlib.util
import math
from functools import lru_cache

import numpy as np

from . import paths

NOTES_DIR = paths.MODELS / "basic-pitch"
NOTES_URL = ("https://raw.githubusercontent.com/spotify/basic-pitch/"
             "9991303bba609a3b93089d13ec80d1d495083596/basic_pitch/saved_models/icassp_2022/")  # v0.4.0
NOTES_FILES = {"nmp.onnx": (230444, "2c3c1d144bfa61ad236e92e169c13535c880469a12a047d4e73451f2c059a0ec")}
NOTES_CHECKED = NOTES_DIR / ".checked"

# Strings low to high, as MIDI notes.
TUNINGS = {"standard": [40, 45, 50, 55, 59, 64], "half_down": [39, 44, 49, 54, 58, 63],
           "drop_d": [38, 45, 50, 55, 59, 64], "bass": [28, 33, 38, 43], "bass_half_down": [27, 32, 37, 42]}
FRETS = 24  # the most a note typed in by hand may have
NECK = {"guitar": 22, "bass": 20}  # the most a transcribed note may have: what most necks have
STEMS = ("lead", "guitar", "bass")  # stems a tab can be made from

# The model: 2-second windows at 22050 Hz, 86 frames a second, 88 piano keys from A0.
RATE, HOP = 22050, 256
FPS = RATE // HOP
WINDOW = RATE * 2 - HOP
WINDOW_FRAMES = FPS * 2
OVERLAP_FRAMES = 30
LOWEST = 21  # MIDI note of the first key
# Settings chosen on every reference at once (two openings players verified, Ultimate Guitar's official
# Sweet Child O' Mine lead and bass tabs): the most notes on the right string and fret, losing none.
ONSET, FRAME, SHORTEST = 0.5, 0.4, 0.060  # attack and sound thresholds, and the shortest note in seconds
STRONG = 0.8  # an attack this clear is a picked note, not an overtone
# Players let a note ring under the next (Sweet Child O' Mine's riff: G11 on while E14 is picked); the new
# note can then sound faintly beside the ringing one, an octave below, and still be a note.
FAINT = 0.25
RINGING_ONLY = True


@lru_cache(maxsize=None)
def available() -> bool:
    """ONNX Runtime is there and loads on this Mac; if not, the app offers no transcribing."""
    if importlib.util.find_spec("onnxruntime") is None:
        return False
    try:
        import onnxruntime  # noqa: F401
    except Exception:  # installed, but not for this Mac
        return False
    return True


def ready() -> bool:
    from . import engine
    return engine.ready(NOTES_DIR, NOTES_FILES, NOTES_CHECKED)


class NoteModel:
    """Basic Pitch's note model. `activations(mono, rate)` is (note, onset), each frames x 88 keys."""

    def __init__(self, fetching=None):
        from . import engine
        engine.fetch(NOTES_DIR, NOTES_URL, NOTES_FILES, NOTES_CHECKED, fetching, "Note model")
        import onnxruntime
        options = onnxruntime.SessionOptions()
        options.log_severity_level = 3
        self.session = onnxruntime.InferenceSession(str(NOTES_DIR / "nmp.onnx"), options, providers=["CPUExecutionProvider"])

    def activations(self, mono, rate, step=None):
        import soxr
        audio = soxr.resample(np.asarray(mono, dtype=np.float32), rate, RATE).astype(np.float32)
        length = len(audio)
        overlap = OVERLAP_FRAMES * HOP
        audio = np.concatenate([np.zeros(overlap // 2, np.float32), audio])
        starts = range(0, len(audio), WINDOW - overlap)
        notes, onsets = [], []
        for n, i in enumerate(starts):
            window = audio[i:i + WINDOW]
            window = np.pad(window, (0, WINDOW - len(window)))
            note, onset = self.session.run(["StatefulPartitionedCall:1", "StatefulPartitionedCall:2"],
                                           {"serving_default_input_2:0": window[None, :, None]})
            notes.append(note[0])
            onsets.append(onset[0])
            if step:
                step((n + 1) / len(starts))
        keep = int(length * FPS / RATE)
        cut = OVERLAP_FRAMES // 2  # half the overlap off each side of each window
        return tuple(np.concatenate([w[cut:-cut] for w in part])[:keep] for part in (notes, onsets))


class ToneNotes:
    """Test double for NoteModel: the strongest frequency of each frame as a note. Not a transcriber."""

    def activations(self, mono, rate, step=None):
        mono = np.asarray(mono, dtype=np.float32)
        hop = rate / FPS
        count = int(len(mono) / hop)
        note, onset = np.zeros((count, 88), np.float32), np.zeros((count, 88), np.float32)
        last = None
        for i in range(count):
            middle = int(i * hop)
            piece = mono[max(0, middle - 2048):middle + 2048]
            if len(piece) < 4096 or np.sqrt(np.mean(piece ** 2)) < 0.01:
                last = None
                continue
            spectrum = np.abs(np.fft.rfft(piece * np.hanning(4096)))
            hz = np.argmax(spectrum) * rate / 4096
            key = int(round(69 + 12 * math.log2(max(hz, 20) / 440))) - LOWEST
            if 0 <= key < 88:
                note[i, key] = 0.9
                if key != last:
                    onset[i, key] = 0.9
                last = key
        if step:
            step(1.0)
        return note, onset


# ---- note decoding, ported from Basic Pitch ------------------------------------------------------
def frame_times(count):
    """Each frame's time in seconds; the model's windows overlap a little less than they claim."""
    offset = HOP / RATE * (WINDOW_FRAMES - WINDOW / HOP) + 0.0018
    i = np.arange(count)
    return i * HOP / RATE - offset * np.floor(i / WINDOW_FRAMES)


def decode(note, onset, low_hz, high_hz, onset_threshold=None, frame_threshold=None, shortest=SHORTEST,
           strong=None, faint=None, ringing_only=None):
    """(start s, end s, MIDI note, strength, attack) for each note in the model's output: strength is how
    loud it sounds on average, attack how clearly it was picked."""
    onset_threshold = ONSET if onset_threshold is None else onset_threshold
    frame_threshold = FRAME if frame_threshold is None else frame_threshold
    strong = STRONG if strong is None else strong
    faint = FAINT if faint is None else faint
    ringing_only = RINGING_ONLY if ringing_only is None else ringing_only
    frames, onsets = note.copy(), onset.copy()
    count = frames.shape[0]
    if count < 3:
        return []
    top = int(round(12 * math.log2(high_hz / 440) + 69)) - LOWEST
    bottom = int(round(12 * math.log2(low_hz / 440) + 69)) - LOWEST
    for m in (frames, onsets):
        m[:, max(0, top):] = 0
        m[:, :max(0, bottom)] = 0
    # onsets also where a frame jumps up
    jumps = []
    for n in (1, 2):
        padded = np.concatenate([np.zeros((n, frames.shape[1])), frames])
        jumps.append(padded[n:] - padded[:-n])
    jump = np.min(jumps, axis=0)
    jump[jump < 0] = 0
    jump[:2] = 0
    if jump.max() > 0:
        jump = onsets.max() * jump / jump.max()
    onsets = np.maximum(onsets, jump)
    peak = np.zeros_like(onsets)
    inner = (onsets[1:-1] > onsets[:-2]) & (onsets[1:-1] > onsets[2:])
    peak[1:-1][inner] = onsets[1:-1][inner]
    shortest_frames = int(round(shortest * FPS))
    left = frames.copy()  # energy no note has claimed yet
    found = []
    t_idx, f_idx = np.where(peak >= onset_threshold)
    for start, key in zip(t_idx[::-1], f_idx[::-1]):  # backwards in time
        if start >= count - 1:
            continue
        i, quiet = start + 1, 0
        # A clearly picked note is a note even when it sounds faintly, as under a louder one still ringing.
        ringing = key >= 12 and frames[start, key - 12] >= frame_threshold
        hold = faint if onsets[start, key] >= strong and (ringing or not ringing_only) else frame_threshold
        while i < count - 1 and quiet < 11:
            quiet = quiet + 1 if left[i, key] < hold else 0
            i += 1
        i -= quiet
        if i - start <= shortest_frames:
            continue
        left[start:i, max(0, key - 1):key + 2] = 0
        found.append((start, i, key + LOWEST, float(np.mean(frames[start:i, key])), float(onsets[start, key])))
    # the "melodia trick": strong energy no onset accounted for is a note too
    while left.max() > frame_threshold:
        middle, key = np.unravel_index(np.argmax(left), left.shape)
        left[middle, key] = 0
        ends = []
        for direction in (1, -1):
            i, quiet = middle + direction, 0
            while 0 < i < count - 1 and quiet < 11:
                quiet = quiet + 1 if left[i, key] < frame_threshold else 0
                left[i, max(0, key - 1):key + 2] = 0
                i += direction
            ends.append(i - direction * (1 + quiet))
        end, start = ends
        if end - start <= shortest_frames:
            continue
        found.append((start, end, key + LOWEST, float(np.mean(frames[start:end, key])), float(onsets[start:end, key].max())))
    times = frame_times(count)
    return sorted((float(times[a]), float(times[b]), int(p), s, attack) for a, b, p, s, attack in found)


# ---- from notes to tab -------------------------------------------------------------------------
def merged(notes):
    """A note heard twice: a very short note (under 90 ms) followed straight away by the same pitch is one."""
    out = []
    for n in sorted(notes, key=lambda n: (n[2], n[0])):
        if out and out[-1][2] == n[2] and out[-1][1] - out[-1][0] < 0.09 and n[0] - out[-1][1] < 0.03:
            last = out[-1]
            out[-1] = (last[0], max(last[1], n[1]), last[2], max(last[3], n[3])) + tuple(last[4:])
            continue
        out.append(tuple(n))
    return sorted(out)


RESTRUCK = 6.0  # keeping a ringing note's echo over the octave above it: more than leaping up an octave and back


def melody(notes, low=0):
    """One line through notes that start together (within 40 ms): each step the note that continues
    the line best, not simply the loudest. Notes below `low` (a chord's bass under a riff) cost more.
    A riff often picks a note an octave above one still ringing (Sweet Child O' Mine's D11 then B14):
    the ringing note is heard starting again with it, a little louder, so a note that repeats the line's
    last note as it ends, beside its octave above, gives way to the octave."""
    groups = []
    for n in sorted(merged(notes)):
        if groups and n[0] - groups[-1][0][0] < 0.04:
            groups[-1].append(n)
        else:
            groups.append([n])
    if not groups:
        return []

    def own(n):
        return -2.0 * n[3] + (1.5 if n[2] < low else 0.0)

    cost = [[own(n) for n in groups[0]]]
    back = []
    def echo(before, n, group):
        return (n[2] == before[2] and n[0] - before[1] < 0.05
                and any(m[2] == n[2] + 12 and (m[1] - m[0] >= 0.12 or (len(m) > 4 and m[4] >= STRONG))
                        for m in group))  # held, or clearly picked: not an overtone's blip

    for g, previous in zip(groups[1:], groups):
        row, ptr = [], []
        for n in g:
            step = [cost[-1][j] + abs(n[2] - previous[j][2]) / 4 + (RESTRUCK if echo(previous[j], n, g) else 0)
                    for j in range(len(previous))]
            k = int(np.argmin(step))
            row.append(step[k] + own(n))
            ptr.append(k)
        cost.append(row)
        back.append(ptr)
    k = int(np.argmin(cost[-1]))
    line = [groups[-1][k]]
    for i in range(len(back) - 1, -1, -1):
        k = back[i][k]
        line.append(groups[i][k])
    return line[::-1]


def position(t, beats):
    """Time to beats (fractional), straight on past the first and last beat."""
    t = np.asarray(t, dtype=float)
    index = np.arange(len(beats))
    inside = np.interp(t, beats, index)
    before = (t - beats[0]) / (beats[1] - beats[0])
    after = len(beats) - 1 + (t - beats[-1]) / (beats[-1] - beats[-2])
    return np.where(t < beats[0], before, np.where(t > beats[-1], after, inside))


def time_at(place, beats):
    """Beats (fractional) to time; the inverse of `position`."""
    place = np.asarray(place, dtype=float)
    index = np.arange(len(beats))
    inside = np.interp(place, index, beats)
    before = beats[0] + place * (beats[1] - beats[0])
    after = beats[-1] + (place - len(beats) + 1) * (beats[-1] - beats[-2])
    return np.where(place < 0, before, np.where(place > len(beats) - 1, after, inside))


def follow(x, span=32):
    """Players drift against a beat grid where there are no drums to follow it (a free intro). `x`:
    note starts in 16ths. How far they sit off the 16ths (a circular mean over two bars, a bar at a
    time, changing smoothly) is taken out, so they quantise onto the 16ths they were played on."""
    if len(x) < 4:
        return x
    centres, phase = [], []
    for c in np.arange(math.floor(x.min()), x.max() + 16, 16):
        near = x[(x >= c - span / 2) & (x < c + span / 2)]
        if len(near) < 4:
            continue
        ph = np.angle(np.mean(np.exp(2j * np.pi * near))) / (2 * np.pi)
        if phase:
            ph += round(phase[-1] - ph)
        centres.append(c)
        phase.append(ph)
    if not centres:
        return x
    return x - np.interp(x, centres, phase)


def hand(a, b):
    """Moving from (string, fret) a to b. The hand spans four frets: moving within them is free,
    shifting beyond them costs per fret. Changing string costs a little. An open string costs
    extra in the middle of playing higher up the neck (it cannot be bent or slid into)."""
    (s1, f1), (s2, f2) = a, b
    shift = 0 if f1 == 0 or f2 == 0 else max(0, abs(f2 - f1) - 3)
    return shift + 0.3 * abs(s1 - s2) + (1.5 if f2 == 0 and f1 > 4 else 0)


NEAR, FAR = 0.03, 0.5  # per fret from home; and again per fret beyond four from it
# Bass players fret a note rather than play the open string above it (Sweet Child O' Mine's bass: the
# 5th fret on the A string, not the open D), but still use the open low E. Guitarists use open strings
# freely (Lapang Dada's lick ends on the open G). Against the official tab of Sweet Child O' Mine's bass,
# given its notes: 90% of strings and frets as printed, up from 69%.
OPEN_BASS = 0.3


def fingering(pitches, tuning, legato=None, frets=NECK["guitar"], home=None, open_cost=0.0):
    """A (string, fret) for each note, the easiest way through them all (Viterbi). `legato[i]`: note i
    follows note i-1 smoothly (a slide or hammer-on), so it stays on its string. Assumes each pitch
    is playable in `tuning` within `frets` (see `playable`).

    `home`: the fret a song is mostly played around (see `home_of`). Most phrases can be played in two
    places a string and five frets apart at much the same cost; without a home the lower one wins,
    where players mostly stay around their home position (Sweet Child O' Mine's solos at the 11th-16th
    frets, not the 6th-11th on thinner strings)."""
    if not pitches:
        return []
    options = [[(s, p - o) for s, o in enumerate(tuning) if 0 <= p - o <= frets] for p in pitches]
    legato = legato or [False] * len(pitches)

    homes = home if isinstance(home, (list, tuple, np.ndarray)) else [home] * len(pitches)

    def own(i, fret):
        if fret == 0:
            return open_cost
        if homes[i] is None:
            return 0.01 * fret
        return NEAR * abs(fret - homes[i]) + FAR * max(0, abs(fret - homes[i]) - 4)

    cost = [[own(0, f) for _, f in options[0]]]
    back = []
    for i in range(1, len(options)):
        row, ptr = [], []
        for here in options[i]:
            steps = [cost[-1][k] + hand(there, here) + (2.0 * abs(there[0] - here[0]) if legato[i] else 0)
                     for k, there in enumerate(options[i - 1])]
            k = int(np.argmin(steps))
            row.append(steps[k] + own(i, here[1]))
            ptr.append(k)
        cost.append(row)
        back.append(ptr)
    k = int(np.argmin(cost[-1]))
    path = [options[-1][k]]
    for i in range(len(back) - 1, -1, -1):
        k = back[i][k]
        path.append(options[i][k])
    return path[::-1]


HOME_SPAN = 16  # notes each side that set a note's home position


def home_of(places, span=None):
    """The fret a part is mostly played around: the median fret of a first fingering, open strings aside.
    With `span`, each note's own home, from the notes around it: a song moves between positions (a solo
    higher than the riff), and a stem may hold a rhythm part low on the neck beside a lead part higher up."""
    frets = np.array([f for _, f in places], dtype=float)
    if span is None:
        fretted = frets[frets > 0]
        return float(np.median(fretted)) if len(fretted) else None
    homes = []
    for i in range(len(frets)):
        near = frets[max(0, i - span):i + span + 1]
        near = near[near > 0]
        homes.append(float(np.median(near)) if len(near) else None)
    return homes


def placed(pitches, tuning, legato=None, frets=NECK["guitar"], open_cost=0.0):
    """Strings and frets in two passes: a plain fingering finds where each passage is played, the second
    stays near it. The plain fingering errs low (a string higher, five frets down), never high, so the
    whole part's home may raise a passage's but not lower it: a riff keeps a solo up the neck, and a
    rhythm part low on the neck in the same stem does not pull the riff down. Against Ultimate Guitar's
    official Sweet Child O' Mine tab, given its notes, the same string and fret for 84% of them, up from
    61%; Lapang Dada's opening stayed at 98%."""
    first = fingering(pitches, tuning, legato, frets, None, open_cost)
    whole = home_of(first)
    if whole is None:
        return first
    homes = [None if h is None else max(h, whole) for h in home_of(first, HOME_SPAN)]
    return fingering(pitches, tuning, legato, frets, homes, open_cost)


def playable(pitch, tuning, bass=False):
    """Whether a note fits the neck. Above it is mostly an overtone; left in, one such note drags the
    hand up to frets the instrument has not got, and the notes around it with it (A23 for G13).
    A cost for high frets instead did not help: parts such as Sweet Child O' Mine's intro really
    are played at the 12th-15th frets."""
    return tuning[0] <= pitch <= tuning[-1] + NECK["bass" if bass else "guitar"]


def overtone(note, tuning):
    """On bass: a weak or short note two octaves or more above the low string (the open string's
    strongest overtone, and above). Against the official tab of Sweet Child O' Mine's bass: 409 of the
    587 heard notes not in it (overtones, the guitar leaking into the stem), and 4 of the 629 that are."""
    start, end, pitch, strength = note[:4]
    return pitch >= tuning[0] + 24 and (strength < 0.5 or end - start < 0.15)


def grid_for(beats, seconds):
    """The song's beats, or 120 BPM when it has too few."""
    beats = np.asarray(beats, dtype=float)
    return beats if len(beats) >= 2 else np.arange(0.0, max(seconds, 1.0) + 0.5, 0.5)


def transcribe(model, stereo, rate, beats, tuning, bass=False, step=None):
    """Tab notes [{"t", "string", "fret"}] for a stem, `stereo` (2, n). Each `t` is the time of the
    16th the note was quantised to, so the notes follow the grid if the beats are fixed later."""
    mono = np.asarray(stereo, dtype=np.float32).mean(0)
    note, onset = model.activations(mono, rate, step)
    low_hz, high_hz = (30.0, 400.0) if bass else (75.0, 1400.0)
    heard = [n for n in decode(note, onset, low_hz, high_hz) if playable(n[2], tuning, bass)]
    if bass:
        heard = [n for n in heard if not overtone(n, tuning)]
    line = melody(heard, 0 if bass else tuning[0] + 12)
    if not line:
        return []
    beats = grid_for(beats, len(mono) / rate)
    x = follow(position([n[0] for n in line], beats) * 4)
    kept = []  # one note per 16th: the one closest to the note before
    for slot, n in zip(np.round(x).astype(int), line):
        if kept and kept[-1][0] == slot:
            before = kept[-2][1][2] if len(kept) > 1 else n[2]
            if abs(n[2] - before) < abs(kept[-1][1][2] - before):
                kept[-1] = (slot, n)
            continue
        kept.append((slot, n))
    legato = [False] + [b[0] - a[1] < 0.05 and abs(b[2] - a[2]) <= 2 for (_, a), (_, b) in zip(kept, kept[1:])]
    places = placed([n[2] for _, n in kept], tuning, legato, NECK["bass" if bass else "guitar"], OPEN_BASS if bass else 0.0)
    times = time_at(np.array([slot for slot, _ in kept]) / 4, beats)
    return [{"t": round(float(t), 4), "string": int(s), "fret": int(f)} for t, (s, f) in zip(times, places) if t >= 0]


def retune(notes, old, new):
    """The same notes, fingered again for another tuning; notes it cannot reach are left out."""
    pitches = [old[n["string"]] + n["fret"] for n in notes]
    bass = len(new) == 4
    keep = [i for i, p in enumerate(pitches) if playable(p, new, bass)]
    places = placed([pitches[i] for i in keep], new, None, NECK["bass" if bass else "guitar"], OPEN_BASS if bass else 0.0)
    return [{"t": notes[i]["t"], "string": s, "fret": f} for i, (s, f) in zip(keep, places)]


def check(tab, strings):
    """A tab from the app, made safe to save: (tuning name, notes), or ValueError."""
    if not isinstance(tab, dict):
        raise ValueError("a tab is an object")
    name = tab.get("tuning_name")
    if name not in TUNINGS or len(TUNINGS[name]) != strings:
        raise ValueError("unknown tuning")
    notes, seen = [], set()
    raw = tab.get("notes")
    if not isinstance(raw, list) or len(raw) > 50000:
        raise ValueError("notes are a list")
    for n in raw:
        t, s, f = float(n["t"]), int(n["string"]), int(n["fret"])
        if not (math.isfinite(t) and 0 <= t < 3600 and 0 <= s < strings and 0 <= f <= FRETS):
            raise ValueError("a note is off the neck")
        if (round(t, 3), s) not in seen:  # one note per string at a time
            seen.add((round(t, 3), s))
            notes.append({"t": round(t, 4), "string": s, "fret": f})
    return name, sorted(notes, key=lambda n: (n["t"], n["string"]))
