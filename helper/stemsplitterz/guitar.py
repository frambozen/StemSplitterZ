"""Splitting the guitar stem into lead and rhythm, by where each sits in the stereo picture.

Rock and pop usually record the rhythm part twice and pan the two takes left and
right, and put the solo, one take, in the middle. Two takes of a part are alike
for a moment but drift apart within tenths of a second; one take heard on both
sides stays the same. So, for every frequency at every moment, the sound that is
alike on both sides and balanced between them goes to the lead, and the rest to
the rhythm. The two always add back up to the guitar stem.

A single mono rhythm guitar, or a solo panned to one side, cannot be split this
way; `report` says when that seems to be the case.

`LeadModel` is the other way: a model trained to hear a lead guitar (a Mel-Band
RoFormer shared by listra92, credited to "Dry Paint Dealer Undr"), run on MLX (on an Intel Mac's AMD GPU,
`TorchLeadModel`, in PyTorch).
It does not depend on the mix, and the rhythm is again what is left. Its licence
is unverified: the repository is tagged openrail++, with no text, and it
gathers models made by others.
"""
import re

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from . import paths

N_FFT, HOP = 4096, 1024
SPAN_T, SPAN_F = 17, 9      # frames (about 0.4 s) and bins (about 100 Hz) a likeness is measured over
ALIKE, SAME = 0.80, 0.98    # coherence from which sound starts to count as one take, and fully does
BLOCK = 512                 # frames (about 12 s) handled at a time, to keep memory modest


def _window():
    return np.hanning(N_FFT + 1)[:-1].astype(np.float32)


