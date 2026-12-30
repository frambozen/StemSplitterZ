"""BS-RoFormer and Mel-Band RoFormer in PyTorch, for a good enough GPU (an Intel Mac's AMD Radeon, an NVIDIA card), where MLX (Apple silicon) is
not there: High quality (BS-RoFormer SW) and the lead guitar (a Mel-Band RoFormer).

lucidrains' designs as ZFTurbo trains them, so the weights load as they are (their names included); they split
as the MLX ones do (checked on the same piece). Two changes, neither changing a sum:
the FFTs and complex numbers run on the processor (PyTorch 2.2 has neither on Metal), and the transformers
take a few sequences at a time (all 62 bands at once need 2.5 GB at a time, too much for a 4-8 GB card).
"""
import json
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from torch import nn

BANDS_AT_ONCE, FRAMES_AT_ONCE = 4, 256


def in_parts(run, x, size):
    return torch.cat([run(x[i:i + size]) for i in range(0, x.shape[0], size)])


class RMSNorm(nn.Module):
    def __init__(self, dim):
        super().__init__()
        self.scale = dim ** 0.5
        self.gamma = nn.Parameter(torch.ones(dim))

    def forward(self, x):
        return F.normalize(x, dim=-1) * self.scale * self.gamma


class Rotary(nn.Module):
    def __init__(self, dim, theta=10000):
        super().__init__()
        self.freqs = nn.Parameter(1.0 / (theta ** (torch.arange(0, dim, 2)[: dim // 2].float() / dim)),
                                  requires_grad=False)

    def rotate(self, t):  # (b h n d), pairs side by side
        f = torch.arange(t.shape[-2], device=t.device, dtype=self.freqs.dtype)[:, None] * self.freqs
        f = f.repeat_interleave(2, dim=-1)
        pairs = t.unflatten(-1, (-1, 2))
        half = torch.stack((-pairs[..., 1], pairs[..., 0]), dim=-1).flatten(-2)
        return t * f.cos() + half * f.sin()


class Attention(nn.Module):
    def __init__(self, dim, heads, dim_head, rotary):
        super().__init__()
        self.heads = heads
        self.norm = RMSNorm(dim)
        self.to_qkv = nn.Linear(dim, heads * dim_head * 3, bias=False)
        self.to_gates = nn.Linear(dim, heads)
        self.to_out = nn.Sequential(nn.Linear(heads * dim_head, dim, bias=False), nn.Identity())
        self.rotary_embed = rotary

    def forward(self, x):
        x = self.norm(x)
        b, n, _ = x.shape
        q, k, v = self.to_qkv(x).view(b, n, 3, self.heads, -1).permute(2, 0, 3, 1, 4)
        q, k = self.rotary_embed.rotate(q), self.rotary_embed.rotate(k)
        out = F.scaled_dot_product_attention(q, k, v)
        out = out * self.to_gates(x).permute(0, 2, 1)[..., None].sigmoid()
        return self.to_out(out.permute(0, 2, 1, 3).reshape(b, n, -1))


class FeedForward(nn.Module):
    def __init__(self, dim, mult=4):
        super().__init__()
        self.net = nn.Sequential(RMSNorm(dim), nn.Linear(dim, dim * mult), nn.GELU(), nn.Identity(),
                                 nn.Linear(dim * mult, dim), nn.Identity())

    def forward(self, x):
        return self.net(x)


class Transformer(nn.Module):
    def __init__(self, dim, depth, heads, dim_head, rotary, norm_output=False):
        super().__init__()
        self.layers = nn.ModuleList(nn.ModuleList([Attention(dim, heads, dim_head, rotary), FeedForward(dim)])
                                    for _ in range(depth))
        self.norm = RMSNorm(dim) if norm_output else nn.Identity()

    def forward(self, x):
        for attn, ff in self.layers:
            x = attn(x) + x
            x = ff(x) + x
        return self.norm(x)


def transform(layers, x):
    """The time and frequency transformers in turn, on b t bands d, a few sequences at a time."""
    b, t, bands, d = x.shape
    for time_t, freq_t in layers:
        x = in_parts(time_t, x.permute(0, 2, 1, 3).reshape(b * bands, t, d), BANDS_AT_ONCE)
        x = x.view(b, bands, t, d).permute(0, 2, 1, 3)
        x = in_parts(freq_t, x.reshape(b * t, bands, d), FRAMES_AT_ONCE).view(b, t, bands, d)
    return x


def spectrum(audio, stft):
    """(b, s, n) on the processor -> (b, f s, t, 2): each frequency's channels side by side."""
    b, s, n = audio.shape
    window = torch.hann_window(stft["win_length"])
    spec = torch.view_as_real(torch.stft(audio.reshape(b * s, n), **stft, window=window, return_complex=True))
    f, t = spec.shape[1:3]
    return spec.view(b, s, f, t, 2).permute(0, 2, 1, 3, 4).reshape(b, f * s, t, 2)


def sound(spec, stft, channels, n):
    """(b, stems, f s, t) complex -> (b, stems, s, n)."""
    b, stems, fs, t = spec.shape
    spec = spec.view(b, stems, fs // channels, channels, t).permute(0, 1, 3, 2, 4).reshape(-1, fs // channels, t)
    window = torch.hann_window(stft["win_length"])
    return torch.istft(spec, **stft, window=window, length=n).view(b, stems, channels, n)


def mlp(dim_in, dim_out, dim_hidden, depth):
    dims = (dim_in, *((dim_hidden,) * (depth - 1)), dim_out)
    layers = []
    for i, (a, b) in enumerate(zip(dims[:-1], dims[1:])):
        layers.append(nn.Linear(a, b))
        if i < len(dims) - 2:
            layers.append(nn.Tanh())
    return nn.Sequential(*layers)


class BandSplit(nn.Module):
    def __init__(self, dim, dims_in):
        super().__init__()
        self.dims_in = dims_in
        self.to_features = nn.ModuleList(nn.Sequential(RMSNorm(d), nn.Linear(d, dim)) for d in dims_in)

    def forward(self, x):
        return torch.stack([f(part) for part, f in zip(x.split(self.dims_in, dim=-1), self.to_features)], dim=-2)


class MaskEstimator(nn.Module):
    def __init__(self, dim, dims_in, depth, mult):
        super().__init__()
        self.to_freqs = nn.ModuleList(nn.Sequential(mlp(dim, d * 2, dim * mult, depth), nn.GLU(dim=-1))
                                      for d in dims_in)

    def forward(self, x):
        return torch.cat([f(band) for band, f in zip(x.unbind(dim=-2), self.to_freqs)], dim=-1)


class BSRoformer(nn.Module):
    def __init__(self, c):
        super().__init__()
        self.channels = 2 if c["stereo"] else 1
        dims_in = [f * 2 * self.channels for f in c["freqs_per_bands"]]
        time_rotary, freq_rotary = Rotary(c["dim_head"]), Rotary(c["dim_head"])
        self.band_split = BandSplit(c["dim"], dims_in)
        self.layers = nn.ModuleList(nn.ModuleList([
            Transformer(c["dim"], c["time_transformer_depth"], c["heads"], c["dim_head"], time_rotary),
            Transformer(c["dim"], c["freq_transformer_depth"], c["heads"], c["dim_head"], freq_rotary)])
            for _ in range(c["depth"]))
        self.final_norm = RMSNorm(c["dim"])
        self.mask_estimators = nn.ModuleList(MaskEstimator(c["dim"], dims_in, c["mask_estimator_depth"],
                                                           c["mlp_expansion_factor"]) for _ in range(c["num_stems"]))
        self.stft = dict(n_fft=c["stft_n_fft"], hop_length=c["stft_hop_length"], win_length=c["stft_win_length"],
                         normalized=c["stft_normalized"])

    def forward(self, audio):  # (b, channels, samples) -> (b, stems, channels, samples), on the processor
        device, n = next(self.parameters()).device, audio.shape[-1]
        spec = spectrum(audio.cpu(), self.stft)                                          # b (f s) t c
        b, fs, t, _ = spec.shape
        x = self.band_split(spec.permute(0, 2, 1, 3).reshape(b, t, -1).to(device))      # b t bands d
        x = self.final_norm(transform(self.layers, x))
        mask = torch.stack([m(x).cpu() for m in self.mask_estimators], dim=1)            # b n t (f c)
        stems = mask.shape[1]
        mask = torch.view_as_complex(mask.view(b, stems, t, fs, 2).permute(0, 1, 3, 2, 4).contiguous())
        spec = torch.view_as_complex(spec.contiguous())[:, None] * mask                  # b n (f s) t
        return sound(spec, self.stft, self.channels, n)


def mel_filters(rate, n_fft, bands):
    """librosa.filters.mel(sr=rate, n_fft=n_fft, n_mels=bands) with its defaults (Slaney's mel scale,
    Slaney's area normalisation), as the model was trained with; only which weights are above 0 matters here."""
    def to_mel(hz):
        hz = np.asarray(hz, float)
        mel = hz / (200.0 / 3)
        return np.where(hz >= 1000.0, 15.0 + np.log(np.maximum(hz, 1e-10) / 1000.0) / (np.log(6.4) / 27.0), mel)

    def to_hz(mel):
        return np.where(mel >= 15.0, 1000.0 * np.exp(np.log(6.4) / 27.0 * (mel - 15.0)), mel * 200.0 / 3)

    freqs = np.linspace(0, rate / 2, n_fft // 2 + 1)
    edges = to_hz(np.linspace(to_mel(0.0), to_mel(rate / 2), bands + 2))
    widths, ramps = np.diff(edges), np.subtract.outer(edges, freqs)
    weights = np.maximum(0, np.minimum(-ramps[:-2] / widths[:-1, None], ramps[2:] / widths[1:, None]))
    return weights * (2.0 / (edges[2:] - edges[:-2]))[:, None]


class MelBandRoformer(nn.Module):
    def __init__(self, c):
        super().__init__()
        self.channels = 2 if c["stereo"] else 1
        bank = mel_filters(c["sample_rate"], c["stft_n_fft"], c["num_bands"])
        bank[0, 0] = bank[-1, -1] = 1.0  # the lowest and highest frequencies in a band too, as in the original
        bands = bank > 0
        indices = np.concatenate([np.nonzero(band)[0] for band in bands])
        if self.channels == 2:
            indices = np.stack([indices * 2, indices * 2 + 1], axis=-1).reshape(-1)
        self.indices = torch.from_numpy(indices)
        self.shared = torch.from_numpy(bands.sum(0)).float().repeat_interleave(self.channels)  # bands per frequency
        dims_in = [int(f) * 2 * self.channels for f in bands.sum(1)]
        time_rotary, freq_rotary = Rotary(c["dim_head"]), Rotary(c["dim_head"])
        self.band_split = BandSplit(c["dim"], dims_in)
        self.layers = nn.ModuleList(nn.ModuleList([
            Transformer(c["dim"], c["time_transformer_depth"], c["heads"], c["dim_head"], time_rotary, True),
            Transformer(c["dim"], c["freq_transformer_depth"], c["heads"], c["dim_head"], freq_rotary, True)])
            for _ in range(c["depth"]))
        # Its output stages count hidden layers: depth 2 is three linear layers.
        self.mask_estimators = nn.ModuleList(MaskEstimator(c["dim"], dims_in, c["mask_estimator_depth"] + 1,
                                                           c["mlp_expansion_factor"]) for _ in range(c["num_stems"]))
        self.stft = dict(n_fft=c["stft_n_fft"], hop_length=c["stft_hop_length"], win_length=c["stft_win_length"],
                         normalized=c["stft_normalized"])

    def forward(self, audio):  # (b, channels, samples) -> (b, stems, channels, samples), on the processor
        device, n = next(self.parameters()).device, audio.shape[-1]
        spec = spectrum(audio.cpu(), self.stft)                                          # b (f s) t c
        b, fs, t, _ = spec.shape
        x = spec[:, self.indices].permute(0, 2, 1, 3).reshape(b, t, -1)                  # each band's frequencies
        x = transform(self.layers, self.band_split(x.to(device)))
        mask = torch.stack([m(x).cpu() for m in self.mask_estimators], dim=1)            # b n t (f' c)
        stems = mask.shape[1]
        mask = torch.view_as_complex(mask.view(b, stems, t, -1, 2).permute(0, 1, 3, 2, 4).contiguous())
        # A frequency in two bands gets the average of their masks.
        summed = torch.zeros(b, stems, fs, t, dtype=mask.dtype).index_add_(2, self.indices, mask)
        mask = summed / self.shared.clamp(min=1e-8)[:, None]
        spec = torch.view_as_complex(spec.contiguous())[:, None] * mask                  # b n (f s) t
        return sound(spec, self.stft, self.channels, n)


DTYPES = {"F32": np.float32, "F16": np.float16, "BF16": None, "I64": np.int64, "I32": np.int32}


def read_safetensors(path: Path) -> dict:
    """{name: tensor} from a .safetensors file: an 8-byte header length, a JSON header, then the raw data."""
    data = np.memmap(path, dtype=np.uint8, mode="r")
    size = int(np.frombuffer(data[:8], "<u8")[0])
    header = json.loads(bytes(data[8:8 + size]))
    tensors = {}
    for name, info in header.items():
        if name == "__metadata__":
            continue
        start, end = info["data_offsets"]
        kind = DTYPES.get(info["dtype"])
        if kind is None:
            raise ValueError(f"{name}: {info['dtype']} is not read here")
        raw = np.frombuffer(data[8 + size + start:8 + size + end], kind).reshape(info["shape"])
        tensors[name] = torch.from_numpy(raw.astype(np.float32) if kind == np.float16 else raw.copy())
    return tensors
