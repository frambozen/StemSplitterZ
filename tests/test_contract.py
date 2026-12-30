"""The Swift app and the Python helper must agree. Checks one against the other's source."""
import inspect
import re
from pathlib import Path

from test_helper import app, drum_loop  # noqa: F401  (a fixture)

from stemsplitterz.helper import METHODS, Helper

SWIFT = {p.name: p.read_text(encoding="utf-8") for p in (Path(__file__).parent.parent / "Sources" / "StemSplitterZ").glob("*.swift")}
MODELS = SWIFT["Models.swift"]


def fields(struct):
    body = re.search(r"struct " + struct + r": Decodable[^{]*\{(.*?)\n\}", MODELS, re.S).group(1)
    found = re.findall(r"^    (?:let|var) (\w+)(?:: ([^={\n]+?)| = [^\n]+)$", body, re.M)
    return {re.sub(r"([A-Z])", lambda m: "_" + m[1].lower(), n): t.strip().endswith("?") for n, t in found}


def check(struct, reply):
    for name, optional in fields(struct).items():
        assert optional or reply.get(name) is not None, f"{struct}.{name} is missing"


def test_every_request_exists_with_its_parameters():
    seen = set()
    for source in SWIFT.values():
        for method, params in re.findall(r'helper\.ask\(\s*"(\w+)"(?:,\s*\[((?:[^\[\]]|\[[^\]]*\])*)\])?', source):
            seen.add(method)
            assert method in METHODS, method
            wanted = inspect.signature(getattr(Helper, method)).parameters
            for name in re.findall(r'"(\w+)":', params or ""):
                assert name in wanted or name in ("lang", "routes", "device"), (method, name)
    # The Windows app's window (desktop/) asks too: every request it makes exists, and between them they use all.
    desktop = (Path(__file__).parent.parent / "desktop" / "src" / "main.js").read_text(encoding="utf-8")
    asked = set(re.findall(r'\bask\(\s*"(\w+)"', desktop))
    assert asked <= METHODS, asked - METHODS
    assert seen | asked == METHODS, METHODS ^ (seen | asked)


def test_every_edit_is_known():
    from stemsplitterz import timeline
    sent = set(re.findall(r'edit\("(\w+)"', "".join(SWIFT.values())))
    known = set(re.findall(r'"(\w+)"', "".join(re.findall(r"if action (?:==|in) .*", inspect.getsource(timeline.edit)))))
    assert sent - {"detect_beats", "detect_chords", "undo_beats", "meter"} <= known and len(sent) >= 10


def test_replies_have_every_field(app, tmp_path):  # noqa: F811
    drum_loop(tmp_path / "Contract.wav")
    hello = app.ask("hello")
    check("Hello", hello)
    check("Settings", hello["settings"])
    job = app.ask("split", path=str(tmp_path / "Contract.wav"))
    check("Job", job)
    while job["state"] in ("waiting", "working"):
        job = app.ask("job", id=job["id"])
    check("Job", job)
    check("Preview", job["preview"])
    check("SongItem", app.ask("songs")[0])
    check("Song", app.ask("song", song="Contract"))
    wave = app.ask("wave", song="Contract")
    check("Wave", wave)
    assert len(wave["peaks"]) == 8 and wave["peaks"][6:] == [[], []] and abs(len(wave["peaks"][0]) - 20 * wave["rate"]) <= 1
    line = app.ask("edit", song="Contract", action="add_cue", at=3.0, word="Bagian")
    check("Line", line)
    check("Cue", line["cues"][0])
    check("Cell", line["cells"][0])
    check("Chord", line["chords"][0])
    check("PracticeReply", app.ask("practice", song="Contract", speed=100, key=0))
    check("TabJob", app.ask("tab_status", song="Contract"))
    check("Tabs", app.ask("tabs", song="Contract"))
    job = app.ask("transcribe", song="Contract", stem="bass", tuning="bass")
    while job["state"] == "working":
        job = app.ask("tab_status", song="Contract")
    check("TabJob", job)
    tab = app.ask("tabs", song="Contract")["tabs"]["bass"]
    check("Tab", tab)
    for note in tab["notes"][:3]:
        check("TabNote", note)
