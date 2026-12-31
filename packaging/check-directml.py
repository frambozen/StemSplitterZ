"""On Windows, with DirectML downloaded (helper/stemsplitterz/cuda.py): each model's network gives the same numbers on
DirectML as on the processor, the standard model's FFTs taken to the processor around it as the app does.

    python packaging/check-directml.py

The helper's folder must be on PYTHONPATH. Without a graphics card, DirectML runs on Windows' own software device
(WARP), slowly, which is what a build machine has: it shows the networks run there and give the right stems, not
how fast a real card is."""
import sys

from stemsplitterz import engine, mdx23c, roformer  # first: its paths put the downloaded PyTorch before the app's

import torch  # noqa: E402
import torch_directml  # noqa: E402

names = [torch_directml.device_name(i) for i in range(torch_directml.device_count())]
print(f"PyTorch {torch.__version__}, DirectML devices: {names or 'none'}")
if not names:
    print("::warning::DirectML has no device here (not even Windows' software one): nothing checked")
    sys.exit(0)
card = torch_directml.device()
torch.manual_seed(0)


def same(name, model, audio, tolerance=1e-3):
    model = model.eval()
    with torch.no_grad():
        on_processor = model(audio)
        model.to(card)
        on_card = model(audio.to(card)).cpu()
        model.cpu()
    worst = float((on_card - on_processor).abs().max() / (on_processor.abs().max() + 1e-9))
    print(f"{name}: shape {tuple(on_card.shape)}, largest difference {worst:.2e} of the largest value")
    if not worst < tolerance:
        sys.exit(f"{name} gives other numbers on DirectML than on the processor ({worst:.2e})")


# High quality's network (BS-RoFormer), small: the same layers as the real one.
same("BS-RoFormer", roformer.BSRoformer({
    "dim": 32, "depth": 2, "stereo": True, "num_stems": 3, "time_transformer_depth": 1,
    "freq_transformer_depth": 1, "freqs_per_bands": [2] * 4 + [8] * 4 + [16] * 2 + [57],
    "dim_head": 16, "heads": 2, "mask_estimator_depth": 2, "mlp_expansion_factor": 4,
    "stft_n_fft": 256, "stft_hop_length": 64, "stft_win_length": 256, "stft_normalized": False}),
    torch.randn(1, 2, 8000) * 0.1)
# The lead guitar's (Mel-Band RoFormer) and the kick's (MDX23C TFC-TDF).
same("Mel-Band RoFormer", roformer.MelBandRoformer({
    "dim": 32, "depth": 1, "stereo": True, "num_stems": 1, "time_transformer_depth": 1,
    "freq_transformer_depth": 1, "num_bands": 16, "dim_head": 16, "heads": 2, "sample_rate": 44100,
    "stft_n_fft": 512, "stft_hop_length": 128, "stft_win_length": 512, "stft_normalized": False,
    "mask_estimator_depth": 2, "mlp_expansion_factor": 2}), torch.randn(1, 2, 16256) * 0.1)
same("MDX23C", mdx23c.TfcTdfNet({
    "audio": {"chunk_size": 16256, "dim_f": 256, "n_fft": 512, "hop_length": 128, "num_channels": 2},
    "model": {"act": "gelu", "bottleneck_factor": 4, "growth": 8, "norm": "InstanceNorm",
              "num_blocks_per_scale": 1, "num_channels": 8, "num_scales": 2, "num_subbands": 4, "scale": [2, 2]},
    "training": {"instruments": ["kick", "snare"], "target_instrument": None}}), torch.randn(1, 2, 16256) * 0.1)
# The standard model's (HTDemucs), small, with its FFTs on the processor (engine._demucs_ffts_on_processor).
from demucs.htdemucs import HTDemucs  # noqa: E402

engine._demucs_ffts_on_processor()
same("HTDemucs", HTDemucs(["drums", "bass"], channels=8, t_layers=1, segment=1), torch.randn(1, 2, 44100) * 0.1)
print("OK: every network gives the processor's numbers on DirectML")
