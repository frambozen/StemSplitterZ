"""Find the beats of a song from its drum and bass stems.

1. Onset curve: how suddenly the sound gets louder, 100 times a second. Drum
   hits and bass notes are sharp spikes. Each second, drums and bass count by
   how clearly they repeat: both when they agree, the clearer one when not.
   Where neither repeats clearly, the other instruments (not the voice) lead
   where they repeat clearly, as in an acoustic intro; a song with no clear
   drums or bass anywhere falls back on them throughout.
2. Local tempo: the delay at which the curve best matches a shifted copy of
   itself, followed through the song so the tempo may drift. A first, wide
   pass finds each part's tempo; the second stays near the tempo of the half
   minute around it (in the octave nearest the song's), so a song may change
   tempo a lot between sections (Stairway to Heaven, 72 to 103) while a drum
   pattern that changes cannot pull the grid to double or half time.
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
BAND_CLEAR = 0.15  # the other instruments, where neither drums nor bass are clear: they repeat less exactly
SURE_BEAT = 1.15  # kicks this much stronger on the beats than halfway between: the beat is not in doubt
METER_LAGS = 32  # beats apart compared when finding the beats per bar
METER_CLEAR, METER_MARGIN = 0.03, 0.03  # another meter than 4: its bars repeat this clearly, and this much more
HALF_BAR = 0.55  # 3 against 6: lag 3 repeating less than this much of lag 6 is a 6/8 counted in eighths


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


SECTION = 30  # seconds whose tempo sets each part's


def _local_period(curve, hint, octave=None):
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
        centre = np.broadcast_to(np.asarray(centre, dtype=float), (len(raw),))[:, None]  # one per second, or one
        prior = np.exp(-0.5 * (np.log2(60 * FPS / lags[None] / centre) / width) ** 2)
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

    # A listener's sense of the beat favours about 115 per minute. Small
    # steps can still walk the path to another tempo, so take the tempo of
    # its strongest seconds and follow the song again near that one.
    found, weight = follow(115, 0.75)
    if hint:
        steady = 60 * FPS / hint
    else:
        order = np.argsort(found)
        middle = np.searchsorted(np.cumsum(weight[order]), weight.sum() / 2)
        steady = float(found[order][min(middle, len(found) - 1)])
    # Near which tempo each part of the song is followed: the first pass's tempo around it (the middle of
    # half a minute), so a song may change tempo a lot between its sections (a slow intro, a fast part);
    # in the octave nearest the song's own tempo, as the first pass may count the eighths of a slow part.
    tempo = 60 * FPS / found.astype(float)
    reach = SECTION // 2
    local = np.array([np.median(tempo[max(0, i - reach):i + reach + 1]) for i in range(len(tempo))])
    home = 60 * FPS / steady
    local = local * 2.0 ** np.round(np.log2(home / local))
    if hint:
        # A tapped tempo may be the triplet beat of what the first pass counted in twos (68 tapped where it
        # found 103 in a 12/8 ballad): then 3/2 or 2/3 brings each part nearer what was tapped.
        steps = np.array([1, 1.5, 0.75, 2 / 3, 4 / 3])
        local = local * steps[np.argmin(np.abs(np.log(home / np.outer(local, steps))), axis=1)]
    if octave is not None:  # parts counted in double time (see _double_time)
        local = local * np.interp(np.arange(len(local)), np.arange(len(octave)), octave)
    periods = follow(local, 0.12)[0].astype(float)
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
        start = max(0, middle - reach)
        piece = rise[start:max(start, middle + reach)]  # never a negative end: it would count from the end
        if len(piece) and piece.max() > floor:
            peak = start + int(piece.argmax()) + 2
            moves[i] = peak * hop / RATE - time
    if np.isnan(moves).all():
        return times
    usual = np.nanmedian(moves)
    smooth = [np.nanmedian(moves[max(0, i - 2):i + 3])
              if not np.isnan(moves[max(0, i - 2):i + 3]).all() else usual
              for i in range(len(times))]
    return times + np.array(smooth)


CHANGE = 0.18  # beat lengths this much apart (on a log scale, about a fifth): the tempo changes between sections


def _changes(times, reach=4):
    """Beats where the tempo changes: the beats before and after differ in length by more than CHANGE,
    at the beat where they differ most."""
    gaps = np.diff(times)
    score = np.zeros(len(times))
    for i in range(reach, len(times) - reach):
        score[i] = abs(np.log(np.median(gaps[i:i + reach]) / np.median(gaps[i - reach:i])))
    return [i for i in range(1, len(times) - 1)
            if score[i] > CHANGE and score[i] == score[max(0, i - reach):i + reach + 1].max()]


def _even(times, reach=4):
    """Put each beat on the straight line through its neighbours, but not across a change of tempo:
    that would turn a band's sudden new tempo into a slide."""
    index, out = np.arange(len(times)), times.copy()
    edges = [0, *_changes(times, reach), len(times)]
    for lo, hi in zip(edges, edges[1:]):
        for i in range(lo, hi):
            a, b = max(lo, i - reach), min(hi, i + reach + 1)
            if b - a >= 3:
                slope, offset = np.polyfit(index[a:b], times[a:b], 1)
                out[i] = slope * i + offset
    return out


