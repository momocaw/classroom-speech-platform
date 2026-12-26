"""Create an original English classroom exercise locally on Windows (optional pywin32)."""
import project_cache  # noqa: F401  Set process-local paths before loading dependencies.
import tempfile
import wave
from pathlib import Path

OUTPUT = Path(__file__).resolve().parent / "samples" / "engineering-lab.wav"
SCRIPT = (
    "Today we are designing a wireless sensor network. The key idea is to use edge computing to reduce traffic.",
    "The sensor produces a noisy signal. Remember that a low pass filter can remove high frequency noise.",
    "Pay attention to the signal to noise ratio. It is very important for reliable communication.",
    "We store the data in a sorted array. The key point is that binary search needs ordered data.",
    "We train a neural network on these readings. Remember that the learning rate controls how far the weights move.",
    "Your programming assignment is due tomorrow at five P M. Please include your Python code.",
)


def create():
    from win32com.client import Dispatch
    voice = Dispatch("SAPI.SpVoice")
    voice.Voice = voice.GetVoices("Language=409").Item(0)
    OUTPUT.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp, wave.open(str(OUTPUT), "wb") as out:
        for index, sentence in enumerate(SCRIPT):
            path = str(Path(tmp) / f"{index}.wav")
            stream = Dispatch("SAPI.SpFileStream")
            stream.Open(path, 3)
            voice.AudioOutputStream = stream
            voice.Speak(sentence)
            stream.Close()
            with wave.open(path, "rb") as source:
                if not index:
                    out.setparams(source.getparams())
                rate, size = source.getframerate(), source.getnchannels()*source.getsampwidth()
                frames = source.getnframes()
                if frames > 13*rate:
                    raise ValueError("Please use a faster English voice.")
                out.writeframes(bytes(size*rate))
                out.writeframes(source.readframes(frames))
                if index < len(SCRIPT)-1:
                    out.writeframes(bytes(size*(13*rate-frames)))
                print(index+1, frames/rate)


if __name__ == "__main__":
    create()

