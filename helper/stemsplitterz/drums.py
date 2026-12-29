"""Splitting the kick drum off the drum stem.

DrumSep (MDX23C, 5 stems: kick, snare, toms, hi-hat, cymbals, by jarredou) hears each
piece of a kit; only its kick is kept. On MLX on Apple silicon, in PyTorch on an Intel Mac's AMD GPU. The drums are then the drum stem minus that
kick, so the two always add back up to it, and anything DrumSep cannot place (hand
percussion such as congas) stays with the drums. The author's own upload is gone;
this is the copy on two independent mirrors, which match. No licence was published.
"""
import numpy as np

from . import paths

KICK_DIR = paths.MODELS / "drumsep"
KICK_URL = "https://huggingface.co/xavriley/source_separation_mirror/resolve/da6dc5af5458a296e04cbf52b97babced90eb908/"
KICK_CONFIG = "config_mdx23c_drumsep2025.yaml"
KICK_WEIGHTS = "drumsep_5stems_mdx23c_jarredou.ckpt"
KICK_FILES = {  # name: (bytes, sha256), one pinned revision
    KICK_CONFIG: (1284, "d2962f43d6682e8ea84e77fb50a2680e4641ba1749ee95f8ea6e96bba3278944"),
    KICK_WEIGHTS: (437648758, "1f8e636fb674b88a52c8399fde9a4ebe2b72b065ca07eed4e03ab1c9f0bfb2e0"),
}
KICK_CHECKED = KICK_DIR / ".checked"
KICK_OVERLAP = 2


def kick_ready() -> bool:
    from . import engine
    return engine.ready(KICK_DIR, KICK_FILES, KICK_CHECKED)


class KickModel:
    """DrumSep on MLX: `kick(drums)` is the kick of a stereo drum stem."""

    def __init__(self, fetching=None):
        from . import checkpoint, engine
        engine.fetch(KICK_DIR, KICK_URL, KICK_FILES, KICK_CHECKED, fetching, "DrumSep")
        import mlx.core as mx
        import yaml
        from mlx.utils import tree_flatten
        from mlx_audio_separator.separator.models.mdxc.loader import (
            convert_mdx23c_torch_to_mlx_weights, create_mdx23c_model)

        mx.set_cache_limit(1 << 30)  # MLX otherwise keeps every freed buffer: 11 GB within minutes
        config = yaml.safe_load((KICK_DIR / KICK_CONFIG).read_text())
        weights = convert_mdx23c_torch_to_mlx_weights(checkpoint.load(KICK_DIR / KICK_WEIGHTS))
        model = create_mdx23c_model(config)
        params = dict(tree_flatten(model.parameters()))
        wrong = (set(params) ^ set(weights)) | {k for k in set(params) & set(weights) if params[k].shape != weights[k].shape}
        if wrong:  # the converter drops names it does not know; never run on half the weights
            from .audio import StemError
            raise StemError("model", f"DrumSep weights do not fit: {sorted(wrong)[:3]}")
        model.load_weights(list(weights.items()), strict=True)
        model.eval()
        mx.eval(model.parameters())
        self.model, self.chunk = model, config["audio"]["chunk_size"]
        self.index = list(config["training"]["instruments"]).index("kick")

    def kick(self, drums: np.ndarray, step=None) -> np.ndarray:
        import mlx.core as mx
        from .engine import demix

        def forward(pieces):
            out = self.model(mx.array(pieces))[:, self.index:self.index + 1]
            mx.eval(out)
            result = np.array(out)
            del out
            mx.clear_cache()
            return result

        return demix(np.ascontiguousarray(drums, dtype=np.float32), forward, self.chunk, KICK_OVERLAP, step)[0]


class TorchKickModel:
    """DrumSep in PyTorch (mdx23c.py), on an Intel Mac's AMD GPU: `kick(drums)` as KickModel's."""

    def __init__(self, fetching=None):
        from . import checkpoint, engine, mdx23c
        engine.fetch(KICK_DIR, KICK_URL, KICK_FILES, KICK_CHECKED, fetching, "DrumSep")
        import torch
        import yaml
        config = yaml.safe_load((KICK_DIR / KICK_CONFIG).read_text())
        model = mdx23c.TfcTdfNet(config)
        weights = checkpoint.load(KICK_DIR / KICK_WEIGHTS)
        model.load_state_dict({k: torch.from_numpy(v) for k, v in weights.items()}, strict=True)  # all, or none
        self.model, self.chunk = model.eval(), config["audio"]["chunk_size"]  # onto the GPU in kick()
        self.index = list(config["training"]["instruments"]).index("kick")

    def kick(self, drums: np.ndarray, step=None) -> np.ndarray:
        import torch
        from .engine import demix, gpu, trial

        def forward(pieces):
            with torch.no_grad():
                out = self.model(torch.from_numpy(pieces))[:, self.index:self.index + 1].numpy()
            torch.mps.empty_cache()
            return out

        with trial("drumsep", "DrumSep"):
            self.model.to(gpu())
            return demix(np.ascontiguousarray(drums, dtype=np.float32), forward, self.chunk, KICK_OVERLAP, step)[0]


def model(fetching=None):
    """The kick model this Mac runs: MLX on Apple silicon, PyTorch on an Intel Mac's AMD GPU."""
    from . import engine
    kind = engine.default_engine()
    return ToneKick() if kind == "fake" else KickModel(fetching) if kind == "mlx" else TorchKickModel(fetching)


class ToneKick:
    """Test double for KickModel: a fixed share of the drums. Not a separator."""

    def kick(self, drums, step=None):
        if step:
            step(0.5)
        return drums * 0.4