STRAIGHT = 32  # beats either side of the longer line a steady band's beats may be put on
ASIDE = 0.02  # seconds: beats this far off that line make a stretch to decide on


def _straighten(times, heard, reach=STRAIGHT):
    """Where the drums and bass sit better on a longer straight line than on the beats found, the beats go
    on that line: a kick pattern that pushes some beats a 16th early (Film Favorit's) can pull a few bars
    of the chain onto those kicks, and a march with a kick on every other beat can slip half a beat (Welcome
    to the Black Parade's), too long a stretch for _even to put right. Around each beat, of the lines through
    some of the beats found, the one most hits fall on; each stretch off it is decided as a whole, by the
    hits on it and on the beats found. Never across a change of tempo; a band that really drifts sits better
    on its own beats and keeps them."""
    index, line = np.arange(len(times)), times.copy()
    near_hits = np.maximum.reduce([np.roll(heard, k) for k in range(-2, 3)])

    def on(t):
        return near_hits[np.clip((np.asarray(t) * FPS).astype(int), 0, len(heard) - 1)]

    edges = [0, *_changes(times), len(times)]
    step = STRAIGHT // 2
    for lo, hi in zip(edges, edges[1:]):
        if hi - lo <= 2 * step:
            continue
        steady = np.median((times[lo + step:hi] - times[lo:hi - step]) / step)  # a few bars do not sway it
        for i in range(lo, hi):
            a, b = max(lo, i - reach), min(hi, i + reach + 1)
            if b - a <= 2 * step:
                continue
            rest = times[a:b] - steady * index[a:b]
            agree = np.abs(rest[:, None] - rest[None]) < ASIDE
            choices = np.flatnonzero(agree.sum(1) >= 4)  # lines through at least a bar of the beats
            if not len(choices):
                continue
            heard_on = on(rest[choices, None] + steady * index[None, a:b]).sum(1)
            near = agree[choices[heard_on.argmax()]]
            slope, offset = steady, np.median(rest[near])
            if near.sum() > step:  # enough of them to find the slope here too
                slope, offset = np.polyfit(index[a:b][near], times[a:b][near], 1)
            line[i] = slope * i + offset
            line[i] -= round((line[i] - times[i]) / slope) * slope  # a line a whole beat on hits the same

    out, gain = times.copy(), on(line) - on(times)
    aside = np.flatnonzero(np.abs(line - times) > ASIDE)
    off = np.abs(line - times) > ASIDE / 4
    for run in np.split(aside, np.flatnonzero(np.diff(aside) > 1) + 1) if len(aside) else []:
        first, last = run[0], run[-1]
        while first > 0 and off[first - 1]:  # out to where it starts leaving the line
            first -= 1
        while last < len(times) - 1 and off[last + 1]:
            last += 1
        if gain[first:last + 1].sum() > 0:
            out[first:last + 1] = line[first:last + 1]
    # A stretch put on its line up to a change of tempo may run into the first beats after it: those of
    # its beats go, so the next part keeps its own.
    keep = [len(out) - 1]
    for i in range(len(out) - 2, -1, -1):
        after = out[keep[-1]] - (out[keep[-2]] - out[keep[-1]]) * 0.4 if len(keep) > 1 else out[keep[-1]]
        if out[i] < min(after, out[keep[-1]] - 0.1):
            keep.append(i)
    return out[keep[::-1]]


