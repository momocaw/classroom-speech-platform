"""Set cache paths for this Python process and its children before importing ML libraries."""
import os
from pathlib import Path
import sys
import tempfile
import warnings

CACHE = Path(__file__).resolve().parent / ".cache"


def configure():
    folders = {
        "tmp": ("TMPDIR", "TEMP", "TMP"),
        "pip": ("PIP_CACHE_DIR",),
        "huggingface": ("HF_HOME",),
        "huggingface/hub": ("HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE"),
        "huggingface/datasets": ("HF_DATASETS_CACHE",),
        "torch": ("TORCH_HOME",),
        "torch/extensions": ("TORCH_EXTENSIONS_DIR",),
        "torch/inductor": ("TORCHINDUCTOR_CACHE_DIR",),
        "triton": ("TRITON_CACHE_DIR",),
        "cuda": ("CUDA_CACHE_PATH",),
        "matplotlib": ("MPLCONFIGDIR",),
        "numba": ("NUMBA_CACHE_DIR",),
        "xdg": ("XDG_CACHE_HOME",),
    }
    try:
        for name in folders:
            (CACHE / name).mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        warnings.warn(f"项目缓存目录不可用，将沿用系统路径。{exc}", RuntimeWarning)
        return
    for name, keys in folders.items():
        for key in keys:
            os.environ[key] = str(CACHE / name)
    # tempfile may already have memoized the system path, e.g. during pytest startup.
    tempfile.tempdir = str(CACHE / "tmp")
    if "TRANSFORMERS_CACHE" in os.environ:
        os.environ["TRANSFORMERS_CACHE"] = os.environ["HF_HUB_CACHE"]


configure()

if __name__ == "__main__":
    # Also support utilities invoked outside our entry points, such as pip.
    import subprocess
    if not sys.argv[1:]:
        print(CACHE)
    else:
        raise SystemExit(subprocess.call([sys.executable, *sys.argv[1:]]))
