"""Check resolved cache locations without touching existing user files."""
import os
from pathlib import Path
import tempfile

from project_cache import CACHE


def test_project_temp_and_ml_caches(tmp_path):
    assert CACHE == Path(__file__).resolve().parents[1] / ".cache"
    for key in ("TEMP", "TMP", "TMPDIR", "CUDA_CACHE_PATH", "PIP_CACHE_DIR",
                "TORCH_HOME", "HF_HUB_CACHE", "TRITON_CACHE_DIR", "TORCHINDUCTOR_CACHE_DIR"):
        folder = Path(os.environ[key])
        assert folder.is_dir() and folder.resolve().is_relative_to(CACHE)
    with tempfile.TemporaryDirectory() as work:
        assert Path(work).resolve().is_relative_to(CACHE)
    assert tmp_path.resolve().is_relative_to(CACHE)