def _new_bar(times, downbeat, per_bar, heard):
    """A new tempo starts a bar, as a transcriber writes it. Where the tempo changes a lot, the beats at the
    new tempo reach back to the last beat at the old one (the stretch between, quiet or held, filled at the
    new tempo); and where that is partway through a bar, or the bars after it are quiet until the new part
    comes in (the held last bar of Welcome to the Black Parade's march, before the fast part), the old tempo
    carries on to the end of the bar and the new one starts the next."""
    def on(t):
        frames = np.clip((np.asarray(t) * FPS).astype(int), 0, len(heard) - 1)
        return np.array([heard[max(0, f - 2):f + 3].max() for f in frames])

    for c in reversed(_changes(times)):
        if c < 9 or c + 16 > len(times):
            continue
        old, new = np.median(np.diff(times[c - 9:c - 1])), np.median(np.diff(times[c + 1:c + 9]))
        steady = [k for k in range(c - 2, c + 3) if np.all(np.abs(np.diff(times[k:k + 5]) - new) < 0.2 * new)]
        if not steady:
            continue
        k = steady[0]  # the beats are the new tempo apart from here
        last = next((j for j in range(k - 1, max(0, k - 5), -1)
                     if abs(times[j] - times[j - 1] - old) < 0.2 * old), k - 1)  # and the old tempo up to here
        gap = times[k] - times[last]
        whole = max(1, round(gap / new))
        if abs(gap - old) > 0.2 * old and abs(gap / whole - new) < 0.2 * new:  # stray beats between go
            times = np.concatenate([times[:last + 1], np.linspace(times[last], times[k], whole + 1)[1:-1], times[k:]])
            k = last
        elif abs(gap - new) < 0.2 * new:
            k = last
        place = (k - downbeat) % per_bar  # of the beat the new tempo starts from, in its bar
        # Where the new part comes in: until then, the quiet beats are the old tempo's, in whole bars.
        heard_on = on(times[k:k + 64])
        loud = 0.5 * np.median(heard_on[16:]) if len(heard_on) > 32 else np.inf
        rolling = np.convolve(heard_on, np.ones(4) / 4, "valid")
        enters = times[k + int(np.argmax(rolling >= loud))] if (rolling >= loud).any() else times[k]
        rest_of_bar = (per_bar - place) % per_bar * old
        bars = max(0, int((enters - times[k] - rest_of_bar) / (per_bar * old) + 0.3))
        if rest_of_bar == 0 and bars == 0:
            continue
        finish = times[k] + old * np.arange(1, round(rest_of_bar / old) + bars * per_bar + 1)  # at the old tempo
        first = k + 1 + int(np.argmin(np.abs(times[k + 1:] - finish[-1])))  # the new beat nearest the next bar
        if abs(times[first] - finish[-1]) > new / 2 or first - k > 4 * per_bar * old / new:
            continue
        if on(times[k + 1:first]).mean() > 0.5 * on(times[first:first + 16]).mean():  # the new part has begun
            continue
        times = np.concatenate([times[:k + 1], finish[:-1], times[first:]])
    return times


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


def _bridge(times, clear, kicks, place=lambda beats: beats, heard=None):
    """One beat through the song, from the stretches where the beat is clear, as far
    as the first and last of them.

    Even eighths in a bass line fit the beat and the half beat alike, so two such
    stretches can each settle on a different one, and filling the gap between them
    would then slide the click by half a beat. So, starting from the surest stretch,
    a neighbour that sits half a beat off and is unsure of its own beat moves by half
    a beat. Only then does `place` move each stretch's beats onto their hits, so a moved
    stretch lands on the kick. Gaps between stretches are filled with whole beats, evenly,
    so nothing in them can pull a click aside: as many as the tempo either side gives, or, in
    a long gap, as many as sit clearly better on what is `heard` in it (every instrument's
    attacks, per frame), as a sparse part may move to its own tempo."""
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
    runs = [r for r in (place(run[run >= 0]) for run in runs) if len(r)]  # none moved before the song starts
    out = [runs[0]]
    for run in runs[1:]:
        last = out[-1][-1]
        pace = offbeat(out[-1], run)[1]
        run = run[run > last + 0.5 * pace]  # a moved stretch must not run into the one before
        if not len(run):
            continue
        (left, _), (right, _) = steady(out[-1], True), steady(run, False)
        if abs(np.log(right / left)) > CHANGE:
            # Between two tempos (a break between a slow part and the next): beats at the one tempo, then
            # the other, as many of each as fill the gap best, not an even spread at the average of both.
            gap = run[0] - last
            k, m = min(((k, m) for k in range(17) for m in range(17) if k + m), key=lambda km: abs(gap - km[0] * left - km[1] * right))
            first = last + left * np.arange(1, k + 1)
            second = run[0] - right * np.arange(m - 1, 0, -1)
            out += [first[first < run[0] - 0.5 * right], second, run]
            continue
        whole = max(1, round((run[0] - last) / pace))
        if heard is not None and whole >= GAP_FIT:
            whole = _fit_gap(last, run[0], whole, heard)
        out += [np.linspace(last, run[0], whole + 1)[1:-1], run]
    return np.concatenate(out)


