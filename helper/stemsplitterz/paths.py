"""Where StemSplitterZ keeps things. Every location can be overridden for tests."""
import os
import sys
from pathlib import Path

# The app's own files (models, settings, the engine's Python): macOS's Application Support, Windows' local AppData.
_HOME = (Path(os.environ.get("LOCALAPPDATA", "~/AppData/Local")) if sys.platform == "win32"
         else Path("~/Library/Application Support")) / "StemSplitterZ"
SUPPORT = Path(os.environ.get("SSZ_SUPPORT", str(_HOME))).expanduser()
OUTPUT = Path(os.environ.get("SSZ_OUTPUT", "~/Music/StemSplitterZ")).expanduser()
MODELS = SUPPORT / "models"
# PyTorch's CUDA build, downloaded once for an NVIDIA card (cuda.py): found before the processor-only one.
CUDA = SUPPORT / "cuda"
# Or PyTorch 2.4 with DirectML, for an AMD or Intel card (cuda.py too): found before it the same way.
DIRECTML = SUPPORT / "directml"
for _gpu in (CUDA, DIRECTML):
    if (_gpu / "torch").is_dir() and str(_gpu) not in sys.path:
        sys.path.insert(0, str(_gpu))
# Programs the helper starts (ffmpeg, yt-dlp, speech) without a console window of their own: the app starts the
# helper without one, and on Windows each console program would otherwise flash one on the screen.
QUIET = {"creationflags": 0x08000000} if sys.platform == "win32" else {}  # CREATE_NO_WINDOW
READY = MODELS / ".ready"
CACHE = SUPPORT / "cache"
PREVIEW = SUPPORT / "preview"  # stems still being split


def prepare_environment() -> None:
    """Keep model files in our own folder. Must run before an engine is imported."""
    MODELS.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("DEMUCS_MLX_CACHE_DIR", str(MODELS / "mlx"))
    os.environ.setdefault("HF_HOME", str(MODELS / "hf"))
    os.environ.setdefault("TORCH_HOME", str(MODELS / "torch"))
    # On an Intel Mac's GPU, what PyTorch 2.2 cannot do there (the FFTs) is done on the processor.
    os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    if READY.exists():  # model already on disk: never touch the network again
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
