import logging
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def configure_logger(directory: Path) -> logging.Logger:
    directory.mkdir(parents=True, exist_ok=True)
    path = (directory / "events.log").resolve()
    logger = logging.getLogger(f"classroom_events.{path}")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    if not logger.handlers:
        handler = logging.FileHandler(path, encoding="utf-8", delay=True)
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
    return logger


def query_logs(path: Path, keyword: str = "", limit: int = 100) -> list[str]:
    if limit < 1:
        raise ValueError("limit 必须大于零")
    if not path.exists():
        return []
    return [line for line in path.read_text(encoding="utf-8").splitlines() if keyword in line][-limit:]


def export_logs(path: Path, output: Path) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.write(path, arcname=path.name)
    return output
