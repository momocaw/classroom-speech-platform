from pathlib import Path

from .config import Settings


def prepare_resources(settings: Settings) -> Path:
    directory = Path(settings.data_dir)
    directory.mkdir(parents=True, exist_ok=True)
    if not directory.is_dir():
        raise ValueError(f"数据路径不是目录：{directory}")
    return directory


def require_model(path: str | Path) -> Path:
    model = Path(path)
    if not model.is_file():
        raise FileNotFoundError(f"模型文件不存在：{model}")
    return model
