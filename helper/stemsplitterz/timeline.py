"""Rules for editing beats, chords and cues, and for how they are shown.

Edits never change the given timeline; they return a new one.
"""
import bisect

from .chords import QUALITIES, uses_flats

SHARP = ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B"]
FLAT = ["C", "D♭", "D", "E♭", "E", "F", "G♭", "G", "A♭", "A", "B♭", "B"]
EDGE = 0.01  # sections begin just before their first hit; engine.c agrees

# Guitar shapes, low E to high E; -1 is not played.
OPEN = {(0, ""): (-1, 3, 2, 0, 1, 0), (2, ""): (-1, -1, 0, 2, 3, 2), (7, ""): (3, 2, 0, 0, 0, 3),
        (2, "m"): (-1, -1, 0, 2, 3, 1), (0, "7"): (-1, 3, 2, 3, 1, 0), (2, "7"): (-1, -1, 0, 2, 1, 2),
        (7, "7"): (3, 2, 0, 0, 0, 1), (11, "7"): (-1, 2, 1, 2, 0, 2), (0, "maj7"): (-1, 3, 2, 0, 0, 0),
        (2, "maj7"): (-1, -1, 0, 2, 2, 2), (7, "maj7"): (3, 2, 0, 0, 0, 2), (5, "maj7"): (-1, -1, 3, 2, 1, 0),
        (2, "m7"): (-1, -1, 0, 2, 1, 1), (2, "sus4"): (-1, -1, 0, 2, 3, 3), (7, "sus4"): (3, 3, 0, 0, 1, 3)}
ON_E = {"": (0, 2, 2, 1, 0, 0), "m": (0, 2, 2, 0, 0, 0), "7": (0, 2, 0, 1, 0, 0), "maj7": (0, -1, 1, 1, 0, -1),
        "m7": (0, 2, 0, 0, 0, 0), "sus4": (0, 2, 2, 2, 0, 0), "5": (0, 2, 2, -1, -1, -1), "dim": (0, 1, 2, 0, -1, -1)}
ON_A = {"": (-1, 0, 2, 2, 2, 0), "m": (-1, 0, 2, 2, 1, 0), "7": (-1, 0, 2, 0, 2, 0), "maj7": (-1, 0, 2, 1, 2, 0),
        "m7": (-1, 0, 2, 0, 1, 0), "sus4": (-1, 0, 2, 2, 3, 0), "5": (-1, 0, 2, 2, -1, -1), "dim": (-1, 0, 1, 2, 1, -1)}


STEPS = {"major": (0, 2, 4, 5, 7, 9, 11), "minor": (0, 2, 3, 5, 7, 8, 10)}
PENTATONIC = {"major": (0, 2, 4, 7, 9), "minor": (0, 3, 5, 7, 10)}


def scale(home, letters):
    """What a player wants to know about the key: its notes and pentatonic, the relative key (the same notes),
    and where its root lies on a guitar or bass in standard tuning: the fret on the low E and A strings, and the
    fret the minor pentatonic's first box starts at (the relative minor's root on the low E string)."""
    root, mode = home["root"], home["mode"]
    relative = {"root": (root + 9) % 12, "mode": "minor"} if mode == "major" else {"root": (root + 3) % 12, "mode": "major"}
    minor_root = root if mode == "minor" else relative["root"]
    return {"root": root, "mode": mode, "notes": [letters[(root + s) % 12] for s in STEPS[mode]],
            "pentatonic": [letters[(root + s) % 12] for s in PENTATONIC[mode]],
            "relative": letters[relative["root"]], "relative_mode": relative["mode"],
            "low_e": (root - 4) % 12, "a_string": (root - 9) % 12, "box": (minor_root - 4) % 12}


def guitar_shape(root, kind):
    if (root, kind) in OPEN:
        return list(OPEN[root, kind])
    on_e, on_a = (root - 4) % 12, (root - 9) % 12
    fret = min(on_e, on_a)
    return [f if f < 0 else f + fret for f in (ON_E if on_e <= on_a else ON_A)[kind]]


def nearest_beat(beats, t):
    i = bisect.bisect_left(beats, t)
    return i - 1 if i and (i == len(beats) or t - beats[i - 1] < beats[i] - t) else i


