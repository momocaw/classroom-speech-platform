"""Download and prepare the AI4Bharat NPTEL2020 Indian-English Pure Set."""

import concurrent.futures
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath

import requests


REPOSITORY = "AI4Bharat/NPTEL2020-Indian-English-Speech-Dataset"
RELEASE = "v0.1"
ASSET_NAME = "nptel-pure-set.tar.gz"
EXPECTED_SHA256 = "cad8b68cce78adb4af2b432a2112d43c4c4425b0762564db20a03c3263bc051e"
CHUNK_SIZE = 1024 * 1024
ALLOWED_FOLDERS = {"corrected_txt", "metadata", "wav"}

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data" / "indian_english"
ARCHIVE = DATA_DIR / ASSET_NAME


def download_archive() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    api = f"https://api.github.com/repos/{REPOSITORY}/releases/tags/{RELEASE}"
    response = requests.get(api, timeout=(10, 30))
    response.raise_for_status()
    asset = next(item for item in response.json()["assets"] if item["name"] == ASSET_NAME)
    size = asset["size"]
    if ARCHIVE.is_file() and ARCHIVE.stat().st_size == size:
        if hashlib.sha256(ARCHIVE.read_bytes()).hexdigest() == EXPECTED_SHA256:
            return
        ARCHIVE.unlink()

    redirect = requests.get(
        asset["url"], headers={"Accept": "application/octet-stream"},
        stream=True, timeout=(10, 30), allow_redirects=False,
    )
    redirect.raise_for_status()
    url = redirect.headers["location"]
    redirect.close()
    chunks = DATA_DIR / "download_chunks"
    chunks.mkdir(exist_ok=True)
    count = math.ceil(size / CHUNK_SIZE)

    def fetch(index: int) -> tuple[int, int]:
        start = index * CHUNK_SIZE
        end = min(size - 1, start + CHUNK_SIZE - 1)
        destination = chunks / f"{index:04d}.part"
        expected = end - start + 1
        if destination.is_file() and destination.stat().st_size == expected:
            return index, expected
        temporary = destination.with_suffix(".partial")
        headers = {"Range": f"bytes={start}-{end}"}
        last_error = None
        for _ in range(4):
            try:
                with requests.get(url, headers=headers, stream=True, timeout=(15, 60)) as part:
                    part.raise_for_status()
                    if part.status_code != 206:
                        raise ValueError(f"Range request returned HTTP {part.status_code}")
                    if part.headers.get("Content-Range") != f"bytes {start}-{end}/{size}":
                        raise ValueError("Dataset byte range did not match the requested range")
                    received = 0
                    with temporary.open("wb") as output:
                        for block in part.iter_content(256 * 1024):
                            if block:
                                output.write(block)
                                received += len(block)
                if received != expected:
                    raise ValueError(f"Incomplete data range: {received}/{expected}")
                os.replace(temporary, destination)
                return index, received
            except (requests.RequestException, OSError, ValueError) as exc:
                temporary.unlink(missing_ok=True)
                last_error = exc
        raise RuntimeError(f"Could not download range {index}: {last_error}")

    downloaded = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
        tasks = [executor.submit(fetch, index) for index in range(count)]
        for task in concurrent.futures.as_completed(tasks):
            _, received = task.result()
            downloaded += received
            if downloaded % (20 * CHUNK_SIZE) < CHUNK_SIZE or downloaded == size:
                print(f"Downloaded {downloaded:,}/{size:,} bytes", flush=True)

    temporary = ARCHIVE.with_suffix(".partial")
    digest = hashlib.sha256()
    with temporary.open("wb") as output:
        for index in range(count):
            with (chunks / f"{index:04d}.part").open("rb") as part:
                while block := part.read(1024 * 1024):
                    output.write(block)
                    digest.update(block)
    if temporary.stat().st_size != size or digest.hexdigest() != EXPECTED_SHA256:
        temporary.unlink(missing_ok=True)
        raise ValueError("Downloaded Pure Set failed size or SHA-256 verification")
    os.replace(temporary, ARCHIVE)
    print(f"Verified {ARCHIVE} SHA-256 {EXPECTED_SHA256}")


def extract_and_manifest() -> None:
    import tarfile

    root = DATA_DIR / "nptel-pure"
    with tarfile.open(ARCHIVE, "r:gz") as source:
        for member in source:
            name = PurePosixPath(member.name)
            if not member.isfile() or len(name.parts) != 3 or name.parts[0] != "nptel-pure":
                continue
            folder, filename = name.parts[1:]
            if folder not in ALLOWED_FOLDERS or filename in {"", ".", ".."}:
                continue
            suffix = ".wav" if folder == "wav" else (".json" if folder == "metadata" else ".txt")
            if Path(filename).suffix.lower() != suffix:
                continue
            output = root / folder / filename
            output.parent.mkdir(parents=True, exist_ok=True)
            with source.extractfile(member) as source_file, output.open("wb") as output_file:
                output_file.write(source_file.read())

    manifest = []
    for metadata_path in sorted((root / "metadata").glob("*.json")):
        record = json.loads(metadata_path.read_text(encoding="utf-8"))
        item_id = metadata_path.stem
        audio = root / "wav" / f"{item_id}.wav"
        transcript = root / "corrected_txt" / f"{item_id}.txt"
        video_id = (record.get("metadata") or {}).get("id")
        text = transcript.read_text(encoding="utf-8-sig").strip() if transcript.is_file() else ""
        if not audio.is_file() or not video_id or not text:
            continue
        manifest.append({
            "id": item_id,
            "audio": str(audio.resolve()),
            "text": text,
            "source_video_id": video_id,
            "duration": record.get("duration"),
        })
    destination = DATA_DIR / "nptel_pure_manifest.json"
    destination.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8",
    )
    hours = sum(item["duration"] or 0 for item in manifest) / 3600
    print(f"Prepared {len(manifest)} aligned clips, {hours:.2f} hours, "
          f"{len({item['source_video_id'] for item in manifest})} source-video groups.")


def main() -> None:
    download_archive()
    extract_and_manifest()


if __name__ == "__main__":
    main()
