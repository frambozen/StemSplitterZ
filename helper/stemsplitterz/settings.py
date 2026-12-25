"""Choices that belong to this Mac, not to one song: language, audio device, outputs, splitting model."""
import json

from . import ALL_STEMS, engine, paths

FILE = paths.SUPPORT / "settings.json"
SOURCES = (*ALL_STEMS, "click", "cue")
MOST = 32


def clean_routes(routes) -> dict:
    """{source: [output]} or {source: [left, right]}, outputs counted from 1."""
    clean = {}
    for name, outputs in dict(routes).items():
        outputs = [int(n) for n in outputs]
        if name not in SOURCES or len(outputs) not in (1, 2) or not all(1 <= n <= MOST for n in outputs):
            raise ValueError("bad output")
        if outputs != [1, 2]:
            clean[name] = outputs
    return clean


def load() -> dict:
    try:
        data = json.loads(FILE.read_text())
        model = data.get("model")
        return {"lang": data.get("lang"), "routes": clean_routes(data.get("routes", {})),
                "device": str(data.get("device") or ""), "model": model if model in engine.MODELS else engine.MODEL,
                "kick": data.get("kick") is True, "lead": data.get("lead") is True}
    except (OSError, ValueError, TypeError, AttributeError):
        return {"lang": None, "routes": {}, "device": "", "model": engine.MODEL, "kick": False, "lead": False}


def save(change: dict) -> dict:
    data = load()
    if "lang" in change:
        data["lang"] = "id" if change["lang"] == "id" else "en"
    if "routes" in change:
        data["routes"] = clean_routes(change["routes"])
    if "device" in change:
        data["device"] = str(change["device"])[:256]
    if "kick" in change:  # split the kick off the drums after each song
        data["kick"] = change["kick"] is True
    if "lead" in change:  # split the lead off the guitar after each song
        data["lead"] = change["lead"] is True
    if "model" in change:
        if change["model"] not in engine.MODELS:
            raise ValueError("unknown model")
        data["model"] = change["model"]
    FILE.parent.mkdir(parents=True, exist_ok=True)
    part = FILE.with_suffix(".part")
    part.write_text(json.dumps(data))
    part.replace(FILE)
    return data
