"""Tests the Python helper the way the app uses it: over its two pipes."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(tempfile.mkdtemp())
os.environ.update(SSZ_SUPPORT=str(ROOT / "support"), SSZ_OUTPUT=str(ROOT / "out"),
                  SSZ_ENGINE="fake", SSZ_FAKE_DELAY="0.02")

import numpy as np
import pytest
import soundfile as sf

from stemsplitterz import STEMS, audio, beats, timeline
from stemsplitterz.jobs import safe_name

RATE = 44100


class App:
    """Stands in for StemSplitterZ.app."""

    def __init__(self):
        path = str(Path(__file__).resolve().parent.parent / "helper")
        self.process = subprocess.Popen([sys.executable, "-m", "stemsplitterz", "helper"], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, cwd="/", env={**os.environ, "PYTHONPATH": path})
        self.number = 0

    def ask(self, method, **params):
        self.number += 1
        self.process.stdin.write(json.dumps({"id": self.number, "method": method, "params": params}).encode() + b"\n")
        self.process.stdin.flush()
        reply = json.loads(self.process.stdout.readline())
        assert reply["id"] == self.number
        return reply.get("result", {"error": reply.get("error")})

    def split(self, path):
        job = self.ask("split", path=str(path))
        while job.get("state") in ("waiting", "working"):
            time.sleep(0.03)
            job = self.ask("job", id=job["id"])
        return job


@pytest.fixture(scope="module")
def app():
    app = App()
    yield app
    app.process.stdin.close()
    assert app.process.wait(timeout=10) == 0  # goes away with the app


def tone(path, seconds=2.0, rate=RATE, channels=2, **kw):
    t = np.arange(int(seconds * rate)) / rate
    data = np.stack([0.5 * np.sin(2 * np.pi * 440 * t)] * channels, axis=1)
    sf.write(str(path), data, rate, **kw)
    return path


@pytest.mark.parametrize("ext", ["wav", "flac", "ogg", "aiff", "mp3"])
def test_formats(tmp_path, ext):
    x = audio.load(tone(tmp_path / f"a.{ext}"))
    assert x.shape[0] == 2 and abs(x.shape[1] - 2 * RATE) < 3000


@pytest.mark.parametrize("rate", [22050, 48000, 96000])
def test_resampling_keeps_pitch_and_length(tmp_path, rate):
    x = audio.load(tone(tmp_path / "a.wav", rate=rate))
    assert abs(x.shape[1] - 2 * RATE) <= 2
    assert abs(np.argmax(np.abs(np.fft.rfft(x[0]))) / 2 - 440) < 1


@pytest.mark.parametrize("channels", [1, 6])
def test_channels_become_stereo(tmp_path, channels):
    assert audio.load(tone(tmp_path / "a.wav", channels=channels)).shape[0] == 2


def test_m4a(tmp_path):
    wav, m4a = tone(tmp_path / "a.wav"), tmp_path / "a.m4a"
    if shutil.which("afconvert"):
        subprocess.run(["afconvert", "-f", "m4af", "-d", "aac", wav, m4a], check=True)
    elif shutil.which("ffmpeg"):
        subprocess.run(["ffmpeg", "-v", "error", "-i", wav, m4a], check=True)
    else:
        pytest.skip("no AAC encoder")
    assert abs(audio.load(m4a).shape[1] - 2 * RATE) < 5000


def test_bad_inputs(tmp_path):
    def code(path):
        with pytest.raises(audio.StemError) as e:
            audio.load(path)
        return e.value.code
    (tmp_path / "a.mp3").write_bytes(b"not audio" * 99)
    (tmp_path / "a.txt").write_text("x")
    assert code(tmp_path / "a.mp3") == "unreadable"
    assert code(tmp_path / "a.txt") == "format"
    assert code(tone(tmp_path / "e.wav", 0)) == "empty"
    assert code(tone(tmp_path / "l.wav", audio.MAX_SECONDS + 1, rate=8000)) == "too_long"


def test_names():
    assert safe_name("../../etc/passwd.mp3") == "passwd"
    assert safe_name("AC/DC: Live?.wav") == "DC Live"
    assert safe_name("...") == "Song"


def test_silence_has_no_beats():
    from stemsplitterz import beats
    assert beats.detect({"drums": np.zeros((2, RATE * 5)), "bass": np.zeros((2, RATE * 5))})["beats"] == []


def drum_loop(path, bpm=120, seconds=20):
    rng, n = np.random.default_rng(0), int(seconds * RATE)
    out, beats = np.zeros(n), np.arange(0.5, seconds - 0.3, 60 / bpm)
    t = np.arange(int(0.15 * RATE)) / RATE
    for i, b in enumerate(beats):
        hit = np.sin(2 * np.pi * 60 * t) if i % 2 == 0 else 0.5 * rng.normal(size=len(t))
        k = int(b * RATE)
        out[k:k + len(t)] += 0.6 * hit * np.exp(-t * 30)
    sf.write(str(path), np.stack([out, out], 1), RATE)
    return beats


def chord_song(path, names, seconds=2.0):
    """Plucked chords with overtones, a bass root, and a drum on every beat."""
    n = int(seconds * RATE)
    t = np.arange(n) / RATE
    rng, out = np.random.default_rng(0), []
    for root, tones in names:
        tone = lambda m, a: sum(a * 0.6 ** k * np.sin(2 * np.pi * (k + 1) * 440 * 2 ** ((m - 69) / 12) * t)
                                for k in range(5)) * np.exp(-t)
        block = tone(36 + root, 0.3) + sum(tone(60 + (root + x) % 12, 0.1) for x in tones)
        for b in range(4):
            k = b * n // 4
            block[k:k + 2000] += rng.normal(0, 0.2, 2000) * np.exp(-np.arange(2000) / 300)
        out.append(block)
    x = np.concatenate(out)
    sf.write(str(path), np.stack([x, x], 1) * 0.8, RATE)


@pytest.mark.skipif(sys.platform == "win32", reason="macOS's say; the stand-in is a shell script")
def test_say_command(tmp_path, monkeypatch):
    """A stand-in for macOS's `say`, checking exactly what we hand it."""
    from stemsplitterz import voice
    log = tmp_path / "log"
    fake = tmp_path / "say"
    fake.write_text(f"""#!/bin/bash
if [ "$1" = -v ]; then echo "Damayanti           id_ID    # Halo"; echo "Albert   en_US  # Hi"; exit; fi
echo "$@ | $(cat)" >> {log}
cp {tone(tmp_path / 'said.wav', 0.5, 22050, 1)} "$2"
""")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    voice._voice.cache_clear()
    sound = voice.speak("-v [[rate 9]] Reff", "id")
    voice.speak("-v [[rate 9]] Reff", "id")
    assert abs(len(sound) - RATE / 2) < 200
    lines = log.read_text().splitlines()
    assert len(lines) == 1 and lines[0].endswith("-v Damayanti | -v  rate 9  Reff")
    voice._voice.cache_clear()



def test_split_and_mix(app, tmp_path):
    src = tone(tmp_path / "Lagu Baru ♪.wav", 3)
    job = app.split(src)
    assert job["state"] == "done" and src.exists()  # the person's own file stays
    song = app.ask("song", song=job["song"])
    folder = Path(song["folder"])
    assert {p.name for p in folder.glob("*.wav")} == {f"{s}.wav" for s in STEMS}
    total = sum(sf.read(str(folder / f"{s}.wav"))[0] for s in STEMS)
    assert np.abs(total - sf.read(str(src))[0]).max() < 1e-3
    assert song["seconds"] == 3 and [len(p) for p in song["peaks"]] == [800] * 6 + [0, 0] and not song["kick"] and not song["lead"]
    assert app.ask("songs")[0]["song"] == job["song"]
    files = app.ask("practice", song=job["song"], speed=100, key=0)["files"]
    assert files == [str(folder / f"{s}.wav") for s in STEMS] + ["", ""]  # no kick or lead of its own yet

    mix = dict(song=job["song"], click=0, cue=0, speed=100, key=0, routes={}, lang="en")
    made = app.ask("save_mix", gains=[1, 1, 0, 1, 1, 1], **mix)
    assert made == "mix without vocals.wav"
    vocals = sf.read(str(folder / "vocals.wav"))[0]
    assert np.abs(sf.read(str(folder / made))[0] + vocals - total).max() < 1e-3
    assert app.ask("save_mix", gains=[0] * 6, **mix) == {"error": "silent_mix"}
    assert app.split(src)["song"] == job["song"] + " 2"


def test_cancel_and_failures(app, tmp_path):
    job = app.ask("split", path=str(tone(tmp_path / "c.wav")))
    app.ask("cancel", id=job["id"])
    while job["state"] in ("waiting", "working"):
        job = app.ask("job", id=job["id"])
    assert job["state"] == "cancelled" and not (ROOT / "out" / "c").exists()
    (tmp_path / "bad.mp3").write_bytes(b"junk" * 50)
    assert app.split(tmp_path / "bad.mp3")["error"] == "unreadable"
    assert app.split(tmp_path / "gone.mp3")["error"] == "unreadable"
    assert app.split(tmp_path / "x.txt")["error"] == "format"
    assert app.ask("song", song="../support") == {"error": "not_found"}
    assert app.ask("_private") == app.ask("song", nme=1) == {"error": "bad_request"}
    app.process.stdin.write(b"not json\n")
    assert app.ask("hello")["max_minutes"] == 10


def test_beats_cues_and_outputs(app, tmp_path):
    truth = drum_loop(tmp_path / "Stage.wav")
    assert app.split(tmp_path / "Stage.wav")["state"] == "done"
    edit = lambda action, **k: app.ask("edit", song="Stage", action=action, **k)
    line = app.ask("view", song="Stage")
    assert max(min(abs(b - t) for b in line["beats"]) for t in truth) < 0.02 and abs(line["bpm"] - 120) < 1
    assert abs(edit("double")["bpm"] - 240) < 2 and edit("half")["beats"] == line["beats"]
    one = edit("beat_one", at=truth[5] - 0.02)
    assert abs(one["beats"][one["downbeat"]] - truth[5]) % 2 < 0.02 or abs(one["beats"][one["downbeat"]] - truth[1]) < 0.02
    # Very close to the current beat 1: the grid moves so beat 1 is exactly there, keeping its tempo.
    first = one["beats"][one["downbeat"]]
    nudged = edit("beat_one", at=first - 0.03 - 0.01)  # the app sends the playhead; edits add EDGE
    assert abs(nudged["beats"][nudged["downbeat"]] - (first - 0.03)) < 0.001
    assert nudged["bpm"] == one["bpm"] and len(nudged["beats"]) >= len(one["beats"]) - 1
    back = edit("beat_one", at=first - 0.01)
    assert abs(back["beats"][back["downbeat"]] - first) < 0.001
    assert edit("meter", per_bar=3)["per_bar"] == 3
    assert edit("detect_beats")["per_bar"] == 3  # chosen by hand: kept when the beats are found again
    edit("meter", per_bar=4)

    edit("add_cue", at=truth[16] - 0.1, word="Bagian")
    cues = edit("add_cue", at=truth[4] + 0.1, word="Bagian")["cues"]
    assert [c["name"] for c in cues] == ["Bagian 2", "Bagian 1"] and abs(cues[1]["t"] - truth[16]) < 0.02
    assert len(edit("add_cue", at=truth[4])["cues"]) == 2  # not twice on one beat
    edit("remove_cue", index=0)
    assert [c["name"] for c in edit("rename_cue", index=0, name=" Reff ")["cues"]] == ["Reff"]
    assert edit("rename_cue", index=0, name="  ")["cues"][0]["name"] == "Reff"
    assert abs(edit("detect_beats", bpm=61)["bpm"] - 60) < 1
    assert edit("detect_beats")["cues"][0]["name"] == "Reff"

    made = app.ask("save_mix", song="Stage", gains=[1] * 6, click=1, cue=1, speed=100, key=0,
                   routes={"click": [3, 4], "cue": [3, 4]}, lang="en")
    x, source = sf.read(str(ROOT / "out" / "Stage" / made))[0], sf.read(str(tmp_path / "Stage.wav"))[0]
    assert x.shape[1] == 4
    scale = np.abs(x[:, 0]).max() / np.abs(source[:, 0]).max()
    assert np.abs(x[:, 0] - source[:len(x), 0] * scale).max() < 2e-3
    spoken = int((truth[16] - 2 + 0.08) * RATE)
    assert np.abs(x[spoken:spoken + 8000, 2]).max() > 0.1

    app.ask("save_settings", change={"routes": {"click": [1]}, "lang": "id", "device": "abc"})
    assert app.ask("hello")["settings"] == {"lang": "id", "routes": {"click": [1]}, "device": "abc",
                                            "model": "htdemucs_6s", "kick": False, "lead": False}
    assert app.ask("save_settings", change={"routes": {"tuba": [1]}}) == {"error": "bad_request"}


