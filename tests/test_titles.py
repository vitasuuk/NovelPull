"""Check the Bilinovel display names independently of the browser."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from novelpull.scripts import Catalog, Entry, ReaderOptions, bilinovel
from novelpull.scripts import _bilinovel_titles as titles


class TitleTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.metadata = Path(temporary.name)
        self.cache = self.metadata / "titles.en.json"
        self.messages = []
        self.options = ReaderOptions({}, notify=self.messages.append)
        self.book = Catalog("星空", [
            Entry("第十二章 夜空（前篇）", "chapter", ("第二卷", None, 0)),
            Entry("插图", "art", ("第二卷", None, 1)),
        ])

    def test_saved_corrections_and_part_numbers(self):
        self.cache.write_text(json.dumps({"星空": "Sky Full of Stars"}), "utf8")
        with patch.object(titles, "_translate", return_value=["Night Sky"]) as translate:
            bilinovel.prepare_titles(self.book, self.metadata, self.options)
        translate.assert_called_once_with(["夜空"])
        self.assertEqual(self.book.display_title, "Sky Full of Stars")
        self.assertEqual(self.book.entries[0].display_label, "Volume 2 · Chapter 12 - Night Sky (Part 1)")
        self.assertEqual(self.book.entries[1].display_label, "Volume 2 · Illustrations")
        self.assertEqual(self.book.entries[0].label, "第十二章 夜空（前篇）")
        self.assertEqual(self.book.entries[0].key, "chapter")
        self.assertEqual(json.loads(self.cache.read_text("utf8"))["星空"], "Sky Full of Stars")

    def test_missing_model_and_malformed_cache_are_nonfatal(self):
        self.cache.write_text("broken", "utf8")
        with patch.object(titles, "_translate", side_effect=OSError("no model")):
            bilinovel.prepare_titles(self.book, self.metadata, self.options)
        self.assertEqual(self.book.display_title, self.book.title)
        self.assertEqual(self.cache.read_text("utf8"), "broken")
        self.assertIn("novelpull.setup_titles", " ".join(self.messages))

    @unittest.skipUnless((titles.MODEL / "model/model.bin").is_file(), "Model not installed")
    def test_local_model(self):
        bilinovel.prepare_titles(self.book, self.metadata, self.options)
        self.assertNotRegex(self.book.display_title, titles.CHINESE)
        self.assertRegex(self.book.display_title, "[A-Za-z]")
        self.assertNotRegex(self.book.entries[0].display_label, titles.CHINESE)
        self.assertNotIn("▁", self.book.display_title)

