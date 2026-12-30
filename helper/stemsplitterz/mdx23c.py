"""MDX23C (TFC-TDF v3) in PyTorch, for a good enough GPU (an Intel Mac's AMD Radeon, an NVIDIA card): DrumSep, which splits the kick off the drums,
where MLX (Apple silicon) is not there.

ZFTurbo's design, so DrumSep's checkpoint loads as it is (its names included); it splits as the MLX one does
(checked on the same piece). The FFTs run on the processor: PyTorch 2.2 has none on Metal.
"""
import torch
from torch import nn


def norm(kind, channels):
    if kind == "BatchNorm":
        return nn.BatchNorm2d(channels)
    if kind == "InstanceNorm":
        return nn.InstanceNorm2d(channels, affine=True)
    if kind and kind.startswith("GroupNorm"):
        return nn.GroupNorm(int(kind.replace("GroupNorm", "")), channels)
    return nn.Identity()


def activation(kind):
    if kind == "gelu":
        return nn.GELU()
    if kind == "relu":
        return nn.ReLU()
    if kind.startswith("elu"):
        return nn.ELU(float(kind.replace("elu", "")))
    raise ValueError(f"unknown activation {kind}")


class Scale(nn.Module):
    """Down (a strided convolution) or up (a transposed one) by `scale`."""

    def __init__(self, c_in, c_out, scale, kind, act, up):
        super().__init__()
        conv = nn.ConvTranspose2d if up else nn.Conv2d
        self.conv = nn.Sequential(norm(kind, c_in), activation(act), conv(c_in, c_out, scale, scale, bias=False))

    def forward(self, x):
        return self.conv(x)


class TfcTdf(nn.Module):
    def __init__(self, c_in, c, blocks, f, bottleneck, kind, act):
        super().__init__()
        self.blocks = nn.ModuleList()
        for _ in range(blocks):
            block = nn.Module()
            block.tfc1 = nn.Sequential(norm(kind, c_in), activation(act), nn.Conv2d(c_in, c, 3, 1, 1, bias=False))
            block.tdf = nn.Sequential(norm(kind, c), activation(act), nn.Linear(f, f // bottleneck, bias=False),
                                      norm(kind, c), activation(act), nn.Linear(f // bottleneck, f, bias=False))
            block.tfc2 = nn.Sequential(norm(kind, c), activation(act), nn.Conv2d(c, c, 3, 1, 1, bias=False))
            block.shortcut = nn.Conv2d(c_in, c, 1, 1, 0, bias=False)
            self.blocks.append(block)
            c_in = c

    def forward(self, x):
        for block in self.blocks:
            s = block.shortcut(x)
            x = block.tfc1(x)
            x = x + block.tdf(x)
            x = block.tfc2(x)
            x = x + s
        return x


class TfcTdfNet(nn.Module):
    def __init__(self, config):
        super().__init__()
        m, a, t = config["model"], config["audio"], config["training"]
        kind, act = m.get("norm"), m.get("act", "gelu")
        self.stems = 1 if t.get("target_instrument") else len(t["instruments"])
        self.subbands = m["num_subbands"]
        dim_c = self.subbands * a["num_channels"] * 2
        scale, blocks, c, growth = tuple(m["scale"]), m["num_blocks_per_scale"], m["num_channels"], m["growth"]
        bottleneck, f = m["bottleneck_factor"], a["dim_f"] // self.subbands
        self.first_conv = nn.Conv2d(dim_c, c, 1, 1, 0, bias=False)
        self.encoder_blocks = nn.ModuleList()
        for _ in range(m["num_scales"]):
            block = nn.Module()
            block.tfc_tdf = TfcTdf(c, c, blocks, f, bottleneck, kind, act)
            block.downscale = Scale(c, c + growth, scale, kind, act, up=False)
            f, c = f // scale[1], c + growth
            self.encoder_blocks.append(block)
        self.bottleneck_block = TfcTdf(c, c, blocks, f, bottleneck, kind, act)
        self.decoder_blocks = nn.ModuleList()
        for _ in range(m["num_scales"]):
            block = nn.Module()
            block.upscale = Scale(c, c - growth, scale, kind, act, up=True)
            f, c = f * scale[1], c - growth
            block.tfc_tdf = TfcTdf(2 * c, c, blocks, f, bottleneck, kind, act)
            self.decoder_blocks.append(block)
        self.final_conv = nn.Sequential(nn.Conv2d(c + dim_c, c, 1, 1, 0, bias=False), activation(act),
                                        nn.Conv2d(c, self.stems * dim_c, 1, 1, 0, bias=False))
        self.n_fft, self.hop, self.dim_f = a["n_fft"], a["hop_length"], a["dim_f"]

    def spectrum(self, x):  # (b, c, n) -> (b, c 2, dim_f, t), on the processor
        b, c, n = x.shape
        window = torch.hann_window(self.n_fft, periodic=True)
        x = torch.stft(x.reshape(-1, n), n_fft=self.n_fft, hop_length=self.hop, window=window, center=True,
                       return_complex=True)
        x = torch.view_as_real(x).permute(0, 3, 1, 2)
        return x.reshape(b, c * 2, -1, x.shape[-1])[..., :self.dim_f, :]

    def sound(self, x):  # (b, stems, c 2, dim_f, t) -> (b, stems, c, n), on the processor
        lead, (c2, f, t) = x.shape[:-3], x.shape[-3:]
        full = self.n_fft // 2 + 1
        x = torch.cat([x, torch.zeros(*lead, c2, full - f, t)], -2)
        x = x.reshape(-1, 2, full, t).permute(0, 2, 3, 1)
        x = torch.complex(x[..., 0].contiguous(), x[..., 1].contiguous())
        window = torch.hann_window(self.n_fft, periodic=True)
        x = torch.istft(x, n_fft=self.n_fft, hop_length=self.hop, window=window, center=True)
        return x.reshape(*lead, c2 // 2, -1)

    def forward(self, audio):
        device = next(self.parameters()).device
        mix = x = self.spectrum(audio.cpu())
        b, c, f, t = x.shape
        mix = x = x.reshape(b, c, self.subbands, f // self.subbands, t).reshape(b, c * self.subbands, -1, t).to(device)
        first = x = self.first_conv(x)
        x = x.transpose(-1, -2)
        skips = []
        for block in self.encoder_blocks:
            x = block.tfc_tdf(x)
            skips.append(x)
            x = block.downscale(x)
        x = self.bottleneck_block(x)
        for block in self.decoder_blocks:
            x = block.upscale(x)
            x = block.tfc_tdf(torch.cat([x, skips.pop()], 1))
        x = x.transpose(-1, -2) * first
        x = self.final_conv(torch.cat([mix, x], 1)).cpu()
        b, c, f, t = x.shape
        x = x.reshape(b, c // self.subbands, self.subbands, f, t).reshape(b, c // self.subbands, f * self.subbands, t)
        return self.sound(x.reshape(b, self.stems, -1, f * self.subbands, t))