def test_chords_speed_and_key(app, tmp_path):
    song = [(0, (0, 4, 7)), (7, (0, 4, 7)), (9, (0, 3, 7)), (5, (0, 4, 7))] * 3  # C G Am F
    chord_song(tmp_path / "Akor.wav", song)
    assert app.split(tmp_path / "Akor.wav")["state"] == "done"
    line = app.ask("view", song="Akor")
    assert [c["name"] for c in line["cells"] if c["fresh"] and c["name"] != "–"][-4:] == ["C", "G", "Am", "F"]
    assert (line["key_letter"], line["key_mode"]) == ("C", "major")
    up = app.ask("view", song="Akor", key=3)
    assert [c["name"] for c in up["cells"] if c["fresh"] and c["name"] != "–"][-4:] == ["E♭", "B♭", "Cm", "A♭"]

    edit = lambda action, **k: app.ask("edit", song="Akor", action=action, **k)
    first = [c["name"] for c in line["chords"]].index("G")
    at = line["chords"][first]["t"]
    # typed in the transposed key, stored in the song's own
    assert edit("set_chord", at=at, key=2, root=9, kind="7")["chords"][first]["name"] == "A7"
    assert app.ask("view", song="Akor")["chords"][first]["name"] == "G7"
    more = edit("new_chord", at=at + 1.0)
    assert len(more["chords"]) == len(line["chords"]) + 1
    assert len(edit("remove_chord", at=at + 1.1)["chords"]) == len(line["chords"])
    assert edit("set_chord", at=at, root=1, kind="<b>") == {"error": "bad_request"}
    assert edit("detect_chords")["chords"] == line["chords"]

    while (state := app.ask("practice", song="Akor", speed=75, key=2))["state"] == "working":
        time.sleep(0.1)
    assert state["state"] == "ready" and len(state["files"]) == 8
    slow = [sf.read(f)[0] for f in state["files"] if f]  # "" for the kick this song has not got
    assert all(abs(len(x) - len(song) * 2 * RATE / 0.75) < 50 for x in slow)
    piece = sum(x[:, 0] for x in slow[1:])[int(0.8 * RATE):int(2.4 * RATE)]
    freqs = np.fft.rfftfreq(len(piece), 1 / RATE)
    size = np.abs(np.fft.rfft(piece * np.hanning(len(piece)))) * (freqs < 100)
    assert abs(freqs[size.argmax()] - 73.42) < 1  # bass C, two semitones up: D
    assert app.ask("practice", song="Akor", speed=10, key=0) == {"error": "bad_request"}


def test_guitar_shapes_are_the_named_chords():
    from stemsplitterz.chords import QUALITIES
    strings = (4, 9, 2, 7, 11, 4)
    for root in range(12):
        for kind, (tones, _) in QUALITIES.items():
            frets = timeline.guitar_shape(root, kind)
            played = [(s + f) % 12 for s, f in zip(strings, frets) if f >= 0]
            want = {(root + t) % 12 for t in tones}
            missing = want - set(played)
            assert set(played) <= want and played[0] == root, (root, kind)
            assert not missing or (root, kind) == (0, "7")  # the usual open C7 has no fifth


def test_spoken_cue_file_is_what_the_engine_reads(app):
    path = app.ask("voice", text="Chorus", lang="en")
    info = sf.info(path)
    assert (info.samplerate, info.channels, info.subtype) == (RATE, 1, "PCM_16")


def test_joins_are_smooth_even_when_runs_disagree(tmp_path):
    from stemsplitterz import progressive
    seconds = 47
    t = np.arange(seconds * RATE) / RATE
    mix = np.stack([np.sin(2 * np.pi * 0.5 * t)] * 2).astype(np.float32) * 0.5
    run = progressive.Run(str(tmp_path / "p"), mix)
    windows = []

    def separate(window, step):
        # Each run is off by a different small amount, as a real model can be near edges.
        windows.append(window.shape[1])
        off = 0.02 * (len(windows) % 3 - 1)
        step(1.0)
        return {s: window * (i + 1) / 21 + off for i, s in enumerate(STEMS)}

    seen = []
    run.go(separate, lambda ready, f: seen.append(ready) if ready else None, lambda: None)
    assert all(seen[-1]) and len(windows) == 3  # one quick cell, then three, then the last
    assert windows[0] == int((progressive.CELL + progressive.MARGIN) * RATE)
    for view in run.views:
        # Without the crossfade the joins would jump by 0.02.
        assert np.abs(np.diff(view[:, 0])).max() < 0.0005
    total = sum(run.stems().values())
    assert np.abs(total - mix).max() < 0.13  # only the deliberate offsets


def test_next_run_follows_the_listener():
    from stemsplitterz.progressive import next_run
    ready = [True, False, False, False, False, False]
    assert next_run(ready, None, False) == (1, 3)
    assert next_run(ready, 4, False) == (4, 2)
    assert next_run([True] * 3 + [False, True, False], 4, False) == (5, 1)
    assert next_run([True, True, False, False], 1, False) == (2, 2)  # already heard: go on
    assert next_run([False] * 4, None, True) == (0, 1)
    assert next_run([True] * 4, 2, False) is None


def test_preview_while_splitting(app, tmp_path):
    src = drum_loop(tmp_path / "Pratinjau.wav", seconds=60)
    job = app.ask("split", path=str(tmp_path / "Pratinjau.wav"))
    orders, preview = [], None
    while job.get("state") in ("waiting", "working"):
        if job["preview"]:
            preview = job["preview"]
            if not orders:
                app.ask("focus", id=job["id"], seconds=52.0)  # someone jumps ahead
            if not orders or orders[-1] != preview["ready"]:
                orders.append(preview["ready"])
        time.sleep(0.02)
        job = app.ask("job", id=job["id"])
    assert job["state"] == "done" and preview["cell"] == 10.0 and preview["seconds"] == 60
    assert orders[0] == [True] + [False] * 5
    assert orders[1] == [True, False, False, False, False, True]  # the jump came next
    assert len(preview["peaks"]) == 6 and len(preview["peaks"][0]) == 800

    # the preview is a float WAV of the full length; its ready part matches the result
    info = sf.info(preview["files"][0])
    assert (info.subtype, info.frames, info.samplerate) == ("FLOAT", 60 * RATE, RATE)
    folder = Path(app.ask("song", song=job["song"])["folder"])
    early = sf.read(preview["files"][0], frames=5 * RATE)[0]
    final = sf.read(str(folder / "drums.wav"), frames=5 * RATE)[0]
    assert np.abs(early - final).max() < 1e-4
    total = sum(sf.read(str(folder / f"{s}.wav"))[0] for s in STEMS)
    assert np.abs(total - sf.read(str(tmp_path / "Pratinjau.wav"))[0]).max() < 1e-3

    # kept while the app may still play it, and tidied when the next song starts
    assert Path(preview["files"][0]).exists()
    app.split(tone(tmp_path / "next.wav", 2))
    assert not Path(preview["files"][0]).exists()


