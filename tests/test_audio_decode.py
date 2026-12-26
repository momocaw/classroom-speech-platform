import unittest
from fractions import Fraction
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

import audio_decode


class InvalidPacketError(Exception):
    pass


class Frame:
    def __init__(self, values):
        self.values = np.asarray([values], dtype=np.float32)

    def to_ndarray(self):
        return self.values


class Packet:
    def __init__(self, frame=None, *, invalid=False, pts=0):
        self.frame = frame
        self.invalid = invalid
        self.pts = pts
        self.time_base = Fraction(1, 10)

    def decode(self):
        if self.invalid:
            raise InvalidPacketError("corrupted packet")
        return [self.frame] if self.frame is not None else []


class Resampler:
    def __init__(self, **kwargs):
        pass

    def resample(self, frame):
        return [] if frame is None else [frame]


class AudioDecodeTest(unittest.TestCase):
    def test_keeps_readable_audio_and_reports_invalid_packet_time(self):
        packets = [
            Packet(Frame([0.1, 0.2])),
            Packet(invalid=True, pts=25),
            Packet(Frame([0.3, 0.4])),
        ]
        container = SimpleNamespace(
            streams=SimpleNamespace(audio=[object()]),
            demux=lambda audio: iter(packets),
        )
        fake_av = SimpleNamespace(
            AudioResampler=Resampler,
            open=lambda path: _ContainerContext(container),
            error=SimpleNamespace(InvalidDataError=InvalidPacketError),
        )
        with patch.object(audio_decode, "av", fake_av):
            result, warnings = audio_decode.decode_audio_with_warnings("lesson.mp3")

        np.testing.assert_array_equal(result, np.array([0.1, 0.2, 0.3, 0.4], dtype=np.float32))
        self.assertEqual(len(warnings), 1)
        self.assertIn("跳过 1 个损坏音频包", warnings[0])
        self.assertIn("2.50 秒", warnings[0])

    def test_empty_or_missing_audio_track_still_fails(self):
        empty_container = SimpleNamespace(
            streams=SimpleNamespace(audio=[object()]),
            demux=lambda audio: iter([Packet()]),
        )
        no_track_container = SimpleNamespace(
            streams=SimpleNamespace(audio=[]),
            demux=lambda audio: iter([]),
        )
        fake_av = SimpleNamespace(
            AudioResampler=Resampler,
            open=lambda path: _ContainerContext(
                no_track_container if path == "missing.mp3" else empty_container
            ),
            error=SimpleNamespace(InvalidDataError=InvalidPacketError),
        )
        with patch.object(audio_decode, "av", fake_av):
            with self.assertRaisesRegex(ValueError, "音频内容为空"):
                audio_decode.decode_audio_with_warnings("empty.mp3")
            with self.assertRaisesRegex(ValueError, "音频轨道不存在"):
                audio_decode.decode_audio_with_warnings("missing.mp3")


class _ContainerContext:
    def __init__(self, container):
        self.container = container

    def __enter__(self):
        return self.container

    def __exit__(self, exc_type, exc_value, traceback):
        return False


if __name__ == "__main__":
    unittest.main()