GAP_FIT = 16  # beats: a gap this long may take its own tempo
GAP_RANGE = 0.15  # within this much of the tempo either side
GAP_BETTER = 1.25  # if its beats (and half beats of a slow one) sit this much better on the attacks in it


def _fit_gap(start, end, whole, heard):
    """How many beats to put between `start` and `end`, where `whole` is what the tempo either side gives."""
    def on(n):
        split = 2 if (end - start) / n > 0.45 else 1  # beats and half beats, or a fast beat alone
        grid = np.linspace(start, end, split * n + 1)[1:-1]
        frames = np.minimum((grid * FPS).astype(int), len(heard) - 1)
        return np.mean([heard[max(0, f - 2):f + 3].max() for f in frames])

    spread = max(1, int(whole * GAP_RANGE))
    best = max(range(max(1, whole - spread), whole + spread + 1), key=on)
    return best if on(best) > GAP_BETTER * on(whole) else whole


AGREE = 0.7  # how much the attacks must agree on where the eighths are (1: all exactly)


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
    offset, known = np.zeros(len(beats)), np.zeros(len(beats), bool)
    for i in np.flatnonzero(unclear):
        near = np.abs(place - i) <= reach
        if near.sum() < 4:
            continue
        mean = np.sum(weight[near] * np.exp(4j * np.pi * place[near])) / np.sum(weight[near])
        offset[i] = np.angle(mean) / (4 * np.pi)
        known[i] = abs(mean) > AGREE  # the attacks agree on where the eighths are (not a busy, syncopated part)
    # Each offset is known only within a quarter of a beat either way; a band at a slightly different
    # tempo drifts further. So each continues from its neighbour, starting where the drums or bass
    # take over (where it is about nothing), as far as the stretch goes.
    # Beats where the attacks do not agree get a straight line between their neighbours (and nothing at
    # the drums), so the correction never jumps.
    runs = np.split(np.flatnonzero(unclear), np.flatnonzero(np.diff(np.flatnonzero(unclear)) > 1) + 1)
    for run in runs:
        if not len(run):
            continue
        order = run[::-1] if run[-1] + 1 < len(beats) else run  # from the clear side
        previous = 0.0
        for i in order:
            if known[i]:
                offset[i] += 0.5 * round((previous - offset[i]) / 0.5)
                previous = offset[i]
        anchors = [(i, offset[i]) for i in run if known[i]]
        if run[0] > 0:
            anchors.insert(0, (run[0] - 1, 0.0))
        if run[-1] + 1 < len(beats):
            anchors.append((run[-1] + 1, 0.0))
        if anchors:
            at, value = zip(*anchors)
            offset[run] = np.interp(run, at, value)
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


