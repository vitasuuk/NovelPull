"""Offline checks for moving mixed book directories and preserving versions."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from novelpull.storage import BookStorage, migrate_library


class StorageTests(unittest.TestCase):
    def setUp(self):
        library = TemporaryDirectory()
        self.addCleanup(library.cleanup)
        self.root = Path(library.name)
        self.old = self.root / "books/Example/100"
        self.old.mkdir(parents=True)
        self.book = BookStorage(self.root, "Example", "100")

    def test_migrate_library(self):
        old = self.old
        (old / "1.json").write_text("current")
        (old / "images").mkdir()
        (old / "images/image.jpg").write_bytes(b"art")
        (old / "text-backup").mkdir()
        (old / "text-backup/1.json").write_text("previous")
        epub = old / "Book 20261226-110012 (partial).epub"
        with ZipFile(epub, "w") as z:
            z.writestr("c0.xhtml", "chapter")
            z.writestr("images/image.jpg", b"art")
        original = epub.read_bytes()
        epub.with_suffix(".txt").write_text("missing")
        (old / "Book 20261226-100001 (partial).txt").write_text("stopped")
        (old / "Book 20261226-115533.pdf").write_bytes(b"pdf")
        migrate_library(self.root)
        migrate_library(self.root)
        self.assertFalse((self.root / "books").exists())
        self.assertEqual((self.book.chapters / "1.json").read_text(), "current")
        self.assertEqual((self.book.metadata / "text-backup/1.json").read_text(), "previous")
        self.assertEqual((self.book.metadata / "images/image.jpg").read_bytes(), b"art")
        self.assertEqual(sorted(p.suffix for p in self.book.exports.iterdir()), [".epub", ".pdf"])
        self.assertEqual(len(list(self.book.reports.iterdir())), 2)
        moved = next(self.book.exports.glob("*.epub"))
        self.assertEqual(moved.read_bytes(), original)
        self.assertEqual(moved.stem, "Book - Partial - 1 chapter - Illustrated - 2026-12-26 11-00-12")
        self.assertEqual((self.book.reports / (moved.stem + ".txt")).read_text(), "missing")
        self.assertEqual(next(self.book.exports.glob("*.pdf")).read_bytes(), b"pdf")

    def test_conflicts_preserve_both_versions_and_unrelated_files(self):
        self.book.exports.mkdir(parents=True)
        self.book.chapters.mkdir(parents=True)
        (self.book.exports / "Book.epub").write_bytes(b"newer")
        (self.book.chapters / "1.json").write_text("newer cache")
        (self.old / "Book.epub").write_bytes(b"older")
        (self.old / "Book.txt").write_text("report")
        (self.old / "1.json").write_text("older cache")
        (self.old / "notes.txt").write_text("user notes")
        migrate_library(self.root)
        self.assertEqual((self.book.exports / "Book.epub").read_bytes(), b"newer")
        self.assertEqual((self.book.exports / "Book (2).epub").read_bytes(), b"older")
        self.assertEqual((self.book.reports / "Book (2).txt").read_text(), "report")
        self.assertEqual((self.book.chapters / "1.json").read_text(), "newer cache")
        self.assertEqual((self.book.metadata / "legacy-conflicts/chapters/1.json").read_text(), "older cache")
        self.assertEqual((self.old / "notes.txt").read_text(), "user notes")


if __name__ == "__main__":
    unittest.main()
