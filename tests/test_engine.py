"""Measures the C playback engine sample by sample. Runs on macOS, Windows and Linux."""
import ctypes as C
import os
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "Sources" / "CStemSplitterZAudio"
RATE, BPM = 44100, 120
TMP = Path(tempfile.mkdtemp())


def build():
    sources = [f"-I{SRC}/include", *map(str, SRC.glob("*.c"))]
    if sys.platform == "win32":  # clang, against Windows' own libraries (WASAPI)
        lib = TMP / "ssz.dll"
        command = ["clang", "-std=c11", "-O2", "-Wall", "-Wextra", "-shared", "-D_CRT_SECURE_NO_WARNINGS", *sources,
                   "-o", str(lib), "-lole32", "-lavrt"]
    else:
        lib = TMP / "libssz.so"
        # The chip this Python runs as, which is x86_64 under Rosetta, where cc on its own builds for arm64.
        extra = ["-arch", platform.machine(), "-framework", "CoreAudio", "-framework", "AudioToolbox",
                 "-framework", "CoreFoundation"] if sys.platform == "darwin" else ["-D_GNU_SOURCE", "-lm", "-lpthread"]
        command = ["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-fPIC", "-shared", *sources, "-o", str(lib), *extra]
    subprocess.run(command, check=True)
    x = C.CDLL(str(lib))
    V, I, D, S = C.c_void_p, C.c_int32, C.c_double, C.c_char_p
    for name, back, args in [
        ("create", V, []), ("destroy", None, [V]), ("song_new", V, [I]), ("song_stem", I, [V, I, S]),
        ("song_beats", None, [V, C.POINTER(D), I, I, I]), ("song_cue", I, [V, D, S]), ("song_loop", None, [V, D, D]),
        ("use_song", None, [V, V]), ("play", None, [V, I]), ("pause", None, [V]), ("seek", None, [V, D]),
        ("is_playing", I, [V]), ("position", D, [V]), ("count", I, [V]), ("set_level", None, [V, I, C.c_float]),
        ("set_on", None, [V, I, I]), ("set_route", None, [V, I, I, I]), ("test_output", None, [V, I]),
        ("song_family", None, [V, I]), ("set_ready", None, [V, C.c_char_p, I, D]), ("is_waiting", I, [V]),
        ("render", None, [V, C.POINTER(C.POINTER(C.c_float)), I, I]), ("devices_refresh", I, []),
        ("device_name", S, [I]), ("device_uid", S, [I]), ("device_outputs", I, [I]), ("device_is_default", I, [I]),
        ("open", I, [V, S]), ("close", None, [V]), ("open_outputs", I, [V])]:
        f = getattr(x, "ssz_" + name)
        f.restype, f.argtypes = back, args
    return x


lib = build()
KICK, LEAD, CLICK, CUE = 6, 7, 8, 9
BEATS = np.arange(0.5, 29.5, 60 / BPM)


