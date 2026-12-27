"""Shared data types for website scripts."""

from dataclasses import dataclass
from hashlib import sha256
from typing import Any


class ReaderOptions(dict):
    """Only field values belong in the cache key. Callbacks are per run."""

    def __init__(self, fields, on_verification=None, notify=None, stopped=None):
        super().__init__(fields)
        self.on_verification = on_verification
        self.notify = notify
        self.stopped = stopped
        self.images = None


@dataclass
class Entry:
    """One item in reading order. The script owns anything in data."""

    label: str
    key: str
    data: Any = None
    display_label: str = ""


@dataclass
class Catalog:
    title: str
    entries: list[Entry]
    language: str = ""
    book_id: str = ""
    display_title: str = ""


def identifier(value: str) -> str:
    """Stable, filename-safe key for URLs, including their query parameters."""
    return sha256(value.encode("utf8")).hexdigest()[:20]
