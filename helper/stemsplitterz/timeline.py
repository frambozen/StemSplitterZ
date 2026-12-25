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


def edit(line, action, at=0.0, **given):
    beats, chords, cues = line["beats"], line["chords"], line["cues"]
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
            "bpm": round(tempo(beats), 1), "cues": line["cues"], "chords": chords, "cells": cells,
            "letters": letters, "key_letter": letters[home["root"]] if home else "",
            "key_mode": home["mode"] if home else ""}
