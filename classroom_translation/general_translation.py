"""Offline Hy-MT subtitle translation, using a loopback llama.cpp process."""

from contextlib import contextmanager
import json
import re
from pathlib import Path
from secrets import token_urlsafe
import socket
import subprocess
from tempfile import TemporaryFile
from time import monotonic, sleep
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener


def comparison_hint(english: str) -> str:
    """Disambiguate a negated comparative without supplying a subject or answer."""
    if re.search(r"\bnothing is (?:probably )?less essential\b[^.?!]{0,50}\bthan\b", english, re.I):
        return "注意英文比较级的方向，保留否定和不确定性。more 表示更多，less 表示更少，less essential 表示更不重要。\n"
    return ""


@contextmanager
def open_translator(executable: Path, model: Path, gpu: bool, cancelled=lambda: False):
    """Keep one model loaded for the current recording and stop it on exit."""
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    api_key = token_urlsafe(24)
    command = [
        str(executable.resolve()), "--model", str(model.resolve()),
        "--host", "127.0.0.1", "--port", str(port), "--api-key", api_key,
        "--ctx-size", "2048", "--parallel", "1", "--threads", "6",
        "--gpu-layers", "all" if gpu else "0",
    ]
    if gpu:
        command.extend(("--device", "Vulkan0"))
    opener = build_opener(ProxyHandler({}))
    address = f"http://127.0.0.1:{port}"
    with TemporaryFile() as log:
        process = subprocess.Popen(
            command, cwd=executable.resolve().parent,
            stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            deadline = monotonic() + 45
            while True:
                if cancelled():
                    raise InterruptedError("已取消字幕生成")
                if process.poll() is not None or monotonic() >= deadline:
                    end = log.seek(0, 2)
                    log.seek(max(0, end - 1600))
                    details = log.read().decode("utf-8", errors="replace").strip()
                    raise RuntimeError(f"本地翻译模型启动失败。{details}")
                try:
                    with opener.open(f"{address}/health", timeout=1):
                        break
                except (URLError, TimeoutError):
                    sleep(0.15)
            yield GeneralTranslator(opener, address, api_key)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


class GeneralTranslator:
    def __init__(self, opener, address: str, api_key: str):
        self.opener = opener
        self.address = address
        self.api_key = api_key

    def translate(self, english: str, *, before="", after="") -> str:
        if not english.strip():
            raise ValueError("英文字幕片段不能为空")
        prompt = "请将下面的英文译成简体中文，只输出译文。\n\n" + english
        if before or after:
            prompt = (
                "请参考相邻的课堂上下文，把当前片段译成简体中文。只输出当前片段的译文，"
                "不要翻译前后文或重复原文。保留数字、否定、限定词和公式。\n"
                f"前文（仅参考）：{before}\n后文（仅参考）：{after}\n当前片段：{english}"
            )
        prompt = comparison_hint(english) + prompt
        request = Request(
            f"{self.address}/v1/chat/completions",
            data=json.dumps({
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0, "max_tokens": 224, "stream": False,
            }).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
        )
        with self.opener.open(request, timeout=45) as response:
            choice = json.load(response)["choices"][0]
        result = (choice["message"]["content"] or "").strip()
        if before or after:
            # Avoid importing a deadline or quantity from the surrounding block.
            digits = lambda text: set(re.findall(r"\d+", text))
            leaked = (digits(before + " " + after) - digits(english)) & digits(result)
            if (leaked or re.search(r"(?:前文|后文|当前片段|仅参考)[：:（]", result)
                    or not result or choice["finish_reason"] == "length"):
                return self.translate(english)
        if not result or choice["finish_reason"] == "length":
            raise ValueError("本地翻译模型返回空白或截断的字幕")
        return result
