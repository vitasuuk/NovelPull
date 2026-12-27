"""Locations and filenames for the reader's exports and resumable book data."""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import re
from zipfile import BadZipFile, ZipFile


def safe_name(title, fallback="Book"):
    return re.sub(r"[^\w -]", "_", title)[:48].strip(" .") or fallback


def export_name(title, when, partial, chapters=None, illustrated=False):
    title = safe_name(title)
    parts = [title, "Partial" if partial else "Complete"]
    if chapters is not None:
        parts.append(f"{chapters} chapter{'s' if chapters != 1 else ''}")
        if chapters:
            parts.append("Illustrated" if illustrated else "Text only")
    parts.append(when.strftime("%Y-%m-%d %H-%M-%S"))
    return " - ".join(parts)


def unique_stem(stem, targets):
    """Keep a report and its book under the same name, even on a collision."""
    candidate = stem
    number = 1
    while any((folder / (candidate + ext)).exists() for folder, ext in targets):
        number += 1
        candidate = f"{stem} ({number})"
    return candidate


@dataclass(frozen=True)
class BookStorage:
    root: Path
    script: str
    key: str
    export_folder: str | None = None

    @property
    def exports(self):
        return self.root / "exports" / self.script / (self.export_folder or self.key)

    @property
    def metadata(self):
        return self.root / "metadata" / self.script / self.key

    @property
    def chapters(self):
        return self.metadata / "chapters"

    @property
    def reports(self):
        return self.metadata / "reports"

    def paths(self, title, fmt, partial, count, illustrated):
        name = export_name(title, datetime.now(), partial, count, illustrated)
        suffix = "." + fmt.lower()
        stem = unique_stem(name, [(self.exports, suffix), (self.reports, ".txt")])
        return self.exports / (stem + suffix), self.reports / (stem + ".txt")

    def migrate(self):
        """Move the old mixed directory once. Keep unrelated files in place."""
        old = self.root / "books" / self.script / self.key
        if not old.is_dir() or old.is_symlink() or old.parent.is_symlink():
            return

        groups = {}
        for file in old.iterdir():
            if file.is_symlink() or not file.is_file():
                continue
            if file.suffix == ".json":
                self._move_data(file, self.chapters)
            elif file.suffix.lower() in (".epub", ".pdf", ".txt"):
                groups.setdefault(file.stem, []).append(file)

        for stem, files in groups.items():
            books = [f for f in files if f.suffix.lower() != ".txt"]
            if not books and not LEGACY_NAME.fullmatch(stem):
                continue
            name = _legacy_name(stem, books)
            targets = [(self.exports if f in books else self.reports, f.suffix) for f in files]
            name = unique_stem(name, targets)
            for file, (folder, suffix) in zip(files, targets):
                folder.mkdir(parents=True, exist_ok=True)
                file.rename(folder / (name + suffix))

        for subdir in ("images", "text-backup"):
            source = old / subdir
            if not source.is_dir() or source.is_symlink():
                continue
            for file in source.iterdir():
                if file.is_file() and not file.is_symlink():
                    self._move_data(file, self.metadata / subdir)
            if not any(source.iterdir()):
                source.rmdir()
        if not any(old.iterdir()):
            old.rmdir()

    def _move_data(self, file, folder):
        # A previous migration or newer export may already own this cache key.
        if (folder / file.name).exists():
            folder = self.metadata / "legacy-conflicts" / folder.name
        folder.mkdir(parents=True, exist_ok=True)
        stem = unique_stem(file.stem, [(folder, file.suffix)])
        file.rename(folder / (stem + file.suffix))


LEGACY_NAME = re.compile(r"(.+) (\d{8}-\d{6})( \(partial\))?(?: \(\d+\))?")


def _legacy_name(stem, books):
    """Read the original NovelPull EPUB's file list without rewriting the book."""
    match = LEGACY_NAME.fullmatch(stem)
    if not match:
        return stem
    title, stamp, partial = match.groups()
    try:
        when = datetime.strptime(stamp, "%Y%m%d-%H%M%S")
    except ValueError:
        return stem
    chapters = None
    illustrated = False
    epub = next((f for f in books if f.suffix.lower() == ".epub"), None)
    if epub:
        try:
            with ZipFile(epub) as archive:
                names = archive.namelist()
            chapters = sum(bool(re.fullmatch(r"c\d+\.xhtml", n)) for n in names) or None
            illustrated = any(n.startswith("images/") for n in names)
        except BadZipFile:
            return stem
    return export_name(title, when, partial, chapters, illustrated)


def migrate_library(root):
    """Organize previous runs at startup, including books no longer online."""
    books = root / "books"
    if not books.is_dir() or books.is_symlink():
        return
    for script in books.iterdir():
        if not script.is_dir() or script.is_symlink():
            continue
        for old in script.iterdir():
            BookStorage(root, script.name, old.name).migrate()
        if not any(script.iterdir()):
            script.rmdir()
    if not any(books.iterdir()):
        books.rmdir()