def test_recorded_cue_voice(app, tmp_path):
    drum_loop(tmp_path / "Voice.wav")
    assert app.split(tmp_path / "Voice.wav")["state"] == "done"
    folder = ROOT / "out" / "Voice"
    edit = lambda action, **k: app.ask("edit", song="Voice", action=action, **k)
    edit("add_cue", at=4.0, word="Bagian")
    edit("add_cue", at=12.0, word="Bagian")
    # A microphone take: silence, half a second of voice at 48 kHz, silence.
    rate = 48000
    t = np.arange(int(0.5 * rate)) / rate
    take = np.concatenate([np.zeros(rate // 2), 0.3 * np.sin(2 * np.pi * 300 * t), np.zeros(rate)])
    sf.write(str(tmp_path / "take.wav"), take, rate)
    line = app.ask("cue_voice", song="Voice", index=1, path=str(tmp_path / "take.wav"))
    name = line["cues"][1]["voice"]
    kept, kept_rate = sf.read(str(folder / ".ssz-voices" / name))
    assert kept_rate == RATE and 0.5 < len(kept) / RATE < 0.65 and abs(np.abs(kept).max() - 0.8) < 0.01
    assert "voice" not in line["cues"][0]
    assert edit("rename_cue", index=1, name="Reff")["cues"][1]["voice"] == name  # kept through edits
    assert edit("detect_beats")["cues"][1]["voice"] == name
    moved = edit("move_cue", index=1, t=2.5)["cues"]  # before the other cue now, exactly where asked
    assert [(c["t"], c["name"], c.get("voice")) for c in moved][0] == (2.5, "Reff", name)
    assert edit("move_cue", index=0, t=moved[1]["t"] + 0.01)["cues"] == moved  # not onto another cue
    assert edit("move_cue", index=0, t=12.0)["cues"][1]["voice"] == name

    made = app.ask("save_mix", song="Voice", gains=[0.001] * 6, click=0, cue=1, speed=100, key=0,
                   routes={}, lang="en")
    mix = sf.read(str(folder / made))[0][:, 0]
    heard = np.flatnonzero(np.abs(mix[8 * RATE:12 * RATE]) > 0.05)  # announced a bar before 0:12
    assert len(heard) and 0.45 < (heard[-1] - heard[0]) / RATE < 0.65  # the take, not the spoken name
    (folder / made).unlink()

    sf.write(str(tmp_path / "quiet.wav"), np.zeros(rate), rate)
    assert app.ask("cue_voice", song="Voice", index=1, path=str(tmp_path / "quiet.wav")) == {"error": "empty"}
    assert app.ask("cue_voice", song="Voice", index=5, path=str(tmp_path / "take.wav")) == {"error": "not_found"}
    again = app.ask("cue_voice", song="Voice", index=1, path=str(tmp_path / "take.wav"))["cues"][1]["voice"]
    assert again != name and not (folder / ".ssz-voices" / name).exists()  # the old take is gone
    assert "voice" not in app.ask("cue_voice", song="Voice", index=1, path="")["cues"][1]
    assert not list((folder / ".ssz-voices").glob("*.wav"))


def test_demix_puts_windows_back_together():
    from stemsplitterz.engine import demix
    rng = np.random.default_rng(3)
    gains = np.array([0.5, -1.0, 2.0])[:, None, None]
    calls = []

    def forward(pieces):  # a "model" with a known answer: three scaled copies
        calls.append(pieces.shape)
        return pieces[:, None] * gains[None]

    for length in (300, 1000, 1500, 2600, 12345):  # shorter than, equal to and much longer than a window
        mix = rng.normal(size=(2, length)).astype(np.float32)
        steps = []
        out = demix(mix, forward, 1000, 2, steps.append)
        assert out.shape == (3, 2, length)
        assert np.abs(out - mix[None] * gains).max() < 1e-4, length
        assert steps[0] == 0 and steps == sorted(steps) and steps[-1] < 1
    assert all(shape[1:] == (2, 1000) for shape in calls)


def test_bs_roformer_download_is_checked(tmp_path, monkeypatch):
    import hashlib
    from stemsplitterz import engine
    source = tmp_path / "host"
    source.mkdir()
    files = {"config.json": b"{}", "model.safetensors": bytes(range(256)) * 9000}
    for name, data in files.items():
        (source / name).write_bytes(data)
    monkeypatch.setattr(engine, "SW_URL", source.as_uri() + "/")
    monkeypatch.setattr(engine, "SW_DIR", tmp_path / "models")
    monkeypatch.setattr(engine, "SW_CHECKED", tmp_path / "models" / ".checked")
    monkeypatch.setattr(engine, "SW_FILES", {n: (len(d), hashlib.sha256(d).hexdigest()) for n, d in files.items()})
    (source / "model.safetensors").write_bytes(b"tampered" + files["model.safetensors"][8:])
    with pytest.raises(audio.StemError) as failed:
        engine.fetch_sw()
    assert failed.value.code == "model" and not engine.sw_ready()
    assert not list((tmp_path / "models").glob("*.part")) and not (tmp_path / "models" / "model.safetensors").exists()

    (source / "model.safetensors").write_bytes(files["model.safetensors"])
    seen = []
    engine.fetch_sw(seen.append)
    assert engine.sw_ready() and seen[-1] == 1.0 and seen == sorted(seen)
    assert (tmp_path / "models" / "model.safetensors").read_bytes() == files["model.safetensors"]
    (source / "model.safetensors").unlink()
    engine.fetch_sw()  # already there: nothing is fetched

    monkeypatch.setattr(engine, "SW_URL", "http://127.0.0.1:9/")  # nothing listens there
    (tmp_path / "models" / ".checked").unlink()
    (tmp_path / "models" / "config.json").unlink()
    with pytest.raises(audio.StemError) as failed:
        engine.fetch_sw()
    assert failed.value.code == "model"


def test_choosing_the_splitting_model(app, tmp_path):
    hello = app.ask("hello")
    assert [m["id"] for m in hello["models"]] == ["htdemucs_6s", "bs-roformer-sw", "lead-rhythm", "drumsep", "notes"]
    assert hello["settings"]["model"] == "htdemucs_6s"
    assert app.ask("save_settings", change={"model": "nonsense"}) == {"error": "bad_request"}
    assert app.ask("save_settings", change={"model": "bs-roformer-sw"})["model"] == "bs-roformer-sw"
    drum_loop(tmp_path / "Quality.wav", seconds=8)
    assert app.split(tmp_path / "Quality.wav")["state"] == "done"
    app.ask("save_settings", change={"model": "htdemucs_6s"})
    assert app.ask("hello")["settings"]["model"] == "htdemucs_6s"


def test_click_keeps_the_drums_beat_through_a_bass_intro():
    """Even eighths in a bass line fit the beat and the half beat alike. Leaning on the "and",
    then going quiet before the drums come in, used to slide the intro's click half a beat."""
    from stemsplitterz import beats
    rate, beat, seconds = RATE, 60 / 134, 70
    t = np.arange(int(0.25 * rate)) / rate
    note = np.sin(2 * np.pi * 82 * t) * np.exp(-t * 8) * np.minimum(1, (0.25 - t) / 0.08) * 0.4
    s = np.arange(int(0.12 * rate)) / rate
    kick = np.sin(2 * np.pi * 55 * s) * np.exp(-s * 30)
    snare = np.random.default_rng(0).normal(size=len(s)) * np.exp(-s * 40) * 0.5
    drums, bass = np.zeros(seconds * rate), np.zeros(seconds * rate)

    def put(x, at, sound):
        k = int(at * rate)
        x[k:k + len(sound)] += sound[:len(x) - k]

    truth = np.arange(0.5, seconds - 0.5, beat)
    for i, b in enumerate(truth):
        quiet = 0.15 if 18 <= b < 30 else 1
        lean = 1.15 if b < 18 else 1
        put(bass, b, note * quiet)
        put(bass, b + beat / 2, note * quiet * lean)
        if b >= 45:
            put(drums, b, kick if i % 2 == 0 else snare)
    found = np.array(beats.detect({"drums": drums, "bass": bass, "other": np.zeros_like(bass)})["beats"])
    error = [min(abs(found - b)) for b in truth[2:-2]]
    assert max(error) < 0.02  # not 0.22, half a beat


def test_click_follows_the_kick_not_open_hi_hats():
    """Synthwave and disco put a loud open hi-hat on every "and". When the hats come in after a
    kick-only intro, the click used to move onto them, half a beat off, for the rest of the song."""
    from stemsplitterz import beats
    rate, beat, seconds = RATE, 60 / 114, 75
    rng = np.random.default_rng(5)
    s = np.arange(int(0.15 * rate)) / rate
    kick = np.sin(2 * np.pi * 50 * s * (1 + 2 * np.exp(-s * 40))) * np.exp(-s * 18)
    hat = rng.normal(size=len(s)) * np.exp(-s * 12) * 0.9  # open: long and bright
    bass_note = np.sin(2 * np.pi * 55 * s) * np.exp(-s * 6) * 0.3
    drums, bass = np.zeros(seconds * rate), np.zeros(seconds * rate)

    def put(x, at, sound):
        k = int(at * rate)
        x[k:k + len(sound)] += sound[:len(x) - k]

    truth = np.arange(0.5, seconds - 0.5, beat)
    for b in truth:  # a kick-only intro, then open hats on the "and" and even bass eighths
        put(drums, b, kick)
        if b >= 30:
            put(drums, b + beat / 2, hat)
            put(bass, b, bass_note)
            put(bass, b + beat / 2, bass_note)
    found = np.array(beats.detect({"drums": drums, "bass": bass, "other": np.zeros_like(bass)})["beats"])
    error = np.array([min(abs(found - b)) for b in truth[2:-2]])
    assert error.max() < 0.03, f"{(error > 0.03).mean():.0%} of clicks off the kick"


def guitars(seconds=16, wide=True, lead_pan=0.0, seed=0):
    """A stereo guitar stem with a known answer: a rhythm part played twice (slightly different
    timing, tuning and tone) and panned left and right, and a single-take lead melody."""
    rng, rate = np.random.default_rng(seed), RATE
    n, t = seconds * rate, np.arange(int(0.45 * rate)) / rate

    def strum(freqs, r):
        return sum(np.sin(2 * np.pi * f * h * t + r.uniform(0, 6.3)) / h ** 1.2
                   for f in freqs for h in range(1, 9)) * np.exp(-t * 2.5)

    takes = []
    for take in range(2):
        r, x = np.random.default_rng(seed * 10 + take + 1), np.zeros(n)
        for at in np.arange(0, seconds - 0.5, 0.25):
            chord = np.array([(110, 164.8, 220), (98, 146.8, 196)][int(at // 2) % 2]) * (1 + r.normal(0, 0.0015))
            k = max(0, int((at + r.normal(0, 0.008)) * rate))
            note = strum(chord, r)
            x[k:k + len(note)] += note[:n - k]
        takes.append(np.tanh(4 * 0.35 * x))
    lead, at = np.zeros(n), 3.0
    while at < seconds - 1:
        d = rng.choice([0.25, 0.5])
        tt = np.arange(int(d * rate)) / rate
        phase = 2 * np.pi * np.cumsum(rng.choice([440, 494, 523, 587, 659]) * (1 + 0.006 * np.sin(2 * np.pi * 5.5 * tt))) / rate
        note = sum(np.sin(h * phase) / h ** 1.1 for h in range(1, 10)) * np.exp(-tt * 1.2)
        lead[int(at * rate):int(at * rate) + len(note)] += note
        at += d
    lead = np.tanh(5 * 0.5 * lead) * 0.8
    rhythm = np.stack([takes[0] + 0.12 * takes[1], takes[1] + 0.12 * takes[0]]) if wide else np.stack([takes[0]] * 2)
    pan = (lead_pan + 1) * np.pi / 4
    lead = np.stack([lead * np.cos(pan), lead * np.sin(pan)]) * np.sqrt(2)
    return (rhythm + lead).astype(np.float32), lead, rhythm


def test_guitar_splits_into_lead_and_rhythm():
    from stemsplitterz import guitar

    def sdr(ref, est):
        return 10 * np.log10((ref ** 2).sum() / ((ref - est) ** 2).sum())

    stem, lead, rhythm = guitars()
    found_lead, found_rhythm, found = guitar.split(stem)
    assert np.abs(found_lead + found_rhythm - stem).max() < 1e-5  # nothing lost
    assert sdr(lead, found_lead) > 6 and sdr(rhythm, found_rhythm) > 8, (sdr(lead, found_lead), sdr(rhythm, found_rhythm))
    mid = np.repeat(stem.mean(0, keepdims=True), 2, 0)
    assert sdr(lead, found_lead) > sdr(lead, mid) + 5  # far better than plain mid/side
    assert found["suitable"] and found["reason"] == ""
    assert guitar.split(guitars(wide=False)[0])[2]["reason"] == "mono"
    assert guitar.split(guitars(lead_pan=0.7)[0])[2]["reason"] == "lead_side"


def split_guitar(app, song, by):
    """Starts a guitar split and waits for it, as the app does."""
    job = app.ask("split_guitar", song=song, by=by)
    while job.get("state") == "working":
        time.sleep(0.1)
        job = app.ask("guitar_status", song=song)
    return job


def test_split_guitar_in_the_studio(app, tmp_path):
    drum_loop(tmp_path / "Riff.wav", seconds=12)
    assert app.split(tmp_path / "Riff.wav")["state"] == "done"
    folder = ROOT / "out" / "Riff"
    assert app.ask("song", song="Riff")["guitar_split"] is None
    assert app.ask("guitar_status", song="Riff")["state"] == "none"
    slow = app.ask("practice", song="Riff", speed=90, key=0)  # a speed rendered before the split
    while slow["state"] == "working":
        time.sleep(0.2)
        slow = app.ask("practice", song="Riff", speed=90, key=0)
    assert slow["files"][7] == ""
    whole = guitars(seconds=12)[0].T
    sf.write(str(folder / "guitar.wav"), whole, RATE, subtype="PCM_24")  # a real guitar picture
    whole = sf.read(str(folder / "guitar.wav"), dtype="float32")[0]

    # By the stereo mix: lead.wav is the lead, guitar.wav the rhythm; they add back up to the guitar.
    job = split_guitar(app, "Riff", "stereo")
    found = job["result"]
    assert job["state"] == "done" and found["suitable"] and found["method"] == "stereo"
    lead, rhythm = (sf.read(str(folder / f"{n}.wav"), dtype="float32")[0] for n in ("lead", "guitar"))
    assert np.abs(lead + rhythm - whole).max() < 1e-4
    song = app.ask("song", song="Riff")
    assert song["guitar_split"] == found and song["lead"] and len(song["peaks"][7]) == 800
    now = app.ask("practice", song="Riff", speed=100, key=0)
    assert now["files"][7].endswith("lead.wav") and now["files"][3].endswith("guitar.wav")
    slow = app.ask("practice", song="Riff", speed=90, key=0)
    started = time.time()
    while slow["state"] != "ready" and time.time() - started < 60:  # rendered anew, not the old ones
        time.sleep(0.2)
        slow = app.ask("practice", song="Riff", speed=90, key=0)
    assert slow["files"][7] and sf.info(slow["files"][7]).frames > sf.info(now["files"][7]).frames

    # Split again, with the model: from the whole guitar again, not the last rhythm.
    job = split_guitar(app, "Riff", "model")
    assert job["state"] == "done" and job["result"]["method"] == "model"
    lead, rhythm = (sf.read(str(folder / f"{n}.wav"), dtype="float32")[0] for n in ("lead", "guitar"))
    assert np.abs(lead - 0.3 * whole).max() < 1e-3 and np.abs(lead + rhythm - whole).max() < 1e-4

    # A song split with the old Both/Lead/Rhythm switch: its two files become the two stems.
    (folder / "lead.wav").replace(folder / "guitar-lead.wav")
    sf.write(str(folder / "guitar-rhythm.wav"), rhythm, RATE, subtype="PCM_24")
    sf.write(str(folder / "guitar.wav"), whole, RATE, subtype="PCM_24")
    song = app.ask("song", song="Riff")
    assert song["lead"] and not (folder / "guitar-lead.wav").exists() and not (folder / "guitar-rhythm.wav").exists()
    assert np.abs(sf.read(str(folder / "guitar.wav"), dtype="float32")[0] - rhythm).max() < 1e-4

    assert app.ask("split_guitar", song="Riff", by="nonsense") == {"error": "bad_request"}

    # With the setting on, a new song gets its lead by itself, after it is finished.
    assert app.ask("save_settings", change={"lead": True})["lead"] is True
    drum_loop(tmp_path / "Solo.wav", seconds=8)
    assert app.split(tmp_path / "Solo.wav")["state"] == "done"
    assert app.ask("guitar_status", song="Solo")["state"] in ("working", "done")  # already started
    job = app.ask("guitar_status", song="Solo")
    while job["state"] == "working":
        time.sleep(0.05)
        job = app.ask("guitar_status", song="Solo")
    assert job["state"] == "done" and job["result"]["method"] == "model" and (ROOT / "out" / "Solo" / "lead.wav").is_file()
    app.ask("save_settings", change={"lead": False})

    silent = ROOT / "out" / "Solo"
    (silent / "lead.wav").unlink()
    sf.write(str(silent / "guitar.wav"), np.zeros((RATE, 2)), RATE)
    assert app.ask("split_guitar", song="Solo", by="stereo") == {"error": "empty"}

def test_kick_is_split_off_the_drums(app, tmp_path):
    def wait_kick(song):
        job = app.ask("kick_status", song=song)
        started = time.time()
        while job["state"] == "working" and time.time() - started < 30:
            time.sleep(0.05)
            job = app.ask("kick_status", song=song)
        return job

    drum_loop(tmp_path / "Old.wav", seconds=10)
    assert app.split(tmp_path / "Old.wav")["state"] == "done"  # the setting is off: six stems, as before
    old = ROOT / "out" / "Old"
    assert not (old / "kick.wav").exists() and app.ask("kick_status", song="Old")["state"] == "none"
    files = app.ask("practice", song="Old", speed=100, key=0)["files"]
    assert len(files) == 8 and files[6:] == ["", ""]  # the engine's kick and lead slots stay silent
    whole = sf.read(str(old / "drums.wav"), dtype="float32")[0]

    # An older song gets its kick on request: kick + drums add back up to the old drums.
    assert app.ask("split_kick", song="Old")["state"] in ("working", "done")
    assert wait_kick("Old")["state"] == "done"
    kick, kit = (sf.read(str(old / f"{n}.wav"), dtype="float32")[0] for n in ("kick", "drums"))
    assert np.abs(kick + kit - whole).max() < 1e-4 and np.abs(kick - 0.4 * whole).max() < 1e-4  # the test double's kick
    song = app.ask("song", song="Old")
    assert song["kick"] and len(song["peaks"]) == 8 and len(song["peaks"][6]) == 800
    assert app.ask("split_kick", song="Old")["state"] == "done"  # never split twice
    assert np.abs(sf.read(str(old / "drums.wav"), dtype="float32")[0] - kit).max() == 0
    files = app.ask("practice", song="Old", speed=100, key=0)["files"]
    assert files[6].endswith("kick.wav") and files[0].endswith("drums.wav")
    slow = app.ask("practice", song="Old", speed=90, key=2)
    while slow["state"] == "working":
        time.sleep(0.1)
        slow = app.ask("practice", song="Old", speed=90, key=2)
    assert slow["files"][6] and sf.info(slow["files"][6]).frames > sf.info(files[6]).frames  # rendered too
    assert len(app.ask("wave", song="Old")["peaks"][6]) > 0
    beat = app.ask("edit", song="Old", action="detect_beats")  # still found in the whole kit
    assert abs(beat["bpm"] - 120) < 1

    made = app.ask("save_mix", song="Old", gains=[0, 0, 0, 0, 0, 0, 1, 0], click=0, cue=0, speed=100, key=0,
                   routes={"kick": [3, 4]}, lang="en")
    mix = sf.read(str(old / made))[0]
    assert mix.shape[1] == 4 and np.abs(mix[:, :2]).max() == 0 and np.abs(mix[:, 2:]).max() > 0.01  # kick alone, on 3-4
    (old / made).unlink()

    # With the setting on, a new song gets its kick by itself, after it is finished.
    assert app.ask("save_settings", change={"kick": True})["kick"] is True
    drum_loop(tmp_path / "New.wav", seconds=10)
    assert app.split(tmp_path / "New.wav")["state"] == "done"
    # Asked right after "done", as the app does: the kick job is already there, never "none".
    assert app.ask("kick_status", song="New")["state"] in ("working", "done")
    assert wait_kick("New")["state"] == "done" and (ROOT / "out" / "New" / "kick.wav").is_file()
    app.ask("save_settings", change={"kick": False})


def test_tone_clip_export(app, tmp_path):
    drum_loop(tmp_path / "Clip.wav", seconds=30)
    assert app.split(tmp_path / "Clip.wav")["state"] == "done"
    folder = ROOT / "out" / "Clip"
    guitar = sf.read(str(folder / "guitar.wav"), dtype="float32")[0]
    target = tmp_path / "clips" / "Clip - Guitar.wav"
    target.parent.mkdir()
    saved = app.ask("export_clip", song="Clip", stem="guitar", start=4.0, end=14.0, path=str(target))
    assert saved == str(target)
    clip, rate = sf.read(saved, dtype="float32")
    info = sf.info(saved)
    assert rate == RATE and info.subtype == "PCM_24" and info.channels == 2 and abs(len(clip) - 10 * RATE) <= 1
    assert np.abs(clip - guitar[4 * RATE:4 * RATE + len(clip)]).max() < 1e-4  # the stem itself, from 0:04
    assert not list(target.parent.glob(".*.part.wav"))
    # For an audio search (dragged to TONE3000): mono at 48 kHz, still 24-bit and 10 s long.
    found = app.ask("export_clip", song="Clip", stem="guitar", start=4.0, end=14.0, path=str(target), search=True)
    info = sf.info(found)
    assert info.samplerate == 48000 and info.channels == 1 and info.subtype == "PCM_24" and abs(info.duration - 10) < 0.01
    ask = lambda **k: app.ask("export_clip", song="Clip", **{"stem": "guitar", "start": 4.0, "end": 14.0, "path": str(target), **k})
    assert ask(end=7.0) == {"error": "bad_request"}  # shorter than 5 s
    assert ask(end=30.0) == {"error": "bad_request"}  # longer than 20 s
    assert ask(start=25.0, end=40.0) == {"error": "bad_request"}  # past the end
    assert ask(path=str(tmp_path / "x.mp3")) == {"error": "bad_request"}
    assert ask(path=str(tmp_path / "missing" / "x.wav")) == {"error": "bad_request"}
    assert ask(stem="kick") == {"error": "not_found"}  # no kick of its own
    assert ask(stem="../../x") == {"error": "not_found"}


def test_song_remembers_the_url_it_came_from(app, tmp_path):
    drum_loop(tmp_path / "Local.wav", seconds=4)
    assert app.split(tmp_path / "Local.wav")["state"] == "done"
    assert app.ask("song", song="Local")["url"] is None  # a file of your own: no page
    from stemsplitterz.jobs import Studio
    studio = Studio.__new__(Studio)
    studio.engine = type("Engine", (), {"label": "test"})()
    mono = np.zeros((2, RATE * 3), np.float32)
    name = studio._save("From The Web", {s: mono for s in STEMS}, lambda f: None, "https://www.youtube.com/watch?v=abc")
    assert app.ask("song", song=name)["url"] == "https://www.youtube.com/watch?v=abc"


def test_kick_and_lead_are_planned_when_a_song_is_split(app, tmp_path):
    """Only a song split with the choices on gets its kick or lead by itself (again if cut short);
    songs made before never start splitting when they are opened."""
    drum_loop(tmp_path / "Before.wav", seconds=4)
    assert app.split(tmp_path / "Before.wav")["state"] == "done"
    assert app.ask("song", song="Before")["planned"] == []
    app.ask("save_settings", change={"kick": True, "lead": True})
    drum_loop(tmp_path / "After.wav", seconds=4)
    assert app.split(tmp_path / "After.wav")["state"] == "done"
    assert app.ask("song", song="After")["planned"] == ["kick", "lead"]
    assert app.ask("song", song="Before")["planned"] == []  # turning the choices on later does not touch it
    app.ask("save_settings", change={"kick": False, "lead": False})
    for song in ("After",):  # let its background splits finish before the next test
        for status in ("kick_status", "guitar_status"):
            while app.ask(status, song=song)["state"] == "working":
                time.sleep(0.05)


def test_merge_lead_and_rhythm_back_into_one_guitar(app, tmp_path):
    drum_loop(tmp_path / "Merge.wav", seconds=8)
    assert app.split(tmp_path / "Merge.wav")["state"] == "done"
    folder = ROOT / "out" / "Merge"
    sf.write(str(folder / "guitar.wav"), guitars(seconds=8)[0].T, RATE, subtype="PCM_24")
    whole = sf.read(str(folder / "guitar.wav"), dtype="float32")[0]
    assert app.ask("merge_guitar", song="Merge") == {"merged": False}  # nothing to merge yet
    assert split_guitar(app, "Merge", "model")["state"] == "done"
    assert app.ask("song", song="Merge")["lead"]
    assert app.ask("merge_guitar", song="Merge") == {"merged": True}
    assert np.abs(sf.read(str(folder / "guitar.wav"), dtype="float32")[0] - whole).max() < 1e-5  # the whole guitar again
    assert not (folder / "lead.wav").exists() and not (folder / ".ssz-guitar.json").exists()
    song = app.ask("song", song="Merge")
    assert not song["lead"] and song["guitar_split"] is None and "lead" not in song["planned"] and song["peaks"][7] == []
    assert app.ask("practice", song="Merge", speed=100, key=0)["files"][7] == ""
    assert app.ask("guitar_status", song="Merge")["state"] == "none"
    assert split_guitar(app, "Merge", "stereo")["state"] == "done"  # and it can be split again


def test_tab_fingering_follows_the_hand():
    from stemsplitterz import tabs
    # Sweet Child O' Mine's intro riff in E-flat tuning, as players finger it: D12 B15 G14 G12 E15 G14 E14 G14.
    tuning = tabs.TUNINGS["half_down"]
    riff = [(2, 12), (4, 15), (3, 14), (3, 12), (5, 15), (3, 14), (5, 14), (3, 14)]
    pitches = [tuning[s] + f for s, f in riff] * 2
    assert tabs.fingering(pitches, tuning) == riff * 2
    # An open string near the nut is fine: Lapang Dada's opening lick, G2 G4 G4 G4 G2 G0.
    lick = [(3, 2), (3, 4), (3, 4), (3, 4), (3, 2), (3, 0)]
    standard = tabs.TUNINGS["standard"]
    assert tabs.fingering([standard[s] + f for s, f in lick], standard, [False, True, False, False, True, False]) == lick
    # The same notes in another tuning keep their pitches.
    notes = [{"t": i * 0.25, "string": s, "fret": f} for i, (s, f) in enumerate(riff)]
    moved = tabs.retune(notes, tuning, tabs.TUNINGS["standard"])
    assert [standard[n["string"]] + n["fret"] for n in moved] == [tuning[s] + f for s, f in riff]


def test_tab_takes_the_octave_over_a_ringing_note():
    from stemsplitterz import tabs
    # Sweet Child O' Mine's riff: D11 (C#4) rings while B14 (C#5) is picked; the model hears C#4 start
    # again with it, a little louder. The line takes the C#5, then goes on to G#4.
    heard = [(0.64, 0.88, 61, 0.80), (0.87, 1.06, 73, 0.53), (0.88, 1.16, 61, 0.64), (1.09, 1.31, 68, 0.76)]
    assert [n[2] for n in tabs.melody(heard)] == [61, 73, 68]
    # An overtone's blip an octave up does not count: a note picked twice stays twice.
    blip = [(0.64, 0.80, 59, 0.80), (0.80, 0.87, 71, 0.40), (0.80, 0.95, 59, 0.67), (0.96, 1.1, 57, 0.7)]
    assert [n[2] for n in tabs.melody(blip)] == [59, 59, 57]
    # One note heard as two (a 70 ms piece, then the rest) is one note.
    assert tabs.merged([(2.97, 3.04, 68, 0.8), (3.043, 3.21, 68, 0.7)]) == [(2.97, 3.21, 68, 0.8)]
    assert len(tabs.merged([(2.0, 2.15, 68, 0.8), (2.16, 2.3, 68, 0.7)])) == 2  # a note picked twice


def test_bass_frets_notes_and_leaves_out_overtones():
    from stemsplitterz import tabs
    tuning = tabs.TUNINGS["bass_half_down"]
    # A chorus of Sweet Child O' Mine's bass as Ultimate Guitar's official tab has it (half a step
    # down): the root fretted on the string below (A5, E5), not the open string (D, A).
    played = [(0, 5), (0, 5), (0, 5), (1, 2), (1, 3), (1, 3), (1, 3), (0, 5), (1, 5), (1, 5), (1, 5), (1, 5),
              (1, 5), (1, 5), (2, 7), (2, 5), (2, 4), (1, 5)]
    pitches = [tuning[s] + f for s, f in played]
    plain = tabs.placed(pitches, tuning, None, 20)
    fretted = tabs.placed(pitches, tuning, None, 20, tabs.OPEN_BASS)
    assert sum(a == b for a, b in zip(plain, played)) < 10 <= 14 <= sum(a == b for a, b in zip(fretted, played))
    assert fretted[8:14] == played[8:14] and fretted[-1] == played[-1]
    # A weak or short note two octaves above the low string is an overtone; a strong held one is a note.
    assert tabs.overtone((1.0, 1.1, 51, 0.6), tuning) and tabs.overtone((1.0, 1.4, 55, 0.4), tuning)
    assert not tabs.overtone((1.0, 1.4, 51, 0.62), tuning) and not tabs.overtone((1.0, 1.1, 49, 0.4), tuning)


def test_tab_stays_near_the_home_position():
    from stemsplitterz import tabs
    tuning = tabs.TUNINGS["half_down"]
    riff = [(2, 12), (4, 15), (3, 14), (3, 12), (5, 15), (3, 14), (5, 14), (3, 14)] * 4
    # A phrase after the riff that a plain fingering lets slide down toward the nut, a string higher
    # each time (Sweet Child O' Mine's bridge is played at the 10th-13th frets, not the 4th).
    phrase = [65, 64, 67, 65, 64, 67, 65, 62, 67, 65, 62, 67]
    plain = tabs.fingering([tuning[s] + f for s, f in riff] + phrase, tuning)
    assert min(f for _, f in plain[-12:]) <= 4
    placed = tabs.placed([tuning[s] + f for s, f in riff] + phrase, tuning)
    assert placed[:32] == riff and min(f for _, f in placed[-12:]) >= 9
    # A rhythm part low on the neck in the same stem (the guitar not split) does not pull the riff down
    # (its first and last notes may still lean toward where the chords are, as without a home position).
    chords = [43, 47, 50, 55, 59, 55, 50, 47] * 6
    mixed = chords + [tuning[s] + f for s, f in riff] + chords
    both = tabs.placed(mixed, tuning)
    assert both[56:79] == riff[8:31] and both[:40] == tabs.fingering(mixed, tuning)[:40]  # nor the riff the chords up


def test_tab_stays_on_the_neck():
    from stemsplitterz import tabs
    standard = tabs.TUNINGS["standard"]
    # Sweet Child O' Mine, bars 23-24, and an overtone (E6) that only a 24th fret could play. Left in,
    # it took the hand up to D18 and A23 for notes that are G13 and B9.
    phrase = [75, 75, 68, 73, 73, 68, 75, 68, 77, 77, 68, 78, 68, 77, 68, 66, 68, 66, 68]
    heard = phrase[:13] + [88] + phrase[13:]
    assert max(f for _, f in tabs.fingering(heard, standard, None, 24)) >= 23
    kept = [p for p in heard if tabs.playable(p, standard)]
    assert kept == phrase
    places = tabs.fingering(kept, standard)
    assert max(f for _, f in places) <= 14 and all(s >= 3 for s, _ in places)
    assert not tabs.playable(tabs.TUNINGS["bass"][-1] + 21, tabs.TUNINGS["bass"], bass=True)


def test_tab_notes_drift_back_onto_the_grid():
    from stemsplitterz import tabs
    slots = np.array([0, 2, 4, 6, 8, 10, 12, 14] * 12) + np.repeat(np.arange(12) * 16, 8)
    drift = np.linspace(0, 1.4, len(slots))  # a band slowly falling behind a steady grid
    assert not np.array_equal(np.round(slots + drift), slots)
    assert np.array_equal(np.round(tabs.follow(slots + drift)), slots)
    beats = np.arange(0, 20, 0.5) + 0.1
    for t in (-0.3, 0.1, 3.37, 19.6, 21.0):
        assert abs(tabs.time_at(tabs.position(t, beats), beats) - t) < 1e-9


def test_tab_note_decoding():
    from stemsplitterz import tabs
    note, onset = np.zeros((300, 88), np.float32), np.zeros((300, 88), np.float32)
    for start, key in ((20, 43), (80, 47), (140, 50)):  # E4, G#4, B4 (MIDI 64, 68, 71), 0.7 s each
        note[start:start + 60, key - 0] = 0.8
        onset[start + 1, key] = 0.9
    found = tabs.decode(note, onset, 75, 1400)
    assert [n[2] for n in found] == [64, 68, 71]
    assert all(abs(n[0] - s * tabs.HOP / tabs.RATE) < 0.03 for n, s in zip(found, (21, 81, 141)))


def test_tab_in_the_studio(app, tmp_path):
    drum_loop(tmp_path / "Tabbed.wav", seconds=12)
    assert app.split(tmp_path / "Tabbed.wav")["state"] == "done"
    folder = ROOT / "out" / "Tabbed"
    beats = app.ask("view", song="Tabbed")["beats"]
    # A melody in the guitar, one note on each beat.
    melody = [64, 67, 71, 76, 71, 67] * 10
    sound = np.zeros(12 * RATE)
    for start, end, pitch in zip(beats, beats[1:], melody):
        t = np.arange(int((end - start) * 0.9 * RATE)) / RATE
        a = int(start * RATE)
        sound[a:a + len(t)] += 0.4 * np.sin(2 * np.pi * 440 * 2 ** ((pitch - 69) / 12) * t)
    sf.write(str(folder / "guitar.wav"), np.stack([sound, sound], 1), RATE, subtype="PCM_24")

    assert app.ask("tabs", song="Tabbed") == {"tabs": {}}
    assert app.ask("tab_status", song="Tabbed")["state"] == "none"
    job = app.ask("transcribe", song="Tabbed", stem="guitar", tuning="standard")
    while job["state"] == "working":
        time.sleep(0.05)
        job = app.ask("tab_status", song="Tabbed")
    assert job["state"] == "done" and job["stem"] == "guitar"
    tab = app.ask("tabs", song="Tabbed")["tabs"]["guitar"]
    assert tab["tuning_name"] == "standard" and tab["tuning"] == [40, 45, 50, 55, 59, 64]
    heard = [(tabs_place(n["t"], beats), tab["tuning"][n["string"]] + n["fret"]) for n in tab["notes"]]
    expected = list(zip(range(len(beats) - 1), melody))
    assert sum(1 for x in expected if x in heard) >= 0.9 * len(expected) and len(heard) <= len(expected) + 3
    assert max(n["fret"] for n in tab["notes"]) - min(n["fret"] for n in tab["notes"]) <= 5  # one hand position

    # Corrected by hand, then fingered again for another tuning; each note keeps its pitch.
    fixed = {"tuning_name": "standard", "notes": tab["notes"][:5] + [{"t": beats[20], "string": 0, "fret": 3}]}
    saved = app.ask("save_tab", song="Tabbed", stem="guitar", tab=fixed)
    assert len(saved["notes"]) == 6 and app.ask("tabs", song="Tabbed")["tabs"]["guitar"] == saved
    retuned = app.ask("retune_tab", song="Tabbed", stem="guitar", tuning="half_down")
    assert [39 + [0, 5, 10, 15, 19, 24][n["string"]] + n["fret"] for n in retuned["notes"]] == \
        [40 + [0, 5, 10, 15, 19, 24][n["string"]] + n["fret"] for n in saved["notes"]]

    assert app.ask("save_tab", song="Tabbed", stem="guitar", tab={"tuning_name": "standard", "notes": [{"t": 1, "string": 6, "fret": 1}]}) == {"error": "bad_request"}
    assert app.ask("save_tab", song="Tabbed", stem="guitar", tab={"tuning_name": "bass", "notes": []}) == {"error": "bad_request"}
    assert app.ask("transcribe", song="Tabbed", stem="vocals", tuning="standard") == {"error": "bad_request"}
    assert app.ask("transcribe", song="Tabbed", stem="lead", tuning="standard") == {"error": "not_found"}
    assert app.ask("retune_tab", song="Tabbed", stem="bass", tuning="bass") == {"error": "not_found"}

    # Deleted: the song has no guitar tab any more; deleting again is harmless.
    assert app.ask("delete_tab", song="Tabbed", stem="guitar") == {"tabs": {}}
    assert app.ask("tabs", song="Tabbed") == {"tabs": {}}
    assert app.ask("delete_tab", song="Tabbed", stem="guitar") == {"tabs": {}}
    assert app.ask("delete_tab", song="Tabbed", stem="vocals") == {"error": "bad_request"}


def tabs_place(t, beats):
    """The beat a time is on, rounded."""
    return int(round(float(np.interp(t, beats, np.arange(len(beats))))))


def test_beats_follow_a_free_intro_without_drums():
    from stemsplitterz import beats as B
    # An even grid, and a guitar playing eighths in a drumless intro (the first 16 beats), running 60 ms
    # behind the grid; then the drums take over, on the grid.
    grid = np.arange(0.5, 40, 0.5)
    curve = np.zeros(int(41 * B.FPS))
    for k, b in enumerate(grid):
        late = 0.06 if k < 16 else 0.0
        for t in (b + late, b + 0.25 + late):
            curve[int(round(t * B.FPS))] = 1.0
    unclear = np.arange(len(grid)) < 16
    moved = B._follow(grid, curve, unclear)
    assert np.all(np.abs(moved[:12] - (grid[:12] + 0.06)) < 0.015)  # onto the guitar
    assert np.array_equal(moved[16:], grid[16:])  # the drums decide the rest
    assert np.all(np.diff(moved) > 0)


def test_finding_the_beats_again_keeps_beat_one(app, tmp_path):
    drum_loop(tmp_path / "Bar.wav", seconds=12)
    assert app.split(tmp_path / "Bar.wav")["state"] == "done"
    line = app.ask("view", song="Bar")
    third = line["beats"][line["downbeat"] + 2]
    moved = app.ask("edit", song="Bar", action="beat_one", at=third - 0.01)  # beat 1 a half bar later
    again = app.ask("edit", song="Bar", action="detect_beats")
    one = again["beats"][again["downbeat"]::again["per_bar"]]
    assert min(abs(b - moved["beats"][moved["downbeat"]]) for b in one) < 0.05


def test_tempo_marks_where_the_tempo_changes():
    # 24 bars at 124, 24 at 126 with the push and pull of a band, then a slowdown to about 100.
    rng = np.random.default_rng(1)
    beats, t = [], 0.5
    for bar in range(51):
        bpm = 124 if bar < 24 else 126 if bar < 48 else [118, 108, 100][bar - 48]
        for _ in range(4):
            beats.append(round(t, 4))
            t += 60 / bpm + rng.normal(0, 0.004)
    marks = timeline.tempo_marks(beats, 0, 4)
    assert marks[0]["bar"] == 1 and abs(marks[0]["bpm"] - 124) <= 1
    steady = [m for m in marks if m["bar"] < 47]
    assert len(steady) == 2 and 22 <= steady[1]["bar"] <= 26 and abs(steady[1]["bpm"] - 126) <= 1  # wobble is not a change
    assert marks[-1]["bar"] >= 49 and marks[-1]["bpm"] <= 110  # the slowdown, bar by bar
    assert timeline.view({"beats": beats, "downbeat": 0, "per_bar": 4, "sure": True, "key": None,
                          "cues": [], "chords": []})["tempos"] == marks


def test_beats_follow_a_band_slowing_to_its_end():
    from stemsplitterz import beats as B
    pace = 60 / 126
    # Sparse hits slowing down, two beats apart: 110, then 100 BPM.
    hits = [10.0 + 4 * pace, 10.0 + 4 * pace + 2 * 60 / 110, 10.0 + 4 * pace + 2 * 60 / 110 + 2 * 60 / 100]
    walked = B._walk(10.0, pace, np.array(hits), 20.0)
    assert np.all(np.isclose(hits, walked[np.abs(walked[:, None] - np.array(hits)).argmin(0)], atol=1e-6))
    assert abs(60 / np.median(np.diff(walked[-6:])) - 100) < 2  # on at the last tempo
    # A band playing on with dense hits (on the beat and the "and", now and then a gap) keeps its tempo.
    dense = np.array([10 + k * pace / 2 for k in range(1, 60) if k % 7 != 3])
    kept = B._walk(10.0, pace, dense, 25.0)
    assert abs(60 / np.median(np.diff(kept)) - 126) < 2


def meter_song(per_bar, bars=60, seed=0):
    """What _meter_parts gives for a song in `per_bar`: a kick on 1 and a snare on the other beats (in 6/8,
    counted in eighths, the snare on 4 only), a bass note and a chord for each bar from a four-bar
    progression, and some noise."""
    rng = np.random.default_rng(seed)
    pattern, bass, harmony = [], [], []
    notes = np.eye(12)
    for bar in range(bars):
        chord = [0, 7, 9, 5][bar % 4]
        for beat in range(per_bar):
            row = np.zeros(12)
            row[[2, 5, 8, 11]] = 0.3  # hi-hats
            if beat == 0:
                row[0] = 1
            elif per_bar != 6 or beat == 3:
                row[3] = 1
            pattern.append(row)
            bass.append(notes[chord] * (1 if beat == 0 else 0.5) + notes[(chord + 7) % 12] * (beat % 2))
            harmony.append(notes[chord] + notes[(chord + 4) % 12] + notes[(chord + 7) % 12])
    return [np.array(x) + rng.normal(0, 0.15, (len(x), 12)) for x in (pattern, bass, harmony)]


def test_beats_per_bar():
    for per_bar in (3, 4, 5, 7):
        for seed in range(3):
            assert beats._meter(beats._meter_scores(meter_song(per_bar, seed=seed))) == per_bar
    # 6/8 counted in eighths, the second half of the bar unlike the first: 6, not 3.
    assert beats._meter(beats._meter_scores(meter_song(6))) == 6
    # Nothing repeats: 4, as before.
    rng = np.random.default_rng(1)
    noise = [rng.normal(0, 1, (240, 12)) for _ in range(3)]
    assert beats._meter(beats._meter_scores(noise)) == 4


def triplet_ballad(bpm=68, seconds=60):
    """A slow 12/8 ballad: piano triplets, louder on each beat, and a bass note every other beat. Found on
    its own, the beats come two triplets apart (102 a minute), against the music."""
    n = int(seconds * RATE)
    piano, bass = np.zeros(n), np.zeros(n)
    t = np.arange(int(0.25 * RATE)) / RATE
    chords = [[60, 64, 67], [57, 60, 64], [53, 57, 60], [55, 59, 62]]
    for i, at in enumerate(np.arange(0.5, seconds - 1, 60 / bpm / 3)):
        k, notes = int(at * RATE), chords[i // 12 % 4]
        f = 440 * 2 ** ((notes[i % 3] - 69) / 12)
        piano[k:k + len(t)] += (0.4 if i % 3 == 0 else 0.3) * np.sin(2 * np.pi * f * t) * np.exp(-t * 12)
        if i % 6 == 0:
            fb = 440 * 2 ** ((notes[0] - 93) / 12)
            bass[k:k + len(t)] += 0.4 * np.sin(2 * np.pi * fb * t) * np.exp(-t * 6)
    return {"drums": np.zeros(n), "bass": bass, "other": piano, "vocals": np.zeros(n)}


def test_a_tapped_triplet_beat():
    # Tapped along to the ballad's own beat, 2/3 of the one found: its beats, four to the bar (12/8).
    found = beats.detect(triplet_ballad(), 68)
    truth = np.arange(0.5, 59, 60 / 68)
    on = np.abs(np.array(found["beats"])[:, None] - truth[None]).min(1)
    assert abs(60 / np.median(np.diff(found["beats"])) - 68) < 1 and np.median(on) < 0.01
    assert found["per_bar"] == 4


def test_half_or_double_the_tempo_of_one_section():
    # 16 bars of a march at 97, then 16 bars of a fast part found in half time (97 too, but a 15% jump away
    # from a slow intro at 75 before them).
    beats, t = [], 0.5
    for bar in range(40):
        bpm = 75 if bar < 8 else 97
        for _ in range(4):
            beats.append(round(t, 4))
            t += 60 / bpm
    line = {"beats": beats, "downbeat": 0, "per_bar": 4, "sure": True, "chords": [], "cues": [], "key": None}
    fast = beats[8 * 4 + 10]  # a moment in the 97 part
    doubled = timeline.edit(line, "double_here", at=fast)
    assert len(doubled["beats"]) == len(beats) + 32 * 4 and doubled["beats"][:32] == beats[:32]  # the intro as it was
    marks = timeline.tempo_marks(doubled["beats"], 0, 4)
    assert [m["bpm"] for m in marks] == [75, 194]
    back = timeline.edit(doubled, "half_here", at=fast)
    assert back["beats"] == beats
    assert timeline.edit(line, "half_here", at=1.0)["beats"][:16] == beats[:32:2]  # the intro alone
    # Between cues: only the fast part, though it has the same tempo as the march before it.
    cued = {**line, "cues": [{"t": beats[24 * 4], "name": "Fast", "voice": None}, {"t": beats[32 * 4], "name": "End", "voice": None}]}
    fast_only = timeline.edit(cued, "double_here", at=beats[26 * 4])
    assert fast_only["beats"][:24 * 4] == beats[:24 * 4] and len(fast_only["beats"]) == len(beats) + 8 * 4
    assert [m["bpm"] for m in timeline.tempo_marks(fast_only["beats"], 0, 4)] == [75, 97, 194, 97]


def test_double_time_where_kick_and_snare_take_turns():
    from stemsplitterz import beats as B
    # Beats found at 97: 16 bars of a march (kick and snare on the beats), then 16 bars of a punk part
    # (kick on the beats, snare halfway between them: kick and snare take turns at 194).
    pace = 60 / 97
    beats = 0.5 + pace * np.arange(129)
    seconds = beats[-1] + 1
    kick, kit = np.zeros(int(seconds * B.RATE)), np.zeros(int(seconds * B.RATE))
    rng = np.random.default_rng(2)
    thump = np.sin(2 * np.pi * 60 * np.arange(2000) / B.RATE) * np.exp(-np.arange(2000) / 400)
    crack = rng.normal(0, 0.5, 1500) * np.exp(-np.arange(1500) / 300)
    for k, b in enumerate(beats[:-1]):
        at = int(b * B.RATE)
        kick[at:at + 2000] += thump
        snare = b if k < 64 else b + pace / 2
        if k < 64 and k % 2 == 0:
            continue  # the march: snare on 2 and 4
        at = int(snare * B.RATE)
        kit[at:at + 1500] += crack
    kit += kick
    octave = B._double_time(beats, {"drums": kit}, kick)
    assert octave is not None
    assert np.all(octave[int(beats[70]):int(beats[120])] == 2) and np.all(octave[:int(beats[30])] == 1)
    # All on the beats: no double time.
    assert B._double_time(beats[:64], {"drums": kit[:int(beats[63] * B.RATE)]}, kick[:int(beats[63] * B.RATE)]) is None


def test_a_long_gap_takes_the_tempo_of_what_is_played_in_it():
    from stemsplitterz import beats as B
    # A 20-second gap between two stretches at 190: sparse hits in it, on a grid at 176.
    heard = np.zeros(int(40 * B.FPS))
    for t in 10 + (60 / 176) * np.arange(0, 58, 3):
        heard[int(round(t * B.FPS))] = 1.0
    whole = round(10 / (60 / 190) * 2)  # 63 beats, at the tempo either side
    fitted = B._fit_gap(10.0, 10 + 58 * 60 / 176, whole, heard)
    assert fitted == 58
    # Nothing in the gap: as many beats as the tempo either side gives.
    assert B._fit_gap(10.0, 30.0, 63, np.zeros(int(40 * B.FPS))) == 63


def test_set_the_tempo_of_some_bars_by_hand():
    # 8 bars at 120, 8 bars wobbling around 176, 8 bars at 120 again.
    beats, t = [], 0.5
    for bar in range(24):
        for k in range(4):
            beats.append(round(t, 4))
            t += 60 / (176 + (6 if (bar + k) % 3 == 0 else -3) if 8 <= bar < 16 else 120)
    line = {"beats": beats, "downbeat": 0, "per_bar": 4, "sure": True, "chords": [], "cues": [], "key": None}
    # Evened out: the bars around stay where they are.
    even = timeline.edit(line, "set_tempo", from_bar=9, to_bar=16)
    assert even["beats"][:32] == beats[:32] and even["beats"][64:] == beats[64:]
    assert [m["bpm"] for m in timeline.tempo_marks(even["beats"], 0, 4)] == [120, round(60 * 32 / (beats[64] - beats[32])), 120]
    # At a tempo: the whole bars nearest it (7, of 8), so bar 17 still starts where it did.
    fast = timeline.edit(line, "set_tempo", from_bar=9, to_bar=16, bpm=150)
    assert len(fast["beats"]) == len(beats) - 4 and fast["beats"][-32:] == beats[-32:]
    # To the end of the song: exactly that tempo, from where bar 17 starts.
    end = timeline.edit(line, "set_tempo", from_bar=17, to_bar=24, bpm=100)
    assert end["beats"][:64] == beats[:64] and abs(60 / (end["beats"][65] - end["beats"][64]) - 100) < 0.1
    with pytest.raises(ValueError):
        timeline.edit(line, "set_tempo", from_bar=9, to_bar=16, bpm=5)


def test_changes_to_the_beats_can_be_undone(app, tmp_path):
    drum_loop(tmp_path / "Undo.wav", seconds=12)
    assert app.split(tmp_path / "Undo.wav")["state"] == "done"
    first = app.ask("view", song="Undo")
    halved = app.ask("edit", song="Undo", action="half")
    assert halved["undo"] == first["undo"] + 1 and len(halved["beats"]) < len(first["beats"])
    assert app.ask("edit", song="Undo", action="set_tempo", from_bar=9, to_bar=2, bpm=5) == {"error": "bad_request"}
    back = app.ask("edit", song="Undo", action="undo_beats")
    assert back["beats"] == first["beats"] and back["undo"] == first["undo"]


def test_the_key_its_scale_and_where_its_root_is():
    line = {"beats": [], "downbeat": 0, "per_bar": 4, "sure": True, "chords": [], "cues": [],
            "key": {"root": 9, "mode": "minor"}}
    a = timeline.view(line)["scale"]
    assert a["notes"] == ["A", "B", "C", "D", "E", "F", "G"] and a["pentatonic"] == ["A", "C", "D", "E", "G"]
    assert (a["relative"], a["relative_mode"]) == ("C", "major") and (a["low_e"], a["a_string"], a["box"]) == (5, 0, 5)
    f = timeline.view({**line, "key": {"root": 5, "mode": "major"}})["scale"]
    assert f["notes"] == ["F", "G", "A", "B♭", "C", "D", "E"] and f["box"] == 10  # D minor's box: the D on the low E
    # Up two semitones for practice: B minor, its root at fret 7.
    assert timeline.view(line, key=2)["scale"]["low_e"] == 7
    # Set by hand, as shown in the key being practised (+2: B minor shown, so D major means C major in the song).
    fixed = timeline.edit(line, "set_key", root=2, mode="major", key=2)
    assert fixed["key"] == {"root": 0, "mode": "major"}
    assert timeline.view({**line, "key": None})["scale"] is None


def test_urls_use_the_apps_own_yt_dlp_and_try_again_when_refused(tmp_path, monkeypatch):
    import sys
    from stemsplitterz import ytdlp
    # The helper's own Python has yt-dlp (the DMG's, or install.sh's): it is the one used, not one on PATH.
    assert ytdlp._ytdlp_command() == [sys.executable, "-m", "yt_dlp"]
    # A stand-in for yt-dlp: refused (HTTP 403) the first `refusals` times, then the audio.
    fake = tmp_path / "fake_ytdlp.py"
    fake.write_text(
        "import sys, pathlib\n"
        "tries = pathlib.Path(sys.argv[1]); refusals = sys.argv[2]; args = sys.argv[3:]\n"
        "n = int(tries.read_text()) + 1 if tries.exists() else 1\n"
        "tries.write_text(str(n))\n"
        "if sys.argv[2] == 'gone':\n"
        "    print('ERROR: [youtube] abc: Video unavailable'); sys.exit(1)\n"
        "if n <= int(refusals):\n"
        "    print('ERROR: unable to download video data: HTTP Error 403: Forbidden'); sys.exit(1)\n"
        "out = args[args.index('-o') + 1].replace('%(ext)s', 'wav')\n"
        "pathlib.Path(out).write_bytes(b'RIFF')\n")
    monkeypatch.setattr(ytdlp, "RETRIES", (0.01, 0.01))
    from stemsplitterz import tools
    monkeypatch.setattr(tools, "available", lambda: True)  # this test is about retries, with ffmpeg at hand
    monkeypatch.setattr(tools, "location", lambda: None)

    def run(refusals):
        tries, folder = tmp_path / f"tries-{refusals}", tmp_path / f"out-{refusals}"
        folder.mkdir()
        monkeypatch.setattr(ytdlp, "_ytdlp_command", lambda: [sys.executable, str(fake), str(tries), str(refusals)])
        try:
            return ytdlp.download("https://example.com/v", str(folder)), int(tries.read_text())
        except ytdlp.DownloadError as e:
            return e, int(tries.read_text())

    got, tries = run(2)  # refused twice, then it works
    assert isinstance(got, Path) and got.name == "audio.wav" and tries == 3
    got, tries = run(5)  # still refused after the last try
    assert isinstance(got, ytdlp.DownloadError) and "403" in str(got) and tries == 3
    got, tries = run("gone")  # any other failure is not tried again
    assert isinstance(got, ytdlp.DownloadError) and "unavailable" in str(got) and tries == 1


def test_urls_always_use_ffmpeg_downloading_it_first(tmp_path, monkeypatch):
    import sys
    from stemsplitterz import audio, tools, ytdlp
    # A stand-in for yt-dlp. Asked for audio as offered (-f), it gives M4A, or says no such audio exists on a site
    # that offers only Opus; asked to convert (-x), it gives WAV, and notes where it was told ffmpeg is.
    fake = tmp_path / "fake_ytdlp.py"
    fake.write_text(
        "import sys, pathlib\n"
        "site, log, args = sys.argv[1], pathlib.Path(sys.argv[2]), sys.argv[3:]\n"
        "out = args[args.index('-o') + 1]\n"
        "if '-f' in args:\n"
        "    if site == 'opus':\n"
        "        print('ERROR: [x] abc: Requested format is not available. Use --list-formats'); sys.exit(1)\n"
        "    pathlib.Path(out.replace('%(ext)s', 'm4a')).write_bytes(b'm4a')\n"
        "else:\n"
        "    where = args[args.index('--ffmpeg-location') + 1] if '--ffmpeg-location' in args else 'PATH'\n"
        "    log.write_text(where)\n"
        "    pathlib.Path(out.replace('%(ext)s', 'wav')).write_bytes(b'wav')\n")
    state = {"mac": False, "fetched": 0, "github": True}
    monkeypatch.setattr(tools, "available", lambda: state["mac"] or state["fetched"] > 0)
    monkeypatch.setattr(tools, "location", lambda: None if state["mac"] else ("/ffmpeg/here" if state["fetched"] else None))
    heard = []

    def fetch(progress=None):
        if not state["github"]:
            raise audio.StemError("download", "ffmpeg could not be downloaded: no network")
        state["fetched"] += 1
        progress(1.0)
    monkeypatch.setattr(tools, "fetch", fetch)

    def run(site, name):
        folder, log = tmp_path / name, tmp_path / f"{name}.log"
        folder.mkdir()
        monkeypatch.setattr(ytdlp, "_ytdlp_command", lambda: [sys.executable, str(fake), site, str(log)])
        got = ytdlp.download("https://example.com/v", str(folder), on_fetch=heard.append)
        return got.suffix, log.read_text() if log.exists() else None

    # No ffmpeg on the Mac: the first song from a URL fetches it (its progress heard), then converts with it.
    assert run("m4a", "first") == (".wav", "/ffmpeg/here") and state["fetched"] == 1 and heard == [1.0]
    # Next time it is there already: nothing fetched again.
    assert run("opus", "again") == (".wav", "/ffmpeg/here") and state["fetched"] == 1
    # The Mac's own ffmpeg (Homebrew, say): used from PATH, nothing fetched.
    state.update(mac=True, fetched=0)
    assert run("m4a", "mac") == (".wav", "PATH") and state["fetched"] == 0
    # GitHub out of reach: YouTube's M4A as it is, so the song still comes in...
    state.update(mac=False, github=False)
    assert run("m4a", "offline") == (".m4a", None)
    # ...and a site with only Opus says plainly that it needs ffmpeg.
    try:
        run("opus", "offline-opus")
        assert False, "should have failed"
    except ytdlp.DownloadError as problem:
        assert "needs ffmpeg" in str(problem)


def test_ffmpeg_is_unpacked_once_fetched(tmp_path, monkeypatch):
    import gzip
    from stemsplitterz import engine, tools
    monkeypatch.setattr(tools, "FFMPEG_DIR", tmp_path / "ffmpeg")

    def fake_fetch(folder, url, files, checked, progress=None, label=""):
        folder.mkdir(parents=True, exist_ok=True)
        for name in files:
            with gzip.open(folder / name, "wb") as out:
                out.write(b"#!/bin/sh\necho " + name.split("-")[0].encode() + b"\n")
        checked.touch()
    monkeypatch.setattr(engine, "fetch", fake_fetch)
    assert not tools.own_ready()
    tools.fetch()
    assert tools.own_ready() and sorted(p.name for p in (tmp_path / "ffmpeg").iterdir()) == sorted(tools.PROGRAMS)
    if sys.platform != "win32":  # the stand-in is a shell script
        assert subprocess.run([str(tmp_path / "ffmpeg" / "ffprobe")], capture_output=True, text=True).stdout.strip() == "ffprobe"


def test_a_model_this_mac_cannot_run_falls_back_to_the_standard_one(monkeypatch):
    from stemsplitterz import engine
    monkeypatch.setattr(engine, "models", lambda: [{"id": "htdemucs_6s", "available": True},
                                                   {"id": "bs-roformer-sw", "available": False}])
    assert engine.usable("bs-roformer-sw") == "htdemucs_6s"  # chosen on an Apple silicon Mac, say
    assert engine.usable("htdemucs_6s") == "htdemucs_6s"


def test_gpu_models_on_an_intel_mac_only_with_a_working_amd_gpu(monkeypatch):
    from stemsplitterz import engine
    gpu_models = ("bs-roformer-sw", "lead-rhythm", "drumsep")
    monkeypatch.setattr(engine, "default_engine", lambda: "torch")
    offered = {}
    monkeypatch.setattr(engine, "gpu", lambda: object())  # a device that works
    for answer in ("0", "1", "cuda", "dml"):  # no good GPU, an Intel Mac's AMD one, an NVIDIA one, a Radeon on Windows
        monkeypatch.setenv("SSZ_GPU", answer)
        engine.gpu_kind.cache_clear()
        offered[answer] = {m["id"]: m for m in engine.models()}
    assert not any(offered["0"][m]["available"] for m in gpu_models)
    assert all(offered["1"][m]["available"] and offered["1"][m]["slow"] for m in gpu_models)
    assert all(offered["cuda"][m]["available"] and not offered["cuda"][m]["slow"] for m in gpu_models)
    assert all(offered["dml"][m]["available"] for m in gpu_models)
    # DirectML downloaded, but no device to run on (a driver too old): the processor's models only.
    monkeypatch.setenv("SSZ_GPU", "dml")
    engine.gpu_kind.cache_clear()
    monkeypatch.setattr(engine, "gpu", lambda: None)
    assert not any(m["available"] for m in engine.models() if m["id"] in gpu_models)
    monkeypatch.undo()
    monkeypatch.setattr(engine, "default_engine", lambda: "torch")
    monkeypatch.setenv("SSZ_GPU", "1")
    engine.gpu_kind.cache_clear()
    assert offered["1"]["notes"]["available"] == offered["0"]["notes"]["available"]  # tabs need no GPU
    engine.GPU_DIR.mkdir(parents=True, exist_ok=True)
    (engine.GPU_DIR / "bs-roformer-sw.unusable").touch()  # High quality failed on this GPU once
    now = {m["id"]: m["available"] for m in engine.models()}
    assert not now["bs-roformer-sw"] and now["lead-rhythm"] and now["drumsep"]
    (engine.GPU_DIR / "bs-roformer-sw.unusable").unlink()
    engine.gpu_kind.cache_clear()


def test_a_model_that_fails_or_crashes_on_the_gpu_is_not_offered_again(monkeypatch):
    from stemsplitterz import audio, engine
    monkeypatch.setattr(engine, "GPU_DIR", ROOT / "gpu-trials")
    # A whole run: it works there, and stays offered.
    with engine.trial("drumsep", "DrumSep"):
        pass
    assert (engine.GPU_DIR / "drumsep.works").exists() and engine.gpu_usable("drumsep")
    # Cancelled halfway: not the model's fault.
    with pytest.raises(engine.Cancelled):
        with engine.trial("lead-rhythm", "Lead"):
            raise engine.Cancelled()
    assert engine.gpu_usable("lead-rhythm") and not (engine.GPU_DIR / "lead-rhythm.trying").exists()
    # Any failure on the GPU, not only running out of memory.
    with pytest.raises(audio.StemError) as failed:
        with engine.trial("bs-roformer-sw", "High quality"):
            raise RuntimeError("MPS backend out of memory")
    assert failed.value.code == "gpu" and not engine.gpu_usable("bs-roformer-sw")
    # The helper stopped in the middle of a first run: once may be the app quitting, twice is a crash.
    (engine.GPU_DIR / "htdemucs_6s.trying").write_text("1")
    assert engine.gpu_usable("htdemucs_6s")
    (engine.GPU_DIR / "htdemucs_6s.trying").write_text("2")
    assert not engine.gpu_usable("htdemucs_6s")


def test_pytorch_roformer_in_parts_splits_as_all_at_once_and_reads_its_weights(tmp_path, monkeypatch):
    torch = pytest.importorskip("torch")  # Intel Macs
    from stemsplitterz import roformer
    torch.manual_seed(0)
    config = {"dim": 32, "depth": 2, "stereo": True, "num_stems": 3, "time_transformer_depth": 1,
              "freq_transformer_depth": 1, "freqs_per_bands": [2] * 4 + [8] * 4 + [16] * 2 + [57],  # 129 frequencies
              "dim_head": 16, "heads": 2, "mask_estimator_depth": 2, "mlp_expansion_factor": 4,
              "stft_n_fft": 256, "stft_hop_length": 64, "stft_win_length": 256, "stft_normalized": False}
    model = roformer.BSRoformer(config).eval()
    audio = torch.randn(1, 2, 8000) * 0.1
    with torch.no_grad():
        parts = model(audio)
        monkeypatch.setattr(roformer, "BANDS_AT_ONCE", 1000)
        monkeypatch.setattr(roformer, "FRAMES_AT_ONCE", 100000)
        whole = model(audio)
    assert parts.shape == (1, 3, 2, 8000)
    assert torch.allclose(parts, whole, atol=1e-6)
    # The weights, written as .safetensors and read back: every name, every number.
    weights = {k: v.numpy() for k, v in model.state_dict().items()}
    header, offset, blobs = {}, 0, []
    for name, value in weights.items():
        blob = np.ascontiguousarray(value, np.float32).tobytes()
        header[name] = {"dtype": "F32", "shape": list(value.shape), "data_offsets": [offset, offset + len(blob)]}
        offset += len(blob)
        blobs.append(blob)
    text = json.dumps(header).encode()
    path = tmp_path / "model.safetensors"
    path.write_bytes(len(text).to_bytes(8, "little") + text + b"".join(blobs))
    again = roformer.BSRoformer(config).eval()
    again.load_state_dict(roformer.read_safetensors(path), strict=True)
    with torch.no_grad():
        assert torch.equal(again(audio), whole)


def test_pytorch_kick_and_lead_models_split_a_stereo_piece():
    torch = pytest.importorskip("torch")  # Intel Macs
    from stemsplitterz import mdx23c, roformer
    torch.manual_seed(0)
    audio = torch.randn(1, 2, 16256) * 0.1  # 128 frames, which halve evenly, as the real 1024 do
    lead = roformer.MelBandRoformer({
        "dim": 32, "depth": 1, "stereo": True, "num_stems": 1, "time_transformer_depth": 1,
        "freq_transformer_depth": 1, "num_bands": 16, "dim_head": 16, "heads": 2, "sample_rate": 44100,
        "stft_n_fft": 512, "stft_hop_length": 128, "stft_win_length": 512, "stft_normalized": False,
        "mask_estimator_depth": 2, "mlp_expansion_factor": 2}).eval()
    kick = mdx23c.TfcTdfNet({
        "audio": {"chunk_size": 16256, "dim_f": 256, "n_fft": 512, "hop_length": 128, "num_channels": 2},
        "model": {"act": "gelu", "bottleneck_factor": 4, "growth": 8, "norm": "InstanceNorm",
                  "num_blocks_per_scale": 1, "num_channels": 8, "num_scales": 2, "num_subbands": 4, "scale": [2, 2]},
        "training": {"instruments": ["kick", "snare"], "target_instrument": None}}).eval()
    with torch.no_grad():
        assert lead(audio).shape == (1, 1, 2, 16256)
        assert kick(audio).shape == (1, 2, 2, 16256)
    # Every frequency is in at least one mel band, so no part of the sound is left without a mask.
    assert (lead.shared > 0).all() and lead.shared.shape == (257 * 2,)


def test_physical_memory_is_known_on_every_system():
    from stemsplitterz import engine
    assert 1 << 30 < engine.physical_memory() < 1 << 44  # between 1 GB and 16 TB


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own speech")
def test_windows_speaks_cue_names(tmp_path, monkeypatch):
    """Through System.Speech, not the beeps used where a computer has no speech."""
    from stemsplitterz import paths, voice
    monkeypatch.setattr(paths, "SUPPORT", tmp_path)
    made = voice.file("Chorus", "en")
    sound, rate = sf.read(str(made))
    assert made.name != "beeps.wav" and 0.2 < len(sound) / rate < 3


def test_an_amd_or_intel_card_on_windows_is_found_for_directml(monkeypatch):
    from stemsplitterz import cuda, engine
    # Windows' display adapters: name and bytes of the card's own memory.
    assert engine._card("Intel(R) UHD Graphics 770|2147483648\r\nAMD Radeon RX 6600 XT|8573157376\r\n") \
        == "AMD Radeon RX 6600 XT"
    assert engine._card("Intel(R) Arc(TM) A750 Graphics|8589934592") == "Intel(R) Arc(TM) A750 Graphics"
    assert engine._card("AMD Radeon(TM) Graphics|536870912") is None  # built into the processor, half a GB
    assert engine._card("NVIDIA GeForce RTX 3060|12884901888\nMicrosoft Basic Render Driver|") is None
    monkeypatch.setenv("SSZ_DIRECTX_CARD", "AMD Radeon RX 6600 XT")
    engine.directx_card.cache_clear()

    class Device:
        type = "privateuseone"
    assert engine.gpu_name(Device()) == "AMD GPU"
    monkeypatch.setenv("SSZ_DIRECTX_CARD", "Intel(R) Arc(TM) A750 Graphics")
    engine.directx_card.cache_clear()
    assert engine.gpu_name(Device()) == "Intel GPU"
    engine.directx_card.cache_clear()
    # Its download: only the three files, each pinned to its hash on PyPI.
    monkeypatch.setenv("SSZ_GPU_SUPPORT", "directml")
    assert cuda.kind() == "directml"


def test_directml_download_takes_only_files_with_the_right_hash(tmp_path):
    from stemsplitterz import cuda
    command = cuda.command(tmp_path / "directml-1.part", "directml")
    assert "--require-hashes" in command and "--no-deps" in command and "--index-url" not in command
    wanted = (tmp_path / "directml-1.part.txt").read_text().splitlines()
    assert wanted == [f"{spec} --hash=sha256:{digest}" for spec, digest in cuda.DIRECTML.items()]
    assert {w.split("==")[0] for w in wanted} == {"torch", "torchaudio", "torch-directml"}
    assert all(len(digest) == 64 for digest in cuda.DIRECTML.values())


def test_demucs_on_directml_keeps_its_numbers_on_the_processor():
    torch = pytest.importorskip("torch")
    htdemucs = pytest.importorskip("demucs.htdemucs")
    from stemsplitterz import engine
    torch.manual_seed(0)
    model = htdemucs.HTDemucs(["drums", "bass"], channels=8, t_layers=1, segment=1).eval()
    audio = torch.randn(1, 2, 44100) * 0.1
    with torch.no_grad():
        before = model(audio)
        engine._demucs_ffts_on_processor()
        engine._demucs_ffts_on_processor()  # twice: wrapped once
        after = model(audio)
    assert torch.equal(before, after)  # on the processor, the wrapping changes nothing


def test_cuda_download_is_offered_followed_and_left_whole(tmp_path, monkeypatch):
    """PyTorch's CUDA build for an NVIDIA card: pip's progress followed; cut short, nothing is left half there."""
    from stemsplitterz import cuda, paths
    monkeypatch.setattr(paths, "SUPPORT", tmp_path)
    monkeypatch.setattr(paths, "CUDA", tmp_path / "cuda")
    monkeypatch.setenv("SSZ_CUDA_OFFER", "1")
    assert cuda.wanted() and not cuda.installed()
    assert cuda.progress_of("Progress 1310720 of 2621440") == 0.5 and cuda.progress_of("Collecting torch") is None
    assert "torch==2.8.0+cu126" in cuda.command(tmp_path / "x") and cuda.INDEX.startswith("https://download.pytorch.org/")
    # A pip that prints progress, then makes torch: done, and in its place.
    fake = tmp_path / "fakepip.py"
    fake.write_text("import sys, pathlib\nprint('Progress 5 of 10', flush=True)\n"
                    "target = pathlib.Path(sys.argv[sys.argv.index('--target') + 1])\n(target / 'torch').mkdir(parents=True)\n")
    monkeypatch.setattr(cuda, "command", lambda target, which: [sys.executable, str(fake), "--target", str(target)])
    download = cuda.Download()
    download.start()
    for _ in range(100):
        if download.status()["state"] != "working":
            break
        time.sleep(0.05)
    assert download.status()["state"] == "done" and cuda.installed() and not cuda.wanted()
    # One that fails: no half-made folder left.
    import shutil
    shutil.rmtree(tmp_path / "cuda")
    monkeypatch.setattr(cuda, "command", lambda target, which: [sys.executable, "-c", "print('no network'); raise SystemExit(1)"])
    download = cuda.Download()
    download.start()
    for _ in range(100):
        if download.status()["state"] != "working":
            break
        time.sleep(0.05)
    assert download.status()["state"] == "failed" and not list(tmp_path.glob("cuda*"))