def files():
    """Stem i is a constant i+1 hundredths, right channel negative; stem 0 is a ramp."""
    n, out = 30 * RATE, []
    for i in range(6):
        x = np.full((n, 2), (i + 1) / 100) * [1, -1]
        if i == 0:
            x = np.stack([np.arange(n) / n * 0.5] * 2, 1)
        out.append(TMP / f"{i}.wav")
        sf.write(str(out[-1]), x, RATE, subtype="PCM_24" if i % 2 else "PCM_16")
    sf.write(str(TMP / "word.wav"), np.full(RATE // 2, 0.5), RATE, subtype="PCM_16")
    return out


FILES = files()


class Player:
    def __init__(self, channels=2, **song):
        self.e, self.channels = lib.ssz_create(), channels
        self.use(**song)
        self.run(0.01)

    def use(self, speed=100, cues=(), loop=None, stems=FILES, family=0):
        s = lib.ssz_song_new(speed)
        lib.ssz_song_family(s, family)
        for i, f in enumerate(stems):
            if str(f):  # "" leaves the slot silent, as the app does for a stem a song has not got
                assert lib.ssz_song_stem(s, i, str(f).encode()) == 0
        lib.ssz_song_beats(s, (C.c_double * len(BEATS))(*BEATS), len(BEATS), 0, 4)
        for t in cues:
            assert lib.ssz_song_cue(s, t, str(TMP / "word.wav").encode()) == 0
        if loop:
            lib.ssz_song_loop(s, *loop)
        lib.ssz_use_song(self.e, s)

    def __getattr__(self, name):
        return lambda *a: getattr(lib, "ssz_" + name)(self.e, *a)

    def only(self, *sources):
        for i in range(10):
            lib.ssz_set_on(self.e, i, i in sources)
        self.run(0.2)

    def run(self, seconds, block=512):
        left, parts = int(round(seconds * RATE)), []
        while left:
            n = min(block, left)
            x = np.zeros((self.channels, n), np.float32)
            rows = (C.POINTER(C.c_float) * self.channels)(*[r.ctypes.data_as(C.POINTER(C.c_float)) for r in x])
            lib.ssz_render(self.e, rows, self.channels, n)
            parts.append(x)
            left -= n
        return np.concatenate(parts, 1)


def onsets(x, gap=2000):
    hot = np.flatnonzero(np.abs(x) > 0.02)
    return hot[np.insert(np.diff(hot) > gap, 0, True)] if len(hot) else hot


def test_stems_play_exact_samples():
    p = Player()
    p.only(0)
    p.seek(5.0)
    p.play(0)
    x = p.run(2.0)
    want = (5 * RATE + np.arange(x.shape[1])) / (30 * RATE) * 0.5
    assert np.abs(x[0] - want)[3000:].max() < 2e-4
    assert abs(p.position() - 7.0) < 1e-6
    p.only(1)
    x = p.run(1)
    assert np.allclose(x[0, -100:], 0.02, atol=1e-4) and np.allclose(x[1, -100:], -0.02, atol=1e-4)


def test_routes_and_missing_outputs():
    p = Player(channels=4)
    p.only(1, 3, CLICK)
    p.set_route(3, 3, 4)
    p.set_route(CLICK, 4, 0)
    p.run(0.2)
    p.seek(2.9)
    p.play(0)
    x = p.run(0.5)
    assert np.allclose(x[0, 4000:4100], 0.02, atol=1e-4) and np.allclose(x[2, 4000:4100], 0.04, atol=1e-4)
    assert np.abs(x[3] + 0.04)[2000:].max() > 0.2 and np.abs(x[2] - 0.04)[2000:].max() < 1e-3
    # the interface disappears: click silent at once, stem back on 1-2
    p.channels = 2
    x = p.run(3)
    assert np.abs(x).max() < 0.0605 and np.allclose(x[0, -100:], 0.06, atol=1e-3)
    # and one that returns gets its sources back
    p.channels = 4
    x = p.run(3)
    assert np.abs(x[3]).max() > 0.2 and np.allclose(x[0, -100:], 0.02, atol=1e-3)


@pytest.mark.parametrize("speed", [100, 75, 50])
def test_clicks_land_on_beats(speed):
    p = Player(speed=speed)
    p.only(CLICK)
    p.seek(1.99)
    p.play(0)
    x = p.run(6)[0]
    want = (BEATS[(BEATS >= 1.99)] - 1.99) * 100 / speed * RATE
    got = onsets(x)
    assert len(got) >= 6 and np.abs(got - want[:len(got)]).max() <= 3
    loud = [np.abs(x[g:g + 800]).max() for g in got]
    first = [int(round((1.99 + g / RATE * speed / 100 - 0.5) * 2)) % 4 == 0 for g in got]
    assert min(v for v, f in zip(loud, first) if f) > max(v for v, f in zip(loud, first) if not f)


def test_loop_is_gapless():
    p = Player(loop=(2.49, 4.49))
    p.only(0)
    p.seek(2.49)
    p.play(0)
    x = p.run(9)[0]
    place = 2.49 + (np.arange(len(x)) / RATE) % 2.0
    want = place / 30 * 0.5
    assert np.abs(x - want)[3000:].max() < 4e-4
    assert 2.49 <= p.position() <= 4.49


def test_moving_a_loop_does_not_interrupt():
    p = Player()
    p.only(1)
    p.play(0)
    p.run(1)
    for i in range(8):
        p.use(loop=(0.5 + i / 10, 9))
        assert np.allclose(p.run(0.05)[0], 0.02, atol=1e-4)


def test_count_in():
    p = Player()
    p.only(1)  # the click itself is off: a count-in is always heard
    p.seek(4.49)
    p.play(1)
    x = p.run(2.5)[0]
    got = onsets(x - np.where(np.arange(len(x)) > 1.99 * RATE, 0.02, 0))[:4]
    assert np.abs(got - np.arange(4) * RATE / 2).max() <= 3
    start = np.flatnonzero(np.abs(x) > 0.0195)
    after = start[start > 1.6 * RATE][0]
    assert abs(after - 1.99 * RATE) < 1200  # so beat 4.5 falls exactly 2 s after the first click
    assert p.count() == 0
    p.seek(4.49)
    seen = []
    for _ in range(40):
        p.run(0.05)
        seen.append(p.count())
    assert [n for i, n in enumerate(seen) if i == 0 or n != seen[i - 1]][:4] == [1, 2, 3, 4]


@pytest.mark.parametrize("speed", [100, 75])
def test_cue_is_spoken_a_bar_ahead(speed):
    p = Player(speed=speed, cues=[8.5])
    p.only(CUE)
    p.seek(5.0)
    p.play(0)
    got = onsets(p.run(5)[0])
    assert len(got) == 1 and abs(got[0] - 1.5 * RATE * 100 / speed) < 5


def test_cue_inside_a_loop_announces_the_repeat():
    p = Player(cues=[4.5, 8.5], loop=(4.49, 8.49))
    p.only(CUE)
    p.seek(4.49)
    p.play(0)
    assert np.abs(onsets(p.run(9)[0]) / RATE - np.array([2.01, 6.01])).max() < 0.001


def test_no_jumps_on_pause_seek_mute_or_speed():
    p = Player()
    p.only(5)
    parts = []
    for act in (lambda: p.play(0), lambda: p.seek(9), lambda: p.pause(), lambda: p.play(0),
                lambda: p.set_level(5, 0.0), lambda: p.set_level(5, 1.5), lambda: p.set_route(5, 2, 1),
                lambda: p.use(speed=50), lambda: p.pause()):
        act()
        parts.append(p.run(0.1))
    x = np.concatenate(parts, 1)
    assert np.abs(np.diff(x)).max() < 0.002 and np.abs(x[:, -100:]).max() == 0


def test_speed_change_keeps_the_place():
    p = Player()
    p.play(0)
    p.run(3)
    p.use(speed=50)
    before = p.position()
    p.run(1)
    assert abs(p.position() - before - 0.5) < 0.02


def test_stops_at_the_end():
    p = Player()
    p.seek(29.5)
    p.play(0)
    p.run(1)
    assert not p.is_playing() and p.position() == 0
    p.play(0)
    p.run(0.5)
    assert abs(p.position() - 0.5) < 0.02


def test_output_test_and_bad_files():
    p = Player(channels=4)
    p.test_output(3)
    x = p.run(0.6)
    assert len(onsets(x[2], 5000)) == 3 and np.abs(x[[0, 1, 3]]).max() == 0
    s = lib.ssz_song_new(100)
    (TMP / "bad.wav").write_bytes(b"RIFF" + b"\xff" * 200)
    assert lib.ssz_song_stem(s, 0, str(TMP / "bad.wav").encode()) != 0
    assert lib.ssz_song_stem(s, 0, b"/nowhere.wav") != 0


def test_fast_enough_and_safe_under_change():
    p = Player(channels=8, cues=[4.5])
    p.play(0)
    started = time.time()
    p.run(10)
    assert time.time() - started < 1.5
    rng = np.random.default_rng(0)
    for i in range(400):
        [lambda: p.seek(rng.uniform(0, 30)), lambda: p.use(speed=int(rng.choice([50, 75, 100])), loop=(1, 1 + rng.uniform(0, 3))),
         lambda: p.pause(), lambda: p.play(int(rng.integers(2))), lambda: p.set_route(int(rng.integers(8)), int(rng.integers(1, 9)), int(rng.integers(0, 9))),
         lambda: setattr(p, "channels", int(rng.choice([1, 2, 8])))][rng.integers(6)]()
        assert np.isfinite(p.run(0.013, 171)).all()
    p.destroy()



def float_files(frames, folder):
    """Silent float32 stereo files, as the helper makes them before splitting."""
    sys.path.insert(0, str(ROOT / "helper"))
    from stemsplitterz import progressive
    folder.mkdir(exist_ok=True)
    paths = [folder / f"{i}.wav" for i in range(6)]
    return paths, [progressive.create(str(p), frames) for p in paths]


def test_plays_a_song_while_it_is_written():
    paths, views = float_files(30 * RATE, TMP / "growing")
    p = Player(stems=paths, family=7)
    p.only(1)
    p.set_ready(bytes([1, 0, 0]), 3, 10.0)
    views[1][: 10 * RATE] = [0.25, -0.25]
    views[1].flush()
    p.seek(9.0)
    p.play(0)
    x = p.run(1.5)[0]
    # full level, then a fade that ends before the unready part, then waiting
    assert np.allclose(x[600:40000], 0.25, atol=1e-4)
    edge = 44100 - 2 * 256
    assert np.abs(x[edge + 300:]).max() == 0 and np.abs(np.diff(x)).max() < 0.0021
    assert p.is_waiting() and abs(p.position() - 10.0) < 0.02

    # the next part arrives: the song goes on from the same place
    views[1][10 * RATE: 20 * RATE] = [0.25, -0.25]
    views[1].flush()
    p.set_ready(bytes([1, 1, 0]), 3, 10.0)
    x = p.run(1.0)[0]
    assert not p.is_waiting() and np.abs(np.diff(x)).max() < 0.0021
    assert np.allclose(x[1000:], 0.25, atol=1e-4)  # back to full level, through the edge

    # a seek into a part that is not ready waits there
    p.seek(25.0)
    p.run(0.3)
    assert p.is_waiting() and abs(p.position() - 25.0) < 1e-6

    # the finished song takes over with no fade
    p.seek(12.0)
    p.run(0.3)
    final = TMP / "final"
    final.mkdir(exist_ok=True)
    finished = []
    for i in range(6):
        finished.append(final / f"{i}.wav")
        sf.write(str(finished[-1]), np.tile([0.5, -0.5], (30 * RATE, 1)), RATE, subtype="PCM_24")
    p.set_ready(b"", 0, 10.0)
    p.use(stems=finished, family=7)
    x = p.run(0.5)[0]
    assert np.allclose(x, 0.5, atol=1e-4)  # no dip at the handover
    assert not p.is_waiting()


def test_kick_becomes_its_own_stem_without_a_dip():
    """A finished song first plays its whole drum kit in the drums stem. When the kick has been
    split off, the same song with kick and drums apart takes over mid-playback, with no dip."""
    folder = TMP / "kick"
    folder.mkdir(exist_ok=True)
    n = 30 * RATE
    whole, kick, kit = (folder / f"{name}.wav" for name in ("whole", "kick", "kit"))
    sf.write(str(whole), np.tile([0.3, -0.3], (n, 1)), RATE, subtype="PCM_24")  # kick 0.1 + kit 0.2
    sf.write(str(kick), np.tile([0.1, -0.1], (n, 1)), RATE, subtype="PCM_24")
    sf.write(str(kit), np.tile([0.2, -0.2], (n, 1)), RATE, subtype="PCM_24")
    silent = [FILES[i] for i in range(1, 6)]
    p = Player(stems=[whole, *silent], family=9)
    p.only(0, KICK)
    p.seek(5.0)
    p.play(0)
    assert np.allclose(p.run(0.5)[0][2000:], 0.3, atol=1e-4)  # 6 stems, no kick file: plays as before
    p.use(stems=[kit, *silent, kick], family=9)
    x = p.run(0.5)[0]
    assert np.allclose(x, 0.3, atol=1e-4)  # kick + drums: the same sound, no dip at the handover
    p.only(KICK)
    assert np.allclose(p.run(0.3)[0][-1000:], 0.1, atol=1e-4)  # the kick on its own source
    p.only(0)
    assert np.allclose(p.run(0.3)[0][-1000:], 0.2, atol=1e-4)  # the drums without it
    lib.ssz_set_level(p.e, KICK, 0.5)
    p.only(0, KICK)
    assert np.allclose(p.run(0.3)[0][-1000:], 0.25, atol=1e-4)  # its own level


def test_lead_guitar_becomes_its_own_stem_without_a_dip():
    """The same as the kick, for the guitar: lead and rhythm take over from the whole guitar."""
    folder = TMP / "lead"
    folder.mkdir(exist_ok=True)
    n = 30 * RATE
    whole, lead, rhythm = (folder / f"{name}.wav" for name in ("whole", "lead", "rhythm"))
    sf.write(str(whole), np.tile([0.35, -0.35], (n, 1)), RATE, subtype="PCM_24")
    sf.write(str(lead), np.tile([0.15, -0.15], (n, 1)), RATE, subtype="PCM_24")
    sf.write(str(rhythm), np.tile([0.2, -0.2], (n, 1)), RATE, subtype="PCM_24")
    stems = list(FILES)
    p = Player(stems=stems[:3] + [whole] + stems[4:], family=11)
    p.only(3, LEAD)
    p.seek(5.0)
    p.play(0)
    assert np.allclose(p.run(0.5)[0][2000:], 0.35, atol=1e-4)
    p.use(stems=stems[:3] + [rhythm] + stems[4:] + ["", str(lead)], family=11)
    assert np.allclose(p.run(0.5)[0], 0.35, atol=1e-4)  # no dip
    p.only(LEAD)
    assert np.allclose(p.run(0.3)[0][-1000:], 0.15, atol=1e-4)
    p.only(3)
    assert np.allclose(p.run(0.3)[0][-1000:], 0.2, atol=1e-4)


def test_devices_are_listed_and_the_default_plays():
    """The real outputs (WASAPI on Windows, Core Audio on macOS): with a sound device, the default opens and its
    clock moves the song on, silently; with none (a build machine may have none), opening fails cleanly."""
    count = lib.ssz_devices_refresh()
    for i in range(count):
        assert lib.ssz_device_uid(i) and lib.ssz_device_outputs(i) >= 1
    e = lib.ssz_create()
    try:
        error = lib.ssz_open(e, b"")
        if not any(lib.ssz_device_is_default(i) for i in range(count)):
            assert error != 0
            return
        assert error == 0 and lib.ssz_open_outputs(e) >= 1
        for i in range(10):
            lib.ssz_set_level(e, i, 0.0)  # heard by no one
        s = lib.ssz_song_new(100)
        for i, f in enumerate(FILES):
            assert lib.ssz_song_stem(s, i, str(f).encode()) == 0
        lib.ssz_use_song(e, s)
        lib.ssz_play(e, 0)
        time.sleep(1.5)
        assert 0.5 < lib.ssz_position(e) < 3
        lib.ssz_close(e)
        assert lib.ssz_open_outputs(e) == 0
    finally:
        lib.ssz_destroy(e)


def test_a_stem_can_be_replaced_while_it_plays():
    """Splitting off the kick or the lead replaces drums.wav or guitar.wav while the song plays: the engine must
    not hold the file so tightly that this fails, as Windows would if it were opened without sharing."""
    folder = TMP / "replaced"
    folder.mkdir(exist_ok=True)
    paths = [folder / f"{i}.wav" for i in range(6)]
    for path in paths:
        sf.write(str(path), np.tile([0.25, -0.25], (2 * RATE, 1)), RATE, subtype="PCM_16")
    p = Player(stems=paths)
    p.only(0)
    p.play(0)
    assert np.allclose(p.run(0.3)[0][1000:], 0.25, atol=1e-3)
    newer = folder / "new.wav"
    sf.write(str(newer), np.tile([0.5, -0.5], (2 * RATE, 1)), RATE, subtype="PCM_16")
    os.replace(newer, paths[0])  # as the helper does
    assert np.allclose(p.run(0.3)[0][1000:], 0.25, atol=1e-3)  # the song in hand plays on
    p.use(stems=paths)  # and the app's next song has the new sound
    p.run(0.3)
    assert np.allclose(p.run(0.3)[0], 0.5, atol=1e-3)
    p.destroy()
