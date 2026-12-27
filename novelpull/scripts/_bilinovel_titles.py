"""Translate catalog names locally. The source labels still drive the reader."""

import json
import re
from functools import lru_cache
from unicodedata import normalize

from novelpull.setup_titles import MODEL


CHINESE = re.compile(r"[\u3400-\u9fff]")
NUMBER = r"[0-9零〇一二两兩三四五六七八九十百千]+"
HEADINGS = {
    "插图": "Illustrations", "插圖": "Illustrations", "序章": "Prologue",
    "楔子": "Prelude", "前言": "Foreword", "终章": "Epilogue", "終章": "Epilogue",
    "后记": "Afterword", "後記": "Afterword", "番外": "Side Story",
    "序言": "Preface", "尾声": "Epilogue", "尾聲": "Epilogue",
}
PARTS = {"前篇": "Part 1", "后篇": "Part 2", "後篇": "Part 2",
         "上": "Part 1", "下": "Part 2"}


def _number(value):
    value = value.translate(str.maketrans("零〇一二两兩三四五六七八九", "0012223456789"))
    total = pending = 0
    for char in value:
        if char.isdecimal():
            pending = 10 * pending + int(char)
        else:
            total += (pending or 1) * {"十": 10, "百": 100, "千": 1000}[char]
            pending = 0
    return total + pending


def _parts(label):
    """Keep chapter ordinals and part numbers out of the translation model."""
    text = normalize("NFKC", label).strip()
    prefix = suffix = ""
    chapter = re.match(rf"第\s*({NUMBER})\s*([章话話卷节節回])", text)
    if chapter:
        number, unit = chapter.groups()
        kind = "Volume" if unit == "卷" else "Chapter"
        prefix = f"{kind} {_number(number)}"
        text = text[chapter.end():]
    else:
        for source, translated in HEADINGS.items():
            if text.startswith(source):
                prefix, text = translated, text[len(source):]
                break
    part = re.search(r"\((前篇|后篇|後篇|上|下)\)$", text)
    if part:
        suffix = f" ({PARTS[part[1]]})"
        text = text[:part.start()]
    return prefix, text.strip(" \t:·-"), suffix


@lru_cache(maxsize=1)
def _model():
    import ctranslate2
    import sentencepiece

    tokenizer = sentencepiece.SentencePieceProcessor(model_file=str(MODEL / "sentencepiece.model"))
    translator = ctranslate2.Translator(str(MODEL / "model"), device="cpu",
                                        compute_type="int8", intra_threads=2)
    return tokenizer, translator


def _translate(texts):
    tokenizer, translator = _model()
    tokens = [tokenizer.encode(text, out_type=str) for text in texts]
    results = translator.translate_batch(tokens, beam_size=4, max_decoding_length=96)
    # Target pieces in the shared Argos vocabulary include explicit word boundaries.
    return ["".join(result.hypotheses[0]).replace("▁", " ").strip().rstrip(".")
            for result in results]


def _translations(title, labels, path, notify, stopped):
    cache = {}
    if path.is_file():
        try:
            cache = json.loads(path.read_text("utf8"))
            if not isinstance(cache, dict) or not all(isinstance(v, str) for v in cache.values()):
                raise ValueError("Expected a JSON object of English names")
        except (ValueError, OSError) as exc:
            notify(f"Could not read {path.name}. Keeping your file unchanged. {exc}")
            path = None
            cache = {}

    needed = dict.fromkeys([title, *labels])
    parts = {label: (("", label, "") if label == title else _parts(label))
             for label in needed if CHINESE.search(label) and not cache.get(label)}
    if not parts:
        return cache
    texts = list(dict.fromkeys(text for _, text, _ in parts.values() if CHINESE.search(text)))
    english = {}
    if texts:
        notify("Translating Bilinovel titles to English locally…")
        for i in range(0, len(texts), 32):
            if stopped():
                raise InterruptedError
            batch = texts[i:i + 32]
            try:
                english.update(zip(batch, _translate(batch)))
            except (ImportError, RuntimeError, ValueError, OSError) as exc:
                notify(f"Some titles will use their original names. Run python -m novelpull.setup_titles. {exc}")
                break
    changed = False
    for label, (prefix, text, suffix) in parts.items():
        translated = english.get(text) or text
        if CHINESE.search(translated) or "<unk>" in translated:
            continue
        name = " - ".join(filter(None, (prefix, translated))) + suffix
        if name:
            cache[label] = name
            changed = True
    if changed and path:
        try:
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(cache, ensure_ascii=False, indent=2) + "\n", "utf8")
            temp.replace(path)
        except OSError as exc:
            notify(f"Could not cache English titles. {exc}")
    return cache


def prepare_titles(book, metadata, options):
    notify = options.notify or (lambda message: None)
    stopped = options.stopped or (lambda: False)
    volumes = {}
    for entry in book.entries:
        volume = entry.data[0]
        if volume and volume not in volumes:
            tail = normalize("NFKC", volume.removeprefix(book.title).strip())
            match = re.search(rf"(?:第\s*)?({NUMBER})\s*卷|^({NUMBER})(?:\s|\(|$)", tail)
            volumes[volume] = f"Volume {_number(match[1] or match[2])}" if match else volume
    labels = [entry.label for entry in book.entries] + list(volumes.values())
    cache = _translations(book.title, labels, metadata / "titles.en.json", notify, stopped)
    book.display_title = cache.get(book.title) or book.title
    for entry in book.entries:
        volume = volumes.get(entry.data[0], "")
        chapter = cache.get(entry.label) or entry.label
        entry.display_label = " · ".join(filter(None, (cache.get(volume) or volume, chapter)))
