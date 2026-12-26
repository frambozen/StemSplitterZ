"""Find the beats of a song from its drum and bass stems.

1. Onset curve: how suddenly the sound gets louder, 100 times a second. Drum
   hits and bass notes are sharp spikes. Each second, drums and bass count by
   how clearly they repeat: both when they agree, the clearer one when not.
   Where neither repeats clearly, the grid keeps the song's tempo. Only a song
   with no clear drums or bass anywhere falls back on the other stems.
2. Local tempo: the delay at which the curve best matches a shifted copy of
   itself, followed through the song so the tempo may drift. A first pass finds
   the song's tempo; the second stays near it, so a drum pattern that changes
   cannot pull the grid to another tempo.
3. Beats: the chain of moments that lands on the strongest spikes while keeping
   close to the local tempo (dynamic programming, after Ellis 2007), then each
   beat is evened out against its neighbours so single hits cannot rush or drag.
4. Bar line: the beat phase with most kick, bass and chord changes.
5. Where neither drums nor bass are clear (a guitar intro), the beats follow the other instruments,
   which may play freely there, ahead of the song's tempo and behind it.
"""
import numpy as np

RATE = 44100
HOP = 441
FPS = RATE / HOP
WINDOW = 1024
SLOWEST, FASTEST = 45, 230
CLEAR = 0.22  # _clarity above this is a beat; noise stays below 0.2
SURE_BEAT = 1.15  # kicks this much stronger on the beats than halfway between: the beat is not in doubt


def _bands():
    freqs = np.fft.rfftfreq(WINDOW, 1 / RATE)
    mel = np.linspace(0, 2595 * np.log10(1 + 16000 / 700), 34)
    edges = 700 * (10 ** (mel / 2595) - 1)
    low, mid, high = edges[:-2, None], edges[1:-1, None], edges[2:, None]
    return np.maximum(0, np.minimum((freqs - low) / (mid - low),
                                    (high - freqs) / (high - mid))).astype(np.float32)


