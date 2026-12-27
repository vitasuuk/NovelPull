"""Script discovery, chapter cache and book export. Independent of the desktop UI."""

from dataclasses import replace
import importlib
import json
import pkgutil
import re
import shutil
from pathlib import Path

from playwright.sync_api import Error

from novelpull import scripts
from novelpull.export import write
from novelpull.illustrations import Illustrations
from novelpull.scripts import ReaderOptions, identifier
from novelpull.storage import BookStorage, safe_name

PACKAGE = Path(__file__).resolve().parent
# Exports, saved chapters and models live beside the package, not inside it.
ROOT = PACKAGE.parent


def discover_scripts():
    """Load trusted local readers. A broken file should not disable the others."""
    readers = {}
    warnings = []
    for info in pkgutil.iter_modules(scripts.__path__):
        if info.name.startswith("_"):
            continue
        try:
            module = importlib.import_module(f"{scripts.__name__}.{info.name}")
            if not module.name or not all(callable(getattr(module, fn))
                                          for fn in ("catalog", "index", "chapter")):
                raise ValueError("Missing script name or reader functions")
            if any(reader.name == module.name for reader in readers.values()):
                raise ValueError(f"Duplicate name {module.name}")
            readers[info.name] = module
        except Exception as exc:
            warnings.append(f"Could not load {info.name}.py — {exc}")
    return readers, warnings


def file_key(value):
    if re.fullmatch(r"[\w-]{1,80}", value) and len(value.encode()) <= 200:
        return value
    return identifier(value)


def cached_chapter(cache):
    """Older exports stored a plain [title, paragraphs] with no image information."""
    if not cache.exists():
        return None, False
    data = json.loads(cache.read_text("utf8"))
    if isinstance(data, list):
        return data, False
    return data["chapter"], data["version"] == 2


def available_blocks(chapter, images):
    """Keep usable text and art even if an individual file could not be loaded."""
    title, blocks = chapter
    available = []
    missing = 0
    for block in blocks:
        if isinstance(block, str):
            available.append(block)
        elif images:
            if images.available(block["image"]):
                available.append(block)
            else:
                missing += 1
    return [title, available], missing


def save_chapter(cache, chapter, illustrated):
    if illustrated and cache.exists():
        previous = cache.parent.parent / "text-backup" / cache.name
        if not previous.exists() and isinstance(json.loads(cache.read_text("utf8")), list):
            previous.parent.mkdir(exist_ok=True)
            shutil.copyfile(cache, previous)
    data = {"version": 2, "chapter": chapter} if illustrated else chapter
    temp = cache.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False), "utf8")
    temp.replace(cache)


def read_chapters(reader, site, url, entries, chapter_dir, options, notify, stopped):
    chapters, missing = [], []
    illustrated = options.images is not None
    total = len(entries)
    for i, entry in enumerate(entries, 1):
        label = entry.display_label or entry.label
        if stopped():
            break

        def progress(message):
            if stopped():
                raise InterruptedError
            notify(message, current=i, total=total, stage="reading")

        cache = chapter_dir / (file_key(entry.key) + ".json")
        fallback = None
        try:
            previous, checked = cached_chapter(cache)
            cached = False
            if previous:
                fallback, lost = available_blocks(previous, options.images)
                cached = not illustrated or (checked and not lost)
            if cached:
                progress(f"Reusing {label}")
                chapter = fallback
            else:
                if previous:
                    progress(f"Checking {label} for illustrations")
                result = site.chapter(reader, url, entry, progress, options)
                chapter, failed = available_blocks(result, options.images)
                if chapter[1]:
                    save_chapter(cache, result, illustrated)
                elif fallback and fallback[1]:
                    raise ValueError("No usable content on refresh")
                if failed:
                    description = "illustration" if failed == 1 else "illustrations"
                    missing.append(f"Entry {i} · {label} — {failed} unavailable {description}")
                    notify(missing[-1], current=i, total=total, stage="partial")
                    if chapter[1]:
                        chapters.append(chapter)
                    continue
        except InterruptedError:
            notify(f"Interrupted · {label}", current=i, total=total, stage="interrupted")
            break
        except (Error, ValueError) as exc:
            reason = str(exc).splitlines()[0] if str(exc) else "Could not read entry"
            reason = reason.removeprefix(label + " · ")
            if fallback and fallback[1]:
                chapters.append(fallback)
                action = "Used saved copy, illustrations may be missing"
            else:
                action = "Skipped"
            missing.append(f"Entry {i} · {label}\n  {action} — {reason}")
            notify(missing[-1], current=i, total=total,
                   stage="partial" if fallback and fallback[1] else "skipped")
            if isinstance(exc, Error):
                break
            continue
        if chapter[1]:
            chapters.append(chapter)
            stage = "reused" if cached else "saved"
            notify(f"{stage.capitalize()} · {entry.display_label or chapter[0]}",
                   current=i, total=total, stage=stage)
        elif not illustrated:
            notify(f"Skipped image-only entry · {label}", current=i, total=total, stage="skipped")
        else:
            missing.append(f"Entry {i} · {label} — no exportable content")
            notify(missing[-1], current=i, total=total, stage="skipped")

    if stopped() or i < total:
        missing.append(f"Stopped at entry {i} of {total} · {label}\n  Run the export again to resume.")
    return chapters, missing