def _smooth(x, t, f):
    """The average over a box of t frames by f bins around each point."""
    for axis, size in ((0, t), (1, f)):
        pad = [(0, 0), (0, 0)]
        pad[axis] = (size // 2, size - 1 - size // 2)
        c = np.cumsum(np.pad(x, pad, mode="edge"), axis=axis, dtype=np.float64)
        c = np.insert(c, 0, 0, axis=axis)
        n = c.shape[axis]
        x = ((np.take(c, range(size, n), axis=axis) - np.take(c, range(0, n - size), axis=axis)) / size).astype(np.float32)
    return x


def _likeness(L, R):
    """(coherence, balance) per frame and bin: how alike the two sides are (1: one take on both),
    and which side is louder (-1 left, 0 middle, 1 right)."""
    pl, pr = _smooth(np.abs(L) ** 2, SPAN_T, SPAN_F), _smooth(np.abs(R) ** 2, SPAN_T, SPAN_F)
    cross = L * np.conj(R)
    shared = np.hypot(_smooth(cross.real, SPAN_T, SPAN_F), _smooth(cross.imag, SPAN_T, SPAN_F))
    return shared / np.sqrt(pl * pr + 1e-12), (pl - pr) / (pl + pr + 1e-12)


def split(audio: np.ndarray):
    """(lead, rhythm, report) from a stereo guitar stem (2, n). Worked through in blocks of frames,
    each with enough margin for the smoothing, so memory stays modest for a whole song."""
    n, w = audio.shape[1], _window()
    padded = np.pad(audio.astype(np.float32), ((0, 0), (N_FFT // 2, N_FFT // 2 + HOP)))
    frames = (padded.shape[1] - N_FFT) // HOP + 1
    out = np.zeros((2, N_FFT + HOP * (frames - 1)), np.float32)
    norm = np.zeros(out.shape[1], np.float32)
    sums = np.zeros(4)  # total, wide, middle, one side: shares of the guitar's energy
    for start in range(0, frames, BLOCK):
        end = min(frames, start + BLOCK)
        low, high = max(0, start - SPAN_T), min(frames, end + SPAN_T)
        piece = padded[:, low * HOP:(high - 1) * HOP + N_FFT]
        L, R = np.fft.rfft(sliding_window_view(piece, N_FFT, axis=1)[:, ::HOP] * w, axis=2).astype(np.complex64)
        coherence, balance = (x[start - low:end - low] for x in _likeness(L, R))
        L, R = L[start - low:end - low], R[start - low:end - low]
        middle = np.clip((coherence - ALIKE) / (SAME - ALIKE), 0, 1) * np.clip(1 - 1.5 * np.abs(balance), 0, 1)
        lead = np.fft.irfft(np.stack([L * middle, R * middle]), n=N_FFT, axis=2).astype(np.float32) * w
        for k in range(end - start):
            at = (start + k) * HOP
            out[:, at:at + N_FFT] += lead[:, k]
            norm[at:at + N_FFT] += w * w
        power = np.abs(L) ** 2 + np.abs(R) ** 2
        sums += [power.sum(), (power * (coherence < 0.6)).sum(), (power * middle).sum(),
                 (power * ((coherence > ALIKE) & (np.abs(balance) > 0.4))).sum()]
    lead = (out / np.maximum(norm, 1e-6))[:, N_FFT // 2:N_FFT // 2 + n]
    return lead, audio - lead, report(*(sums[1:] / max(sums[0], 1e-12)))


def report(wide, middle, side) -> dict:
    """Whether the stereo picture looks like double-tracked rhythm with a lead in the middle."""
    if wide < 0.10:
        reason = "mono"        # nothing differs between the sides: one guitar part, or a mono mix
    elif side >= 0.15 and side > middle:
        reason = "lead_side"   # a single take, a sizeable one, sits off to one side: the solo is probably panned
    elif middle < 0.10:
        reason = "no_middle"   # nothing sits alone in the middle to be the lead
    else:
        reason = ""
    return {"suitable": not reason, "reason": reason,
            "wide": round(float(wide), 3), "middle": round(float(middle), 3), "side": round(float(side), 3)}


LEAD_DIR = paths.MODELS / "lead-rhythm"
LEAD_URL = "https://huggingface.co/listra92/MyModels/resolve/aae55d81e0bce315bcb17bcf46c40f23cce41f5b/misc/"
LEAD_CONFIG = "config_mel_band_roformer_Lead_Rhythm_Guitar.yaml"
LEAD_WEIGHTS = "model_mel_band_roformer_ep_72_sdr_3.2232.ckpt"
LEAD_FILES = {  # name: (bytes, sha256), one pinned revision
    LEAD_CONFIG: (2673, "fc47975bba58b7b4c6de363bfe158943092c77bfb0b9a41c0c741eafba330359"),
    LEAD_WEIGHTS: (337073664, "b3c47bca33609ca1ba0bb2d2076410bfd1eb941b051b72afc1f3e24d12b17eef"),
}
LEAD_CHECKED = LEAD_DIR / ".checked"
LEAD_OVERLAP = 2  # windows over each point; 4 sounded no different and took twice as long
SELF_MADE = {"freq_indices", "num_bands_per_freq", "num_freqs_per_band"}  # worked out by the model, not weights


def lead_ready() -> bool:
    from . import engine
    return engine.ready(LEAD_DIR, LEAD_FILES, LEAD_CHECKED)


def lead_config() -> dict:
    import yaml

    class Config(yaml.SafeLoader):
        pass
    Config.add_constructor("tag:yaml.org,2002:python/tuple", lambda loader, node: tuple(loader.construct_sequence(node)))
    return yaml.load((LEAD_DIR / LEAD_CONFIG).read_text(), Loader=Config)


class TorchLeadModel:
    """The lead guitar model in PyTorch (roformer.py), on an Intel Mac's AMD GPU: `lead(stem)` as LeadModel's."""

    def __init__(self, fetching=None):
        from . import checkpoint, engine, roformer
        engine.fetch(LEAD_DIR, LEAD_URL, LEAD_FILES, LEAD_CHECKED, fetching, "Lead/rhythm model")
        import torch
        config = lead_config()
        model = roformer.MelBandRoformer(config["model"])
        weights = checkpoint.load(LEAD_DIR / LEAD_WEIGHTS)
        model.load_state_dict({k: torch.from_numpy(v) for k, v in weights.items()}, strict=True)  # all, or none
        self.model, self.chunk = model.eval(), config["audio"]["chunk_size"]  # onto the GPU in lead()

    def lead(self, stem: np.ndarray, step=None) -> np.ndarray:
        import torch
        from .engine import demix, gpu, trial

        def forward(pieces):
            with torch.no_grad():
                out = self.model(torch.from_numpy(pieces)).numpy()
            torch.mps.empty_cache()
            return out

        with trial("lead-rhythm", "The lead/rhythm model"):
            self.model.to(gpu())
            return demix(np.ascontiguousarray(stem, dtype=np.float32), forward, self.chunk, LEAD_OVERLAP, step)[0]


def lead_model(fetching=None):
    """The lead model this Mac runs: MLX on Apple silicon, PyTorch on an Intel Mac's AMD GPU."""
    from . import engine
    kind = engine.default_engine()
    return ToneLead() if kind == "fake" else LeadModel(fetching) if kind == "mlx" else TorchLeadModel(fetching)


class ToneLead:
    """Test double for LeadModel: a fixed share of the stem. Not a separator."""

    def lead(self, stem, step=None):
        if step:
            step(0.5)
        return stem * 0.3


class LeadModel:
    """The lead guitar model on MLX: `lead(stem)` is the lead part of a stereo guitar stem."""

    def __init__(self, fetching=None):
        from . import checkpoint, engine
        engine.fetch(LEAD_DIR, LEAD_URL, LEAD_FILES, LEAD_CHECKED, fetching, "Lead/rhythm model")
        import mlx.core as mx
        import mlx.nn as nn
        from mlx.utils import tree_flatten
        from mlx_audio_separator.separator.models.roformer.loader import (
            convert_torch_to_mlx_weights, create_mel_band_roformer_mlx)
        from mlx_audio_separator.separator.models.roformer.mel_band_roformer import MaskEstimator

        config = lead_config()
        weights = convert_torch_to_mlx_weights(checkpoint.load(LEAD_DIR / LEAD_WEIGHTS))
        cfg = dict(config["model"])
        # The config counts the output stage's hidden layers; its weights show the linear ones.
        layers = [int(m.group(1)) for k in weights if (m := re.match(r"mask_estimators_0\.to_freqs_0\.layers\.(\d+)\.", k))]
        cfg["mask_estimator_depth"] = max(layers) // 2 + 1
        # In the original, the transformers are always four times wide and mlp_expansion_factor is the
        # output stage's alone; mlx-audio-separator uses it for both, so the output stages are rebuilt.
        model = create_mel_band_roformer_mlx({**config, "model": {**cfg, "mlp_expansion_factor": 4}})
        inputs = tuple(int(2 * f * (2 if cfg["stereo"] else 1)) for f in model.num_freqs_per_band.tolist())
        for i in range(cfg["num_stems"]):
            setattr(model, f"mask_estimators_{i}", MaskEstimator(
                dim=cfg["dim"], dim_inputs=inputs, depth=cfg["mask_estimator_depth"],
                mlp_expansion_factor=cfg["mlp_expansion_factor"]))
        model.final_norm = nn.Identity()  # this checkpoint was trained without one
        params = dict(tree_flatten(model.parameters()))
        missing = set(params) - set(weights) - SELF_MADE
        unexpected = set(weights) - set(params)
        misshapen = [k for k in set(params) & set(weights) if params[k].shape != weights[k].shape]
        if missing or unexpected or misshapen:  # never run on weights that did not all load
            from .audio import StemError
            raise StemError("model", f"lead/rhythm weights do not fit: {sorted(missing | unexpected | set(misshapen))[:3]}")
        model.load_weights(list(weights.items()), strict=False)  # strict would also ask for SELF_MADE
        model.eval()
        mx.eval(model.parameters())
        self.model, self.chunk = model, config["audio"]["chunk_size"]

    def lead(self, stem: np.ndarray, step=None) -> np.ndarray:
        import mlx.core as mx
        from .engine import demix

        def forward(pieces):
            out = self.model(mx.array(pieces))
            mx.eval(out)
            out = np.array(out)
            return out if out.ndim == 4 else out[:, None]  # one stem comes back without its own axis

        lead = demix(np.ascontiguousarray(stem, dtype=np.float32), forward, self.chunk, LEAD_OVERLAP, step)[0]
        mx.clear_cache()
        return lead
