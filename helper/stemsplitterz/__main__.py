"""python -m stemsplitterz [helper | fetch-model | separate FILE | selftest]"""
import argparse
import logging
import sys
import tempfile
import time
from pathlib import Path


def separate(file: Path) -> Path:
    from . import paths
    from .jobs import Studio
    copy = Path(tempfile.mkdtemp(prefix="ssz-")) / f"input{file.suffix}"
    copy.write_bytes(file.read_bytes())  # the studio deletes its input when done
    studio = Studio()
    job = studio.submit(copy, file.name)
    while job["state"] in ("waiting", "working"):
        time.sleep(0.2)
        job = studio.get(job["id"])
        print(f"\r{job['stage']:<11} {job['progress']:4.0%}", end="", flush=True)
    print()
    copy.parent.rmdir()
    if job["state"] != "done":
        sys.exit(f"Failed: {job['error'] or job['state']}")
    return paths.OUTPUT / job["song"]


def selftest() -> None:
    """Separate a synthetic beat and bass line, and check where they land."""
    import numpy as np
    from . import engine
    rate, seconds = 44100, 12
    t = np.arange(rate * seconds) / rate
    beat = np.random.default_rng(0).normal(0, 0.4, len(t)) * np.exp(-((t * 2) % 1) * 25)
    note = np.array([55, 65.4, 73.4, 49])[(t // 1).astype(int) % 4]
    phase = 2 * np.pi * np.cumsum(note) / rate
    line = 0.3 * np.sin(phase) + 0.1 * np.sin(2 * phase)
    started = time.time()
    model = engine.load()
    loaded = time.time()
    stems = model.run(np.stack([beat + line] * 2).astype(np.float32), lambda f: None)

    def match(stem, target):
        return float(np.corrcoef(stems[stem].mean(0), target)[0, 1])

    drums, bass = match("drums", beat), match("bass", line)
    print(f"engine {model.label}; load {loaded - started:.1f}s; "
          f"{seconds}s of audio in {time.time() - loaded:.1f}s")
    print(f"drums stem matches the beat: {drums:.2f}; bass stem matches the bass line: {bass:.2f}")
    if min(drums, bass) < 0.5:
        sys.exit("FAILED: stems do not match the test signal")
    print("OK")


def main():
    parser = argparse.ArgumentParser(prog="stemsplitterz", description="Local six-stem separation")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("helper", help="used by StemSplitterZ.app")
    sub.add_parser("fetch-model", help="download the model once")
    sub.add_parser("separate", help="separate one file").add_argument("file", type=Path)
    sub.add_parser("selftest", help="check the real model on a synthetic song")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.command == "fetch-model":
        from . import engine
        print("Model ready:", engine.load().label)
    elif args.command == "separate":
        print(separate(args.file))
    elif args.command == "selftest":
        selftest()
    elif args.command == "helper":
        from .helper import run
        run()
    else:
        parser.print_help()


if __name__ == "__main__":  # worker processes import this file too
    main()