def _walk(last, pace, hits, until, steps=16):
    """Beats after `last` through sparse hits (a band slowing down at the end, its last chords): for each
    gap to the next hit, the number of beats that keeps the tempo nearest the one before. A hit that keeps
    the tempo (within 5%) counts. One that slows it counts only if more of the hits in the next six beats
    fall on the slower beat than on the old one (two, or the one left at the very end): a band slowing
    down keeps slowing, while a band playing on with a few sparse hits, or one push on the "and", does
    not. Then on at the last tempo."""
    def fit(gap, pace):
        n = min(range(1, steps + 1), key=lambda k: abs(np.log(gap / k / pace)))
        return n, gap / n

    out, hits = [], [h for h in hits if h > last + 0.6 * pace]
    slowing = False  # the last step taken slowed down
    i = 0
    while i < len(hits):
        n, step = fit(hits[i] - last, pace)
        ok = abs(np.log(step / pace)) < 0.05  # keeps the tempo; more, step by step, would let it creep away
        # Hits as dense as a band playing on fit many tempos, half time among them: only sparse hits
        # (a beat or more apart) may change it.
        sparse = sum(1 for h in hits[i + 1:] if h <= hits[i] + 4 * pace) <= 4
        if not ok and sparse and 0.9 <= step / pace <= 1.3:  # slowing down (or barely faster): eighths are not beats
            ahead = [h - hits[i] for h in hits[i + 1:] if 0.6 * step < h - hits[i] <= 6 * pace]

            def explained(p):
                return sum(1 for d in ahead if abs(d / p - round(d / p)) < 0.25)  # a band still slowing lands late

            ok = explained(step) >= min(2, len(ahead)) > 0 and explained(step) > explained(pace)
            ok = ok or (not ahead and slowing and step > pace)  # the last hit of a slowdown already under way
        if ok:
            out += list(np.linspace(last, hits[i], n + 1)[1:])
            slowing = step > 1.05 * pace
            last, pace = hits[i], step
        i += 1
    out += list(np.arange(last + pace, until, pace))
    return np.array(out)


DOUBLE = 2.0  # one of kick and snare this much stronger halfway between the beats, the other on them
DOUBLE_BARS = 8  # the shortest part counted in double time, in bars of four
DOUBLE_LOUD = 0.3  # and its drums at least this loud against the song's
DOUBLE_GAP = 60  # seconds: a shorter part between two in double time is counted in double time too


