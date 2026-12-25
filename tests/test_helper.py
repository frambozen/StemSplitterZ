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
    assert song["seconds"] == 3 and [len(p) for p in song["peaks"]] == [800] * 6
    assert app.ask("songs")[0]["song"] == job["song"]
    files = app.ask("practice", song=job["song"], speed=100, key=0)["files"]
    assert files == [str(folder / f"{s}.wav") for s in STEMS]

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
    assert app.ask("hello")["settings"] == {"lang": "id", "routes": {"click": [1]}, "device": "abc", "model": "htdemucs_6s"}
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
    assert state["state"] == "ready" and len(state["files"]) == 6
    slow = [sf.read(f)[0] for f in state["files"]]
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
    assert [m["id"] for m in hello["models"]] == ["htdemucs_6s", "bs-roformer-sw"]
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