def _spectrum(mono):
    """Band energies, one row per 10 ms, frames centred on their time."""
    frames = len(mono) // HOP + 1
    padded = np.pad(mono, (WINDOW // 2, WINDOW))
    window, bands = np.hanning(WINDOW).astype(np.float32), _bands()
    out = np.empty((frames, len(bands)), np.float32)
    for start in range(0, frames, 4096):
        index = np.arange(start, min(start + 4096, frames))[:, None] * HOP + np.arange(WINDOW)
        out[start:start + 4096] = np.abs(np.fft.rfft(padded[index] * window)) @ bands.T
    return out


def _flux(spectrum, reference):
    level = np.log1p(30 * spectrum / reference)
    rise = np.maximum(0, np.diff(level, axis=0, prepend=level[:1]))
    return rise


def _onsets(flux):
    curve = flux.sum(1)
    return np.maximum(0, curve - np.convolve(curve, np.ones(41) / 41, "same"))


def _clarity(curve):
    """How clearly the curve repeats at some beat length, for every frame, 0 to 1."""
    size, step = int(10 * FPS), int(FPS)
    padded = np.pad(curve, (size // 2, size))
    lags = np.arange(int(60 * FPS / FASTEST), int(60 * FPS / SLOWEST) + 1)
    peaks, energies = [], []
    for start in range(0, len(curve), step):
        piece = padded[start:start + size]
        piece = piece - piece.mean()
        n = 2 * size
        match = np.fft.irfft(np.abs(np.fft.rfft(piece, n)) ** 2, n)
        peaks.append(max(0.0, match[lags].max()))
        energies.append(match[0])
    energies = np.array(energies)
    # Near-silence repeats by chance; it must not look clear.
    clear = np.array(peaks) / (energies + 0.1 * np.percentile(energies, 90) + 1e-12)
    return np.interp(np.arange(len(curve)), np.arange(len(clear)) * step, clear)


def _local_period(curve, hint):
    """Beat length in frames, for every frame, and the song's own beat length."""
    size, step = int(10 * FPS), int(FPS)
    padded = np.pad(curve, (size // 2, size))
    lags = np.arange(int(60 * FPS / FASTEST), int(60 * FPS / SLOWEST) + 1)
    raw = []
    for start in range(0, len(curve), step):
        piece = padded[start:start + size]
        piece = piece - piece.mean()
        n = 2 * size
        match = np.fft.irfft(np.abs(np.fft.rfft(piece, n)) ** 2, n)[:4 * lags[-1] + 2]
        match = np.maximum(match, 0)
        wide = np.maximum(match, np.maximum(np.roll(match, 1), np.roll(match, -1)))
        # A beat splits into halves; a grouping of three subdivisions does not.
        half = np.interp(lags / 2, np.arange(len(wide)), wide)
        raw.append(match[lags] + 0.5 * wide[2 * lags] + 0.35 * wide[4 * lags] + half)
    raw = np.array(raw)
    # Drifting is cheap; flipping to double or half time mid-song is not.
    change = np.abs(np.log(lags[:, None] / lags[None]))
    jump = 5 * change + np.where(change > 0.2, 15, 0)

    def follow(centre, width):
        prior = np.exp(-0.5 * (np.log2(60 * FPS / lags / centre) / width) ** 2)
        scores = raw * prior
        scores /= scores.max() + 1e-9  # loud, rhythmic passages lead; silence follows
        best, back = scores[0], []
        for row in scores[1:]:
            options = best[:, None] - jump
            back.append(options.argmax(0))
            best = options.max(0) + row
        path = [int(best.argmax())]
        for pointers in reversed(back):
            path.append(int(pointers[path[-1]]))
        path = np.array(path[::-1])
        return lags[path], scores[np.arange(len(path)), path]

    if hint:
        steady = 60 * FPS / hint
    else:
        # A listener's sense of the beat favours about 115 per minute. Small
        # steps can still walk the path to another tempo, so take the tempo of
        # its strongest seconds and follow the song again near that one.
        found, weight = follow(115, 0.75)
        order = np.argsort(found)
        middle = np.searchsorted(np.cumsum(weight[order]), weight.sum() / 2)
        steady = float(found[order][min(middle, len(found) - 1)])
    periods = follow(60 * FPS / steady, 0.12)[0].astype(float)
    return np.interp(np.arange(len(curve)), np.arange(len(periods)) * step, periods), steady


def _chain(curve, period):
    pulse = np.exp(-0.5 * (np.arange(-4, 5) / 1.5) ** 2)
    local = np.convolve(curve / (curve.std() + 1e-9), pulse, "same")
    score, back = local.copy(), np.full(len(curve), -1)
    for t in range(len(curve)):
        p = period[t]
        first, last = t - int(1.6 * p), t - int(0.6 * p)
        if last <= 0:
            continue
        first = max(first, 0)
        gaps = t - np.arange(first, last)
        options = score[first:last] - 160 * np.log(gaps / p) ** 2
        k = int(options.argmax())
        if options[k] > 0:
            score[t] = local[t] + options[k]
            back[t] = first + k
    tail = max(0, len(curve) - int(1.6 * period[-1]))
    t = tail + int(score[tail:].argmax())
    chain = []
    while t >= 0:
        chain.append(t)
        t = back[t]
    return np.array(chain[::-1])


def _sharpen(times, mono):
    """Move each beat onto the start of its drum hit, to about a millisecond."""
    hop = 44
    n = len(mono) // hop
    energy = np.sqrt(np.square(mono[:n * hop]).reshape(n, hop).mean(1))
    energy = np.convolve(energy, np.ones(5) / 5, "same")
    rise = np.maximum(0, energy[4:] - energy[:-4])
    floor = 0.15 * np.percentile(rise, 99) if n > 100 else 1
    reach = int(0.045 * RATE / hop)
    moves = np.full(len(times), np.nan)
    for i, time in enumerate(times):
        middle = int(time * RATE / hop) - 2
        piece = rise[max(0, middle - reach):middle + reach]
        if len(piece) and piece.max() > floor:
            peak = max(0, middle - reach) + int(piece.argmax()) + 2
            moves[i] = peak * hop / RATE - time
    if np.isnan(moves).all():
        return times
    usual = np.nanmedian(moves)
    smooth = [np.nanmedian(moves[max(0, i - 2):i + 3])
              if not np.isnan(moves[max(0, i - 2):i + 3]).all() else usual
              for i in range(len(times))]
    return times + np.array(smooth)


def _even(times, reach=4):
    """Put each beat on the straight line through its neighbours."""
    index, out = np.arange(len(times)), times.copy()
    for i in range(len(times)):
        a, b = max(0, i - reach), min(len(times), i + reach + 1)
        slope, offset = np.polyfit(index[a:b], times[a:b], 1)
        out[i] = slope * i + offset
    return out


def _sureness(kicks, times):
    """How much stronger the kick drum is on these beats than halfway between them;
    1 where there is none. The kick marks the beat in nearly every style, while a
    hi-hat (open on every "and" in disco and synthwave) or a bass line often leans
    on the half beat, so neither gets a say."""
    if len(times) < 3:
        return 1.0

    def at(moments):
        return np.mean([kicks[max(0, int(t * FPS) - 3):int(t * FPS) + 4].max(initial=0) for t in moments])

    on, off = at(times), at(times[:-1] + np.diff(times) / 2)
    return 1.0 if on + off < 0.05 else on / (off + 1e-9)


def _slips(times, span=16):
    """Beats where the chain drifts about half a beat within `span` beats and then keeps
    the tempo it had: a slip from one half of even eighths to the other. A real change
    of tempo keeps its new tempo afterwards, so it is not marked."""
    slipping = np.zeros(len(times), bool)
    for i in range(span, len(times) - 2 * span):
        # Averages, not medians: the beats sit on 10 ms frames, and a median gap snaps to them.
        before = (times[i] - times[i - span]) / span
        after = (times[i + 2 * span] - times[i + span]) / span
        pace = (before + after) / 2
        shift = abs(times[i + span] - times[i] - span * pace) / pace
        if 0.4 <= shift <= 0.6 and abs(after - before) < 0.01 * pace:
            slipping[i:i + span + 1] = True
    return slipping


def _bridge(times, clear, kicks, place=lambda beats: beats):
    """One beat through the song, from the stretches where the beat is clear, as far
    as the first and last of them.

    Even eighths in a bass line fit the beat and the half beat alike, so two such
    stretches can each settle on a different one, and filling the gap between them
    would then slide the click by half a beat. So, starting from the surest stretch,
    a neighbour that sits half a beat off and is unsure of its own beat moves by half
    a beat. Only then does `place` move each stretch's beats onto their hits, so a moved
    stretch lands on the kick. Gaps between stretches are filled with whole beats, evenly,
    so nothing in them can pull a click aside."""
    known = np.flatnonzero(clear)
    if len(known) < 4:
        return place(times)
    runs = [times[r] for r in np.split(known, np.flatnonzero(np.diff(known) > 1) + 1)]
    fallback = (times[-1] - times[0]) / max(1, len(times) - 1)

    def steady(run, end):
        """(beat length, where the beat falls) of the line through up to 48 beats at `end` of a stretch.
        A line, not the last beat alone, which may already be drifting; and not the median of beat
        gaps, which snaps to the 10 ms frames the beats were found on."""
        part = run[-48:] if end else run[:48]
        if len(part) < 2:
            return fallback, part[-1] if end else part[0]
        slope, offset = np.polyfit(np.arange(len(part)), part, 1)
        return slope, offset + slope * (len(part) - 1 if end else 0)

    def offbeat(early, late):
        """How far, in beats, the later stretch sits from whole beats after the earlier one, and
        the beat length across the gap."""
        (pa, ea), (pb, sb) = steady(early, True), steady(late, False)
        pace = (pa + pb) / 2
        beats = (sb - ea) / pace
        return beats - round(beats), pace

    sure = [_sureness(kicks, r) for r in runs]
    # A stretch whose kicks fall halfway between its beats is half a beat out on its own evidence.
    for i, run in enumerate(runs):
        if len(run) >= 8 and sure[i] < 1 / SURE_BEAT:
            runs[i] = run + steady(run, False)[0] / 2
            sure[i] = _sureness(kicks, runs[i])
    first = max(range(len(runs)), key=lambda i: (len(runs[i]) >= 8, sure[i]))
    for i in [*range(first + 1, len(runs)), *range(first - 1, -1, -1)]:
        later = i > first
        off, pace = offbeat(runs[i - 1], runs[i]) if later else offbeat(runs[i], runs[i + 1])
        if abs(off) > 0.25 and sure[i] < SURE_BEAT:
            half = pace / 2 if off > 0 else -pace / 2
            runs[i] = runs[i] - half if later else runs[i] + half
    runs = [place(run) for run in runs]
    out = [runs[0]]
    for run in runs[1:]:
        last = out[-1][-1]
        pace = offbeat(out[-1], run)[1]
        run = run[run > last + 0.5 * pace]  # a moved stretch must not run into the one before
        if not len(run):
            continue
        whole = max(1, round((run[0] - last) / pace))
        out += [np.linspace(last, run[0], whole + 1)[1:-1], run]
    return np.concatenate(out)


def _follow(beats, curve, unclear, reach=4, taper=4):
    """Where neither drums nor bass are clear (`unclear`, per beat), the grid carries on at the song's
    tempo; a band playing freely there (a guitar intro) drifts ahead and behind it. Each such beat moves
    by how far the other instruments' attacks sit off the eighth notes, `reach` beats either way (a
    circular mean, so notes on the beat and on the "and" both count), easing back to nothing over `taper`
    beats where the drums or bass take over."""
    if not unclear.any() or len(beats) < 8:
        return beats
    peaks = np.flatnonzero((curve[1:-1] > curve[:-2]) & (curve[1:-1] >= curve[2:])) + 1
    if not len(peaks):
        return beats
    strong = peaks[curve[peaks] > 0.3 * np.percentile(curve[peaks], 95)]
    if len(strong) < 8:
        return beats
    index = np.arange(len(beats))
    place = np.interp(strong / FPS, beats, index)  # each attack, in beats
    weight = curve[strong]
    offset = np.zeros(len(beats))
    for i in np.flatnonzero(unclear):
        near = np.abs(place - i) <= reach
        if near.sum() < 4:
            continue
        phase = np.angle(np.sum(weight[near] * np.exp(4j * np.pi * place[near]))) / (4 * np.pi)
        offset[i] = phase  # in beats, within a quarter of a beat either way
    smooth = np.array([np.median(offset[max(0, i - 2):i + 3]) for i in index])
    # ease out towards beats the drums or bass decide
    distance = np.full(len(beats), float(taper))
    clear_at = np.flatnonzero(~unclear)
    if len(clear_at):
        distance = np.minimum(taper, np.abs(index[:, None] - clear_at[None, :]).min(1))
    smooth *= np.clip(distance / taper, 0, 1) * unclear
    pace = np.gradient(beats)
    moved = beats + smooth * pace
    return moved if np.all(np.diff(moved) > 0) else beats


def _chords(mono, beats):
    """How much the harmony changes at each beat."""
    chroma = []
    for a, b in zip(beats, np.append(beats[1:], beats[-1] + 0.5)):
        piece = mono[max(0, int(a * RATE)):int(b * RATE)]
        if len(piece) < 2048:
            chroma.append(np.zeros(12))
            continue
        size = np.abs(np.fft.rfft(piece * np.hanning(len(piece)), 32768 if len(piece) < 32768 else None))
        freqs = np.arange(len(size)) * RATE / (2 * (len(size) - 1))
        use = (freqs > 60) & (freqs < 2000)
        note = np.round(12 * np.log2(freqs[use] / 440)).astype(int) % 12
        row = np.bincount(note, size[use], 12)
        chroma.append(row / (np.linalg.norm(row) + 1e-9))
    chroma = np.array(chroma)
    return 1 - (chroma * np.roll(chroma, 1, axis=0)).sum(1)


def _bar_line(beats, per_bar, kick, bass, rest):
    def at_beats(curve):
        return np.array([curve[max(0, int(b * FPS) - 3):int(b * FPS) + 5].max(initial=0)
                         for b in beats])

    def standard(x):
        return (x - x.mean()) / (x.std() + 1e-9)

    score = standard(at_beats(kick)) + standard(at_beats(bass))
    change = _chords(rest, beats)
    if change.std() > 0.01:
        score = score + 1.5 * standard(change)
    return int(np.argmax([score[p::per_bar].mean() for p in range(per_bar)]))


def detect(stems, bpm=None, per_bar=4):
    """`stems` maps names to (2, samples) or (samples,). Returns beats in seconds, or none."""
    mono = {k: v.mean(0) if v.ndim == 2 else v for k, v in stems.items()}
    seconds = len(mono["drums"]) / RATE
    empty = {"beats": [], "downbeat": 0, "per_bar": per_bar, "sure": False}
    rest = sum(v for k, v in mono.items() if k != "drums")
    others = sum((v for k, v in mono.items() if k not in ("drums", "bass")), np.zeros_like(rest))
    drum_bands, rest_bands = _spectrum(mono["drums"]), _spectrum(rest)
    reference = max(np.percentile(drum_bands.max(1), 99), np.percentile(rest_bands.max(1), 99))
    if seconds < 3 or reference < 1e-3:
        return empty
    drums = _flux(drum_bands, reference)
    bass_flux = _flux(_spectrum(mono["bass"]), reference)
    hits, notes = _onsets(drums), _onsets(bass_flux)
    # Each at the same height, so the quieter one is not drowned; a stem that
    # is all but silent stays small.
    rest_onsets = _onsets(_flux(_spectrum(others), reference))
    top = max(np.percentile(hits, 99), np.percentile(notes, 99))

    def level(curve):
        return curve / max(np.percentile(curve, 99), 0.1 * top, 1e-9)

    hits, notes = level(hits), level(notes)
    clear = {"hits": _clarity(hits), "notes": _clarity(notes)}
    found = np.maximum(clear["hits"], clear["notes"]) > CLEAR
    if found.any():
        weight = {k: v ** 2 for k, v in clear.items()}
        total = weight["hits"] + weight["notes"] + 1e-9
        curve = np.where(found, weight["hits"] / total * hits + weight["notes"] / total * notes, 0)
    else:
        curve, found = level(rest_onsets), np.ones(len(hits), bool)
    if curve.std() < 1e-6:
        return empty
    period, steady = _local_period(curve, bpm)
    # Where nothing repeats clearly, a faint even floor lets the chain carry on
    # at the song's tempo instead of following stray sounds.
    period = np.where(found, period, steady)
    frames = _chain(curve + 1e-3, period)
    if len(frames) < 4:
        return empty

    # Does the grid sit on the hits? Compare the curve on beats and overall.
    on = np.array([curve[max(0, f - 2):f + 3].max() for f in frames])
    ordinary = np.array([curve[max(0, f - 2):f + 3].max()
                         for f in np.arange(3, len(curve), 7)])
    sure = bool(np.median(on) > 1.8 * ordinary.mean())

    # Each click goes onto the start of its hit. Where the drums are clear, that is the kick:
    # a clap or hi-hat laid just ahead of it would pull the click early, and a bass note
    # swells in late. Where only the bass is clear, it is the bass note.
    drummed = np.repeat(clear["hits"] > CLEAR, HOP)[:len(mono["drums"])]
    low = np.convolve(mono["drums"], np.ones(64) / 64, "same")  # below about 700 Hz: mostly the kick
    signal = np.where(drummed, low + 0.3 * mono["drums"], mono["drums"] + mono["bass"])
    # Clarity looks 5 s either way, so only beats that deep inside a clear
    # stretch anchor the grid; the ones nearer its edges are bridged too.
    reach = int(5 * FPS)
    deep = np.convolve(~found, np.ones(2 * reach + 1), "same") == 0
    chain = frames / FPS
    kicks = _onsets(drums[:, :4])
    kicks = kicks / max(np.percentile(kicks, 99), 1e-9)
    beats = _even(_bridge(chain, deep[frames] & ~_slips(chain), kicks, lambda run: _sharpen(run, signal)))
    # Carry the tempo to both ends, so count-ins and quiet intros have a grid: the
    # line through the nearest beats, so a long quiet intro does not drift.
    ends = np.arange(min(16, len(beats)))
    head, tail = np.polyfit(ends, beats[:len(ends)], 1)[0], np.polyfit(ends, beats[-len(ends):], 1)[0]
    before = np.arange(beats[0] - head, 0, -head)[::-1]
    after = np.arange(beats[-1] + tail, seconds, tail)
    beats = np.concatenate([before, beats, after])
    beats = beats[(beats >= 0) & (beats < seconds)]
    beats = beats[np.concatenate([[True], np.diff(beats) > 0.1])]
    kick = drums[:, :4].sum(1)
    bass = bass_flux[:, :8].sum(1)
    downbeat = _bar_line(beats, per_bar, kick, bass, rest)  # the drums and bass decide the bar line
    if found.any() and not found.all():
        unclear = ~found[np.minimum((beats * FPS).astype(int), len(found) - 1)]
        beats = _follow(beats, level(rest_onsets), unclear)  # the same beats, nudged: the bar line holds
    return {"beats": [round(float(b), 4) for b in beats], "downbeat": downbeat, "per_bar": per_bar, "sure": sure}


def click_track(beats, downbeat, per_bar, samples):
    """The same click engine.c plays, as mono float32."""
    out = np.zeros(samples, np.float32)
    t = np.arange(int(0.04 * RATE)) / RATE
    sounds = [np.sin(2 * np.pi * f * t) * np.exp(-t * 110) * g for f, g in ((1000, .6), (1600, .9))]
    for i, beat in enumerate(beats):
        start = int(round(beat * RATE))
        sound = sounds[(i - downbeat) % per_bar == 0][:max(0, samples - start)]
        out[start:start + len(sound)] += sound
    return out


def announce_at(cue, beats, per_bar, length):
    """When to start speaking a cue's name: a bar ahead, or sooner if it is long."""
    i = int(np.argmin(np.abs(np.array(beats) - cue))) if len(beats) else 0
    if len(beats) > per_bar:
        i = max(i, per_bar)
        bar = beats[i] - beats[i - per_bar]
    else:
        bar = 2.0
    return max(0.0, cue - max(bar, length + 0.1))
