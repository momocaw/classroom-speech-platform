"""Decode classroom audio while recording malformed packets."""

from pathlib import Path

import av
import numpy as np


SAMPLE_RATE = 16_000


def decode_audio_with_warnings(path: Path) -> tuple[np.ndarray, list[str]]:
    """Decode readable audio to mono float32 and describe skipped packets."""
    resampler = av.AudioResampler(format="fltp", layout="mono", rate=SAMPLE_RATE)
    blocks = []
    invalid_packets = []
    with av.open(str(path)) as container:
        if not container.streams.audio:
            raise ValueError(f"音频轨道不存在：{path}")
        for packet in container.demux(audio=0):
            try:
                frames = packet.decode()
            except av.error.InvalidDataError:
                timestamp = None
                if packet.pts is not None and packet.time_base is not None:
                    timestamp = packet.pts * float(packet.time_base)
                invalid_packets.append(timestamp)
                continue
            for frame in frames:
                blocks.extend(part.to_ndarray()[0] for part in resampler.resample(frame))
        blocks.extend(part.to_ndarray()[0] for part in resampler.resample(None))
    if not blocks:
        raise ValueError(f"音频内容为空：{path}")
    warnings = []
    if invalid_packets:
        locations = [timestamp for timestamp in invalid_packets if timestamp is not None]
        message = f"解码时跳过 {len(invalid_packets)} 个损坏音频包"
        if locations:
            message += "，首个位置约为 " + ", ".join(
                f"{timestamp:.2f} 秒" for timestamp in locations[:3]
            )
        warnings.append(message + "。转写时长按实际解码的音频计算。")
    return np.concatenate(blocks), warnings


def decode_audio(path: Path) -> np.ndarray:
    """Decode the first audio track to mono float32 at 16 kHz."""
    audio, _ = decode_audio_with_warnings(path)
    return audio
