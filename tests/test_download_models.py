"""No external connections or base models are needed for these checks."""
import hashlib
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import download_models as dl
from classroom_translation.train_translation import load_pairs, validate_split


class DownloadTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def test_check_readonly_and_install_bundled_adapter(self):
        target = self.folder / "new"
        with patch.object(dl, "urlopen", side_effect=AssertionError("network")):
            self.assertTrue(dl.prepare(target, "course", check=True))
            self.assertFalse(target.exists())
            self.assertEqual(dl.prepare(target, "adapter"), [])
            self.assertEqual(dl.prepare(target, "adapter", check=True), [])
            self.assertEqual((target / dl.ADAPTER).read_bytes(), dl.COURSE.read_bytes())

    def test_never_overwrite_a_custom_adapter(self):
        adapter = self.folder / dl.ADAPTER
        adapter.write_bytes(b"custom")
        self.assertTrue(dl.prepare(self.folder, "adapter"))
        self.assertEqual(adapter.read_bytes(), b"custom")

    def test_bad_download_and_mirror(self):
        expected = hashlib.sha256(b"ok").hexdigest()
        path = self.folder / "file"
        urls = ["https://one.invalid/file", "https://two.invalid/file"]
        with patch.object(dl, "urlopen", return_value=BytesIO(b"wrong")):
            with self.assertRaises(OSError):
                dl.fetch(path, expected, urls[:1])
        self.assertEqual(list(self.folder.iterdir()), [])
        with patch.object(dl, "urlopen", side_effect=[BytesIO(b"wrong"), BytesIO(b"ok")]):
            dl.fetch(path, expected, urls)
        self.assertTrue(dl.already_installed(path, expected))

    def test_runtime_only_extracts_manifest(self):
        archive = self.folder / dl.ARCHIVE
        with ZipFile(archive, "w") as z:
            z.writestr("llama-server.exe", b"server")
            z.writestr("extra.exe", b"ignored")
        manifest = {dl.ARCHIVE: dl.digest(archive),
                    "llama-vulkan": {"llama-server.exe": hashlib.sha256(b"server").hexdigest()}}
        with patch.dict(dl.PROFILES, runtime=("llama-vulkan",)), patch.dict(dl.CHECKSUMS, manifest):
            self.assertEqual(dl.prepare(self.folder, "runtime"), [])
            self.assertEqual(dl.prepare(self.folder, "runtime", check=True), [])
        self.assertFalse((self.folder / "llama-vulkan" / "extra.exe").exists())

    def test_training_reports_match_shared_data(self):
        lab = dl.ROOT / "classroom_translation"
        for name in ("classroom-pilot", "open-course-pilot", "technical-pilot"):
            folder = lab / "runs" / name
            report = json.loads((folder / "report.json").read_text(encoding="utf-8"))
            settings = report["settings"]
            paths = settings["train"]
            if isinstance(paths, str):
                paths = [paths]
            train = [row for path in paths for row in load_pairs(dl.ROOT / path)]
            evaluation = load_pairs(dl.ROOT / settings["eval"])
            validate_split(train, evaluation)
            self.assertEqual(len(train), report["train_pairs"])
            self.assertEqual(len(evaluation), report["eval_pairs"])
            self.assertEqual([r["id"] for r in evaluation], [r["id"] for r in report["comparison"]])
            self.assertEqual((folder / dl.ADAPTER).stat().st_size, 4203144)
            if settings.get("previous_adapter"):
                self.assertTrue((dl.ROOT / settings["previous_adapter"]).is_file())
