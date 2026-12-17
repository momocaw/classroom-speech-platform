"""Local English-to-Simplified-Chinese inference and classroom adaptation."""

import argparse
import os
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

import torch
from safetensors.torch import load_file
from transformers import MarianMTModel, MarianTokenizer

from .course_terms import apply_course_terms


def load_tokenizer(model_dir):
    # SentencePiece on Windows can fail when its native API gets a non-ASCII path.
    if os.name == "nt" and not str(model_dir).isascii():
        try:
            relative = os.path.relpath(model_dir)
        except ValueError:  # Different drive
            relative = None
        if relative and relative.isascii():
            model_dir = Path(relative)
        else:
            with TemporaryDirectory() as temp:
                for name in ("source.spm", "target.spm", "vocab.json", "tokenizer_config.json",
                             "special_tokens_map.json", "added_tokens.json"):
                    if (model_dir / name).is_file():
                        copyfile(model_dir / name, Path(temp) / name)
                return MarianTokenizer.from_pretrained(temp, local_files_only=True)
    return MarianTokenizer.from_pretrained(model_dir, local_files_only=True)


class LocalTranslator:
    """Load a Marian checkpoint once and translate ordered batches of segments."""

    def __init__(self, model_dir: Path, device: str, adapter: Path | None = None):
        self.device = torch.device(device)
        self.tokenizer = load_tokenizer(model_dir)
        self.model = MarianMTModel.from_pretrained(model_dir, local_files_only=True).to(device)
        self.prefix = ">>cmn_Hans<< " if ">>cmn_Hans<<" in self.tokenizer.get_vocab() else ""
        if adapter is not None:
            self.adaptation_layer.load_state_dict(load_file(adapter), strict=True)
        self.model.eval()

    @property
    def adaptation_layer(self):
        """Return the final decoder layer's cross-attention block."""
        return self.model.model.decoder.layers[-1].encoder_attn

    def encode(self, english: list[str]):
        return self.tokenizer(
            [self.prefix + sentence for sentence in english],
            padding=True, truncation=True, max_length=192, return_tensors="pt",
        ).to(self.device)

    @torch.inference_mode()
    def translate_many(self, english: list[str], batch_size: int = 4, *,
                       course_terms: bool = False) -> list[str]:
        if batch_size < 1:
            raise ValueError("batch_size 必须为正整数")
        if any(not sentence.strip() for sentence in english):
            raise ValueError("英文字幕片段不能为空")
        self.model.eval()
        translations = []
        for start in range(0, len(english), batch_size):
            batch = self.encode(english[start:start + batch_size])
            output = self.model.generate(**batch, num_beams=2, max_new_tokens=128)
            translations.extend(self.tokenizer.batch_decode(output, skip_special_tokens=True))
        if course_terms:
            return [
                apply_course_terms(source, target, " ".join(english[max(0, i - 1):i] + english[i + 1:i + 2]))
                for i, (source, target) in enumerate(zip(english, translations, strict=True))
            ]
        return translations


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", required=True, type=Path)
    parser.add_argument("--adapter", type=Path)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--course-terms", action="store_true", help="启用课程术语校正")
    parser.add_argument("sentences", nargs="+")
    args = parser.parse_args()
    if args.device == "cpu":
        torch.set_num_threads(6)
    translator = LocalTranslator(args.model_dir, args.device, args.adapter)
    translated_sentences = translator.translate_many(args.sentences, course_terms=args.course_terms)
    for source, translated in zip(args.sentences, translated_sentences, strict=True):
        print(f"{source}\n{translated}\n")


if __name__ == "__main__":
    main()