def _double_time(beats, mono, kick=None):
    """Seconds (1 or 2 for each) of the song that are in double time: where, over at least DOUBLE_BARS
    bars, one of kick and snare falls mostly on the beats and the other mostly halfway between them, so
    the two take turns at twice the rate (rock's kick and snare on every beat, found at half the speed).
    In a song at the right tempo both fall on the beats. The kick is the one split off when it has been:
    the kit's low end also holds the snare's body. None when there is no such part."""
    drums = mono["drums"]
    ref = max(np.percentile(_spectrum(drums).max(1), 99), 1e-6)
    low = kick if kick is not None else np.convolve(drums, np.ones(64) / 64, "same")
    k = _onsets(_flux(_spectrum(low), ref))
    s = _onsets(_flux(_spectrum(drums - np.convolve(drums, np.ones(32) / 32, "same")), ref))

    def at(curve, times):
        return np.array([curve[max(0, int(t * FPS) - 3):int(t * FPS) + 4].max(initial=0) for t in times])

    halves = beats[:-1] + np.diff(beats) / 2
    k_on, k_off, s_on, s_off = at(k, beats[:-1]), at(k, halves), at(s, beats[:-1]), at(s, halves)
    span = 4 * DOUBLE_BARS
    starts = range(0, len(halves) - span + 1, span // 4)
    level = [sum(x[i:i + span].mean() for x in (k_on, k_off, s_on, s_off)) for i in starts]
    double = np.zeros(len(beats), bool)
    for i, loud in zip(starts, level):
        w = slice(i, i + span)
        ko, kf, so, sf = (x[w].mean() + 1e-9 for x in (k_on, k_off, s_on, s_off))
        tempo = 60 / np.median(np.diff(beats[i:i + span + 1]))
        turns = (kf > DOUBLE * ko and so > DOUBLE * sf) or (ko > DOUBLE * kf and sf > DOUBLE * so)
        if turns and 2 * tempo <= FASTEST and loud > DOUBLE_LOUD * np.median(level):  # not a quiet break
            double[i:i + span + 1] = True
    if not double.any():
        return None
    seconds = int(beats[-1]) + 2
    octave = np.ones(seconds)
    runs = np.split(np.flatnonzero(double), np.flatnonzero(np.diff(np.flatnonzero(double)) > 1) + 1)
    for run in runs:
        octave[int(beats[run[0]]):int(beats[run[-1]]) + 1] = 2.0
    for left, right in zip(runs, runs[1:]):  # a part between two in double time is counted as they are
        if beats[right[0]] - beats[left[-1]] < DOUBLE_GAP:
            octave[int(beats[left[-1]]):int(beats[right[0]]) + 1] = 2.0
    return octave


def _chroma(mono, beats, low=60, high=2000):
    """The strength of each of the 12 notes from one beat to the next, each row of length 1."""
    chroma = []
    for a, b in zip(beats, np.append(beats[1:], beats[-1] + 0.5)):
        piece = mono[max(0, int(a * RATE)):int(b * RATE)]
        if len(piece) < 2048:
            chroma.append(np.zeros(12))
            continue
        size = np.abs(np.fft.rfft(piece * np.hanning(len(piece)), 32768 if len(piece) < 32768 else None))
        freqs = np.arange(len(size)) * RATE / (2 * (len(size) - 1))
        use = (freqs > low) & (freqs < high)
        note = np.round(12 * np.log2(freqs[use] / 440)).astype(int) % 12
        row = np.bincount(note, size[use], 12)
        chroma.append(row / (np.linalg.norm(row) + 1e-9))
    return np.array(chroma)


def _chords(mono, beats):
    """How much the harmony changes at each beat."""
    chroma = _chroma(mono, beats)
    return 1 - (chroma * np.roll(chroma, 1, axis=0)).sum(1)


def _meter_parts(beats, drums, bass, rest):
    """What repeats from bar to bar, one row per beat: the drums (kick, snare, cymbals) at four points
    of the beat, the bass notes, and the chords."""
    bands = np.stack([drums[:, :4].sum(1), drums[:, 4:14].sum(1), drums[:, 14:].sum(1)], 1)
    step = np.diff(np.append(beats, beats[-1] + np.median(np.diff(beats))))
    points = beats[:, None] + step[:, None] * np.arange(4) / 4
    pattern = np.array([np.concatenate([bands[max(0, int(t * FPS) - 2):int(t * FPS) + 3].max(0)
                                        if int(t * FPS) < len(bands) else np.zeros(3) for t in row])
                        for row in points])
    return [pattern, _chroma(bass, beats, 30, 300), _chroma(rest, beats)]


def _meter_scores(parts, most=METER_LAGS):
    """For 2 to 7 beats a bar: how much more alike the beats are a whole number of bars apart than one
    beat nearer or further. Songs grow less alike with time anyway, so each lag is compared with the two
    beside it."""
    alike = np.zeros(most + 2)
    for x in parts:
        x = x - x.mean(0)
        x = x / (np.linalg.norm(x, axis=1, keepdims=True) + 1e-9)
        alike[1:] += [(x[:-k] * x[k:]).sum(1).mean() if k < len(x) else 0 for k in range(1, most + 2)]
    alike /= len(parts)
    bump = alike[1:-1] - (alike[:-2] + alike[2:]) / 2  # bump[k - 1] is lag k's
    return {n: float(np.mean([bump[k - 1] for k in range(n, most + 1, n)])) for n in range(2, 8)}


def _meter(scores):
    """Beats per bar from _meter_scores: 4 unless another clearly wins. 2 and 4, 3 and 6 go together (every
    other bar is alike as well): 6 only when its half bar does not repeat (6/8 counted in eighths)."""
    family = {4: max(scores[2], scores[4]), 3: max(scores[3], scores[6]), 5: scores[5], 7: scores[7]}
    best = max(family, key=family.get)
    if best == 4 or family[best] < METER_CLEAR or family[best] < family[4] + METER_MARGIN:
        return 4
    if best == 3 and scores[3] < HALF_BAR * scores[6]:
        return 6
    return best


def bar_line(stems, beats, per_bar):
    """Which of the beats found before starts a bar of `per_bar` (the meter chosen by hand)."""
    mono = {k: v.mean(0) if v.ndim == 2 else v for k, v in stems.items() if k != "kick"}
    rest = sum(v for k, v in mono.items() if k != "drums")
    drum_bands, rest_bands = _spectrum(mono["drums"]), _spectrum(rest)
    reference = max(np.percentile(drum_bands.max(1), 99), np.percentile(rest_bands.max(1), 99), 1e-3)
    kick = _flux(drum_bands, reference)[:, :4].sum(1)
    bass = _flux(_spectrum(mono["bass"]), reference)[:, :8].sum(1)
    return _bar_line(np.asarray(beats, float), per_bar, kick, bass, rest)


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


def detect(stems, bpm=None, per_bar=None):
    """`stems` maps names to (2, samples) or (samples,): drums (the whole kit), bass, the rest, and the
    kick on its own if it has been split off. Returns beats in seconds, or none, and the beats per bar:
    as given, or found (_meter) from what repeats from bar to bar.

    A part may be played in double time over the song's main pulse (a punk part over a march, as in
    Welcome to the Black Parade): the beats are found once, and the parts where the kick and snare take
    turns between the beats are found again in double time."""
    mono = {k: v.mean(0) if v.ndim == 2 else v for k, v in stems.items()}
    kick = mono.pop("kick", None)
    found = _detect(mono, bpm, per_bar)
    if bpm is None and len(found["beats"]) > 64:
        octave = _double_time(np.array(found["beats"]), mono, kick)
        if octave is not None:
            found = _detect(mono, bpm, found["per_bar"], octave, found["beats"][found["downbeat"]])
    return found


def _detect(mono, bpm, per_bar, octave=None, bar_one=None):
    seconds = len(mono["drums"]) / RATE
    empty = {"beats": [], "downbeat": 0, "per_bar": per_bar or 4, "sure": False}
    rest = sum(v for k, v in mono.items() if k != "drums")
    # The instruments besides drums and bass, without the voice: singing seldom marks the beat, and blurs
    # a piano's (Welcome to the Black Parade's opening).
    others = sum((v for k, v in mono.items() if k not in ("drums", "bass", "vocals")), np.zeros_like(rest))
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
        # A part with neither drums nor bass (an acoustic intro, a quiet middle) follows the other
        # instruments where they repeat clearly, at their own tempo. Not after the drums and bass have
        # finished: a song's last notes, played freely, are followed from hit to hit instead (_walk).
        band = level(rest_onsets)
        banded = ~found & (_clarity(band) > BAND_CLEAR) & (np.arange(len(found)) < np.flatnonzero(found)[-1])
        curve = np.where(banded, band, curve)
        found = found | banded
    else:
        curve, found = level(rest_onsets), np.ones(len(hits), bool)
    if curve.std() < 1e-6:
        return empty
    period, steady = _local_period(curve, bpm, octave)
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
    chain = frames / FPS
    kicks = _onsets(drums[:, :4])
    kicks = kicks / max(np.percentile(kicks, 99), 1e-9)
    # Every beat where the drums or bass (or, without them, the other instruments) are clear anchors the
    # grid, not only those deep inside a clear stretch: the first bars after the drums come in are often
    # played freely (Sweet Child O' Mine's bass solo), and a straight line through them is out by 80 ms.
    heard = hits + notes + level(rest_onsets)
    beats = _even(_bridge(chain, found[frames] & ~_slips(chain), kicks, lambda run: _sharpen(run, signal), heard))
    beats = _straighten(beats, hits + notes)
    # Carry the tempo to both ends, so count-ins and quiet intros have a grid: the
    # line through the nearest beats, so a long quiet intro does not drift.
    ends = np.arange(min(16, len(beats)))
    head, tail = np.polyfit(ends, beats[:len(ends)], 1)[0], np.polyfit(ends, beats[-len(ends):], 1)[0]
    before = np.arange(beats[0] - head, 0, -head)[::-1]
    # After the last clear stretch, the beats go from hit to hit, so a band slowing to its end is followed.
    strong = hits + notes
    peaks = np.flatnonzero((strong[1:-1] > strong[:-2]) & (strong[1:-1] >= strong[2:])) + 1
    peaks = peaks[strong[peaks] > 0.5] / FPS
    after = _walk(beats[-1], tail, peaks, seconds)
    beats = np.concatenate([before, beats, after])
    beats = beats[(beats >= 0) & (beats < seconds)]
    beats = beats[np.concatenate([[True], np.diff(beats) > 0.1])]
    kick = drums[:, :4].sum(1)
    bass = bass_flux[:, :8].sum(1)
    if per_bar is None:
        enough = len(beats) > 2 * METER_LAGS
        per_bar = _meter(_meter_scores(_meter_parts(beats, drums, mono["bass"], rest))) if enough else 4
    downbeat = _bar_line(beats, per_bar, kick, bass, rest)  # the drums and bass decide the bar line
    if bar_one is not None:  # found again in double time: a bar still starts where it did
        downbeat = int(np.argmin(np.abs(beats - bar_one))) % per_bar
    beats = _new_bar(beats, downbeat, per_bar, hits + notes + level(rest_onsets))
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