def pull(browser, site, raw, fmt, notify, stopped, options=None, on_page=None,
         on_verification=None, include_illustrations=True):
    if fmt not in ("EPUB", "PDF"):
        raise ValueError("Choose EPUB or PDF.")
    options = ReaderOptions(options or {}, on_verification, notify, stopped)
    url = site.catalog(raw)
    locale = getattr(site, "locale", None)
    reader = browser.new_page(locale=locale) if locale else browser.new_page()
    reader.set_default_timeout(20000)
    # Allow a slow gateway to return the HTTP status and Retry-After header.
    # A 20-second navigation timeout can expire just before an HTTP 522.
    reader.set_default_navigation_timeout(35000)
    try:
        if on_page:
            on_page(reader)
        notify(f"Reading the catalog with {site.name}…")
        try:
            book = site.index(reader, url, options)
        except InterruptedError:
            notify("Stopped before the catalog loaded.", state="stopped")
            return
        if not book.entries:
            raise ValueError("This catalog has no chapter entries.")
        language = book.language or reader.locator("html").get_attribute("lang")
        book_key = file_key(book.book_id) if book.book_id else identifier(url)
        if options:
            book_key += "-" + identifier(json.dumps(options, sort_keys=True))
        storage = BookStorage(ROOT, re.sub(r"[^\w -]", "_", site.name), book_key)
        storage.migrate()
        storage.chapters.mkdir(parents=True, exist_ok=True)
        if hasattr(site, "prepare_titles"):
            try:
                site.prepare_titles(book, storage.metadata, options)
            except InterruptedError:
                notify("Stopped while preparing titles.", state="stopped")
                return
        title = book.display_title or book.title
        storage = replace(storage, export_folder=safe_name(title, book_key))
        if include_illustrations:
            options.images = Illustrations(reader, storage.metadata)
        notify(f"{title} · {len(book.entries)} entries", total=len(book.entries),
               title=title, entries=[entry.display_label or entry.label for entry in book.entries])
        chapters, missing = read_chapters(
            reader, site, url, book.entries, storage.chapters, options, notify, stopped
        )
    finally:
        reader.close()

    count = len(chapters)
    images = sum(isinstance(block, dict) for _, blocks in chapters for block in blocks)
    path, report = storage.paths(title, fmt, bool(missing), count, bool(images))
    report_path = ""
    if missing:
        storage.reports.mkdir(parents=True, exist_ok=True)
        heading = f"{title}\n{site.name} · {count} of {len(book.entries)} catalog entries saved"
        report.write_text("\n\n".join([heading, *missing]) + "\n", "utf8")
        report_path = str(report)
        notify(f"Export issues are listed in {report}")

    if not chapters:
        if stopped():
            notify("No completed chapters to save.", state="stopped", report=report_path)
        else:
            notify("No content saved. See the activity log for details.", state="error",
                   report=report_path)
        return
    notify(f"Creating {fmt}…", stage="writing")
    storage.exports.mkdir(parents=True, exist_ok=True)
    write(path, book.title, chapters, browser, language, metadata=storage.metadata)
    summary = f"{count} chapter{'s' if count != 1 else ''} saved"
    if images:
        summary += f" · {images} illustration{'s' if images != 1 else ''}"
    notify(f"{title} · {summary}", state="partial" if missing else "complete",
           path=str(path), report=report_path)
