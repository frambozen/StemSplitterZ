"""Runs htdemucs_6s: MLX on Apple silicon, PyTorch on Intel Macs."""
import math
import os
import platform
import sys

import numpy as np

from . import STEMS, paths

MODEL = "htdemucs_6s"
OVERLAP = 0.25


class Cancelled(Exception):
    pass


def default_engine() -> str:
    forced = os.environ.get("SSZ_ENGINE")
    if forced:
        return forced
    return "mlx" if sys.platform == "darwin" and platform.machine() == "arm64" else "torch"


class MLXEngine:
    label = "MLX (Apple GPU)"

    def __init__(self):
        import mlx.core as mx
        from demucs_mlx import Separator

        # MLX otherwise keeps gigabytes of freed buffers for reuse.
        mx.set_cache_limit(1 << 30)
        memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
        self.batch = 2 if memory > 12 << 30 else 1
        self.model = Separator(MODEL).model
        self.sources = list(self.model.sources)

    def run(self, mix: np.ndarray, step, level=None) -> dict:
        import mlx.core as mx
        from demucs_mlx.apply_mlx import apply_model

        inner = getattr(self.model, "models", [self.model])[0]
        stride = int((1 - OVERLAP) * int(inner.samplerate * inner.segment))
        total = math.ceil(math.ceil(mix.shape[1] / stride) / self.batch)
        calls = 0

        def tick():  # called by demucs-mlx before each batch
            nonlocal calls
            calls += 1
            step(min(calls / (total + 2), 0.98))

        out = apply_model(self.model, mx.array(mix)[None], shifts=0, overlap=OVERLAP,
                          batch_size=self.batch, _check_cancel=tick)
        mx.eval(out)
        result = np.array(out[0])
        del out
        mx.clear_cache()
        return dict(zip(self.sources, result))


class TorchEngine:
    label = "PyTorch (CPU)"

    def __init__(self):
        from demucs.pretrained import get_model
        self.model = get_model(MODEL)
        self.sources = list(self.model.sources)

    def run(self, mix: np.ndarray, step, level=None) -> dict:
        import torch
        from demucs.apply import apply_model

        length = mix.shape[1]

        def callback(info):
            if info["state"] == "end":
                step(min(info["segment_offset"] / length, 0.98))

        wav = torch.from_numpy(mix)
        # Pieces of one song share the whole song's level.
        mean, std = level or (wav.mean(), wav.mean(0).std() + 1e-8)
        with torch.no_grad():
            out = apply_model(self.model, ((wav - mean) / std)[None], shifts=0, split=True,
                              overlap=OVERLAP, device="cpu", callback=callback)[0]
        return dict(zip(self.sources, (out * std + mean).numpy()))


class ToneEngine:
    """Test double: six quiet copies that sum to the input. Not a separator."""
    label = "TEST ENGINE, not real separation"

    def run(self, mix, step, level=None):
        import time
        for i in range(10):
            step(i / 10)
            time.sleep(float(os.environ.get("SSZ_FAKE_DELAY", "0")))
        return {name: mix * ((i + 1) / 21) for i, name in enumerate(STEMS)}


def load():
    paths.prepare_environment()
    kind = default_engine()
    engine = {"mlx": MLXEngine, "torch": TorchEngine, "fake": ToneEngine}[kind]()
    if kind != "fake":
        paths.READY.touch()
    return engine
