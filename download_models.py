"""Download the desktop application's fixed checkpoints with the Python standard library."""
import argparse
from contextlib import closing
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parent
CHECKSUMS = json.loads((ROOT / "model_checksums.json").read_text(encoding="utf-8"))
ADAPTER = "classroom_adapter.safetensors"
COURSE = ROOT / "classroom_translation" / "runs" / "technical-pilot" / ADAPTER
GGUF = "Hy-MT2-1.8B-Q4_K_M.gguf"
ARCHIVE = "llama-verified.zip"
LLAMA = ("https://github.com/ggml-org/llama.cpp/releases/download/b13045/"
         "llama-b13045-bin-win-vulkan-x64.zip")
HF = "https://huggingface.co/"
MS = "https://www.modelscope.cn/models/"
SOURCES = {
    "whisper-small": [HF + "openai/whisper-small/resolve/973afd24965f72e36ca33b3055d56a652f456b4d/"],
    "opus-mt-en-zh": [MS + "Helsinki-NLP/opus-mt-en-zh/resolve/master/",
                      HF + "Helsinki-NLP/opus-mt-en-zh/resolve/408d9bc410a388e1d9aef112a2daba955b945255/"],
    GGUF: [MS + "Tencent-Hunyuan/Hy-MT2-1.8B-GGUF/resolve/master/",
           HF + "tencent/Hy-MT2-1.8B-GGUF/resolve/6c541cd9ceb0f6ae60efb2c29fb597a498203db1/"],
}
PROFILES = {
    "course": ("whisper-small", "opus-mt-en-zh", ADAPTER),
    "hy": ("whisper-small", GGUF, "llama-vulkan"),
    "all": ("whisper-small", "opus-mt-en-zh", ADAPTER, GGUF, "llama-vulkan"),
    "opus": ("opus-mt-en-zh", ADAPTER),
    "whisper": ("whisper-small",),
    "adapter": (ADAPTER,),
}


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(block)
    return sha.hexdigest()


def already_installed(path, expected):
    if not path.exists():
        return False
    if not path.is_file() or digest(path) != expected:
        raise ValueError(f"{path.name} 与项目版本不同，已保留。请先备份并移走该文件再重试。")
    return True


def install(source, target, expected):
    """Publish a complete verified file without replacing an existing one."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        partial = Path(folder) / "download.partial"
        with partial.open("wb") as out:
            shutil.copyfileobj(source, out, length=1024 * 1024)
        if digest(partial) != expected:
            raise ValueError(f"{target.name} SHA-256 校验失败")
        if os.name == "nt":
            partial.rename(target)  # Windows rename fails if the target appeared meanwhile.
        else:
            os.link(partial, target)


def fetch(target, expected, urls):
    failures = []
    for url in urls:
        print(f"下载 {target.name}  ·  {url.split('/')[2]}", flush=True)
        try:
            req = Request(url, headers={"User-Agent": "ClassroomSpeechPlatform/1.0"})
            with closing(urlopen(req, timeout=90)) as response:
                install(response, target, expected)
            return
        except (OSError, HTTPException, ValueError) as error:
            failures.append(str(error))
    raise OSError(f"{target.name} 获取失败，" + " / ".join(failures))


def prepare(root, profile, check=False):
    failures = []
    for group in PROFILES[profile]:
        entry = CHECKSUMS[group]
        files = entry if isinstance(entry, dict) else {group: entry}
        folder = root / group if isinstance(entry, dict) else root
        missing = []
        for name, expected in files.items():
            path = folder / name
            try:
                if not already_installed(path, expected):
                    missing.append(name)
            except (OSError, ValueError) as exc:
                failures.append(f"{path.relative_to(root)} · {exc}")
        if not missing:
            continue
        if check:
            failures.append("缺少 " + ", ".join(str((folder / f).relative_to(root)) for f in missing))
            continue
        try:
            if group == ADAPTER:
                with COURSE.open("rb") as src:
                    install(src, root / ADAPTER, entry)
                print("已启用第三轮 OPUS-MT 课程适配权重")
            elif group == "llama-vulkan":
                archive = root / ARCHIVE
                if not already_installed(archive, CHECKSUMS[ARCHIVE]):
                    fetch(archive, CHECKSUMS[ARCHIVE], [LLAMA])
                # Only install the server, its libraries and license from this pinned build.
                with ZipFile(archive) as package:
                    for name in missing:
                        with package.open(name) as src:
                            install(src, folder / name, files[name])
            else:
                for name in missing:
                    fetch(folder / name, files[name], [prefix + name for prefix in SOURCES[group]])
        except (OSError, ValueError, BadZipFile, KeyError) as exc:
            failures.append(f"{group} · {exc}")
    return failures


def main():
    parser = argparse.ArgumentParser(description="准备课堂平台本地模型，已有文件不会被覆盖。")
    parser.add_argument("--profile", choices=PROFILES, default="course",
                        help="默认 course 安装 Whisper 与 OPUS 课程版。hy 安装 Whisper 与 Hy-MT2。all 安装两套。")
    parser.add_argument("--check", action="store_true", help="离线检查文件，不下载或修改任何内容")
    parser.add_argument("--dir", type=Path, default=ROOT / "models", help="另存至指定目录，主程序固定读取项目 models")
    args = parser.parse_args()
    problems = prepare(args.dir, args.profile, args.check)
    if problems:
        for message in problems:
            print(message, file=sys.stderr)
        print("请按 README 检查文件和网络后重试，已通过校验的文件将复用。", file=sys.stderr)
        return 1
    print(f"{args.profile} 文件校验通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