def tempo(beats):
    gaps = sorted(b - a for a, b in zip(beats, beats[1:]))
    middle = gaps[len(gaps) // 4: -(-len(gaps) * 3 // 4)]
    return 60 * len(middle) / sum(middle) if middle else 0


def _at(chords, t):
    return bisect.bisect_right([c["t"] for c in chords], t + EDGE + 0.002) - 1


def _merged(chords, keep=None):
    """Joins neighbours with the same name, except the one just added."""
    out = []
    for c in chords:
        if not out or c is keep or (c["root"], c["kind"]) != (out[-1]["root"], out[-1]["kind"]):
            out.append(c)
    return out


SAME_SECTION = 0.15  # tempo marks this close to each other are one section, for ½ and 2× here


def section(line, at):
    """The beats (indices a to b - 1, whole bars) of the section around `at`. Between the cues around it,
    when there are cues: a fast part found in half time has the same tempo as the march before it, and
    only the cues tell them apart. Without cues, its tempo marks within 15% of each other."""
    beats, first, per_bar = line["beats"], line["downbeat"], line["per_bar"]
    cues = sorted(c["t"] for c in line.get("cues", []))
    if cues and beats:
        start = max([c for c in cues if c <= at + EDGE] or [0.0])
        end = min([c for c in cues if c > at + EDGE] or [beats[-1] + 1])

        def bar_at(t):  # the bar line nearest a time
            i = nearest_beat(beats, t)
            return max(0, min(len(beats), first + round((i - first) / per_bar) * per_bar))
        a, b = bar_at(start), bar_at(end) if end <= beats[-1] else len(beats)
        if b > a:
            return a, b
    marks = tempo_marks(beats, first, per_bar)
    if not marks:
        return 0, len(beats)
    here = max([i for i, m in enumerate(marks) if m["t"] <= at + EDGE] or [0])
    near = lambda i: abs(marks[i]["bpm"] / marks[here]["bpm"] - 1) <= SAME_SECTION
    lo, hi = here, here
    while lo > 0 and near(lo - 1):
        lo -= 1
    while hi + 1 < len(marks) and near(hi + 1):
        hi += 1
    a = 0 if lo == 0 else first + (marks[lo]["bar"] - 1) * per_bar
    b = len(beats) if hi + 1 == len(marks) else first + (marks[hi + 1]["bar"] - 1) * per_bar
    return a, b


def set_tempo(line, from_bar, to_bar, bpm=None):
    """Bars from_bar to to_bar (as the ruler numbers them) at one even tempo, by hand. Where that stretch
    starts stays where it is, and so does where the next bar starts: the bars after it keep their place on
    the music (their numbers move by as many bars as the stretch gains or loses). So the stretch holds a
    whole number of bars, as many as come nearest `bpm`
    (exactly `bpm` if it is right for the music); without `bpm`, as many as it has, evened out. Running to
    the end of the song, nothing after it holds it back: exactly `bpm` from its start."""
    beats, first, per_bar = line["beats"], line["downbeat"], line["per_bar"]
    if bpm is not None and not 20 <= float(bpm) <= 400:
        raise ValueError("tempo out of range")
    a = first + (min(from_bar, to_bar) - 1) * per_bar
    b = first + max(from_bar, to_bar) * per_bar
    if a < 0 or a >= len(beats) - 1:
        raise ValueError("no such bar")
    start = beats[a]
    if b < len(beats):
        span = beats[b] - start
        bars = (b - a) // per_bar if bpm is None else max(1, round(span * float(bpm) / 60 / per_bar))
        new = [round(start + span * k / (bars * per_bar), 4) for k in range(bars * per_bar)]
        return {**line, "beats": beats[:a] + new + beats[b:]}
    pace = 60 / float(bpm) if bpm is not None else (beats[-1] - start) / (len(beats) - 1 - a)
    count = int((beats[-1] - start) / pace + 0.5)
    return {**line, "beats": beats[:a] + [round(start + pace * k, 4) for k in range(count + 1)]}


def edit(line, action, at=0.0, **given):
    beats, chords, cues = line["beats"], line["chords"], line["cues"]
    if action in ("half_here", "double_here") and len(beats) > 8:
        # Only this section counted in half or double time (a slow intro counted in eighths, a fast part in
        # half time); the bars after it stay where they are, as a whole number of bars comes in or goes.
        a, b = section(line, at)
        per_bar = line["per_bar"]
        if action == "double_here":
            after = beats[a + 1:b + 1] + ([2 * beats[-1] - beats[-2]] if b == len(beats) else [])
            new = [x for p, q in zip(beats[a:b], after) for x in (p, round((p + q) / 2, 4))]
        else:
            if (b - a) // per_bar % 2 and b + per_bar <= len(beats):  # an odd number of bars: take one more
                b += per_bar
            new = beats[a:b:2]
        return {**line, "beats": beats[:a] + new + beats[b:]}
    if action == "set_tempo" and len(beats) > 2:
        return set_tempo(line, int(given["from_bar"]), int(given["to_bar"]), given.get("bpm"))
    if action == "half" and len(beats) > 8:
        odd = line["downbeat"] % 2
        return {**line, "beats": beats[odd::2], "downbeat": line["downbeat"] // 2}
    if action == "double" and beats:
        both = [x for a, b in zip(beats, beats[1:]) for x in (a, round((a + b) / 2, 4))] + beats[-1:]
        return {**line, "beats": both, "downbeat": line["downbeat"] * 2 % line["per_bar"]}
    if action == "beat_one" and beats:
        # Beat 1 lands exactly here: the nearest beat becomes 1, and the whole grid moves by
        # however far that beat is from here. Otherwise a spot a few milliseconds from the
        # current beat 1 would pick that same beat again, and nothing would change.
        i = min(nearest_beat(beats, at + EDGE), len(beats) - 1)
        shift = at + EDGE - beats[i]
        if abs(shift) < 0.002:
            return {**line, "downbeat": i % line["per_bar"]}
        moved = [round(b + shift, 4) for b in beats]
        gone = sum(b < 0 for b in moved)  # past the start of the song
        return {**line, "beats": moved[gone:], "downbeat": (i - gone) % line["per_bar"]}
    if action == "set_key":
        # As shown, in the key being practised; kept in the song's own.
        mode = given["mode"]
        if mode not in STEPS:
            raise ValueError("unknown mode")
        return {**line, "key": {"root": (int(given["root"]) - int(given.get("key", 0))) % 12, "mode": mode}}
    if action == "meter":
        n = min(max(int(given["per_bar"]), 2), 7)
        return {**line, "per_bar": n, "downbeat": line["downbeat"] % n}

    if action == "add_cue":
        t = at + EDGE
        if beats and abs(beats[min(nearest_beat(beats, t), len(beats) - 1)] - t) < 1:
            t = beats[min(nearest_beat(beats, t), len(beats) - 1)]
        if any(abs(c["t"] - t) < 0.05 for c in cues):
            return line
        word, used, n = given.get("word", "Section"), {c["name"] for c in cues}, 1
        while f"{word} {n}" in used:
            n += 1
        return {**line, "cues": sorted([*cues, {"t": round(t, 4), "name": f"{word} {n}"}], key=lambda c: c["t"])}
    if action == "rename_cue":
        name = str(given["name"]).strip()[:60]
        return {**line, "cues": [{**c, "name": name or c["name"]} if i == given["index"] else c
                                 for i, c in enumerate(cues)]}
    if action == "remove_cue":
        return {**line, "cues": [c for i, c in enumerate(cues) if i != given["index"]]}
    if action == "move_cue":
        # Exactly where asked, unlike add_cue; name and recorded voice go along.
        i, t = int(given["index"]), max(0.0, float(given["t"]))
        others = [c for k, c in enumerate(cues) if k != i]
        if not 0 <= i < len(cues) or any(abs(c["t"] - t) < 0.05 for c in others):
            return line
        return {**line, "cues": sorted([*others, {**cues[i], "t": round(t, 4)}], key=lambda c: c["t"])}

    if action in ("set_chord", "new_chord", "remove_chord"):
        i, shift = max(_at(chords, at), 0), int(given.get("key", 0))
        if action == "set_chord":
            root, kind = given["root"], given["kind"]
            if kind not in QUALITIES:
                raise ValueError("unknown chord")
            new = {"t": chords[i]["t"] if chords else 0.0, "root": None if root is None else (root - shift) % 12,
                   "kind": "" if root is None else kind}
            return {**line, "chords": _merged([*chords[:i], new, *chords[i + 1:]])}
        if action == "remove_chord":
            return {**line, "chords": _merged([c for k, c in enumerate(chords) if k != i])} if i > 0 else line
        t = at
        if beats and abs(beats[min(nearest_beat(beats, at + EDGE), len(beats) - 1)] - at) < 1:
            t = beats[min(nearest_beat(beats, at + EDGE), len(beats) - 1)]
        if any(abs(c["t"] - t) < 0.05 for c in chords):
            return line
        old = chords[_at(chords, t)] if _at(chords, t) >= 0 else {"root": None, "kind": ""}
        new = {**old, "t": round(t, 4)}
        return {**line, "chords": _merged(sorted([*chords, new], key=lambda c: c["t"]), keep=new)}
    if action in ("half", "double", "beat_one"):
        return line
    raise ValueError("unknown edit")


def tempo_marks(beats, first, per_bar, cost=6.0):
    """Where the tempo changes, as a transcriber marks it: [{"bar", "t", "bpm"}], the first bar always.
    The bars' tempos are cut into stretches of steady tempo, each shown at its average to the nearest
    BPM: the split with the least squared difference from the bars, plus `cost` for each stretch, so a
    band's ordinary push and pull is not a change, a step of a BPM held for some bars is, and a slowdown
    at the end gets a stretch per bar; a band speeding up all through (September) shows a step every few
    BPM. Against Songsterr's tempo map of Sweet Child O' Mine: half a BPM off on average, and the changes
    within a few bars of its."""
    starts = beats[first::per_bar]
    if len(starts) < 3:
        return []
    each = [60 * per_bar / (b - a) for a, b in zip(starts, starts[1:])]
    n = len(each)
    total, squares = [0.0], [0.0]
    for x in each:
        total.append(total[-1] + x)
        squares.append(squares[-1] + x * x)

    def spread(i, j):  # squared difference from their average, bars i to j - 1
        s = total[j] - total[i]
        return squares[j] - squares[i] - s * s / (j - i)

    best, back = [0.0] + [float("inf")] * n, [0] * (n + 1)
    for j in range(1, n + 1):
        for i in range(max(0, j - 256), j):
            value = best[i] + spread(i, j) + cost
            if value < best[j]:
                best[j], back[j] = value, i
    stretches, j = [], n
    while j > 0:
        stretches.append((back[j], j))
        j = back[j]
    marks = []
    for i, j in reversed(stretches):
        bpm = round((total[j] - total[i]) / (j - i))
        if not marks or marks[-1]["bpm"] != bpm:
            marks.append({"bar": i + 1, "t": starts[i], "bpm": bpm})
    return marks


def view(line, key=0):
    """Everything the window draws, with names in the chosen key."""
    home = line["key"]
    if home:
        home = {"root": (home["root"] + key) % 12, "mode": home["mode"]}
    letters = FLAT if uses_flats(home) else SHARP
    beats, per_bar, first = line["beats"], line["per_bar"], line["downbeat"]

    chords = []
    for c in line["chords"]:
        root = None if c["root"] is None else (c["root"] + key) % 12
        chords.append({"t": c["t"], "root": root, "kind": c["kind"],
                       "name": "–" if root is None else letters[root] + c["kind"],
                       "frets": [] if root is None else guitar_shape(root, c["kind"])})
    starts = {}
    for i, c in enumerate(chords):
        if beats:
            starts[min(nearest_beat(beats, c["t"]), len(beats) - 1)] = i
    cells = []
    for i in range(first, len(beats)):
        here = starts.get(i)
        if here is None and (i - first) % per_bar == 0:
            here = _at(chords, beats[i] + 0.02)
            cells.append({"name": chords[here]["name"] if here >= 0 else "", "fresh": False})
        else:
            cells.append({"name": chords[here]["name"] if here is not None else "", "fresh": here is not None})
    return {"beats": beats, "downbeat": first, "per_bar": per_bar, "sure": line["sure"],
            "bpm": round(tempo(beats), 1), "tempos": tempo_marks(beats, first, per_bar),
            "cues": line["cues"], "chords": chords, "cells": cells,
            "letters": letters, "key_letter": letters[home["root"]] if home else "",
            "key_mode": home["mode"] if home else "", "scale": scale(home, letters) if home else None}
