"""Collect in-story pictures from the reader and cache offline raster files."""

from base64 import b64decode
from hashlib import sha256
from pathlib import Path
import re
from urllib.parse import unquote_to_bytes, urldefrag

from playwright.sync_api import Error
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage

MEDIA_TYPES = {"jpg": "image/jpeg", "gif": "image/gif", "png": "image/png"}


def image_path(folder: Path, name: str) -> Path:
    # Never interpret arbitrary paths or URLs from a chapter cache as local files.
    if not re.fullmatch(r"[0-9a-f]{64}\.(jpg|gif|png)", name):
        raise ValueError("Invalid cached illustration name")
    return folder / "images" / name


def raster(data):
    """Keep the original JPEG, PNG or GIF bytes and normalize WebP for EPUB."""
    if data.startswith(b"\xff\xd8\xff"):
        ext = "jpg"
    elif data.startswith(b"\x89PNG\r\n\x1a\n"):
        ext = "png"
    elif data.startswith((b"GIF87a", b"GIF89a")):
        ext = "gif"
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        ext = "webp"
    else:
        raise ValueError("Unsupported or missing image")
    image = QImage.fromData(data, ext)
    if image.isNull():
        raise ValueError("Unreadable image")
    if ext == "webp":
        buffer = QBuffer()
        buffer.open(QIODevice.WriteOnly)
        if not image.save(buffer, "PNG"):
            raise ValueError("Cannot convert WebP")
        return "png", bytes(buffer.data())
    return ext, data


# Walk the selected chapter content in document order. Nested matches (for
# example a paragraph and its image) must not emit a second copy of the child.
_COLLECT = r"""async (roots, includeImages) => {
    includeImages = includeImages !== false;
    const selected = new Set(roots);
    const images = [];
    const blocks = [];
    let text = "";
    function flush() {
        if (text.trim()) blocks.push(text.trim());
        text = "";
    }
    function collapsedTransform(transform) {
        if (!transform || transform === "none") return false;
        const m = new DOMMatrixReadOnly(transform);
        return Math.hypot(m.m11, m.m12, m.m13) < 0.01 || Math.hypot(m.m21, m.m22, m.m23) < 0.01;
    }
    function hiddenAncestor(node) {
        for (let el = node.parentElement; el && el !== document.body; el = el.parentElement) {
            const s = getComputedStyle(el);
            if (s.display === "none" || s.contentVisibility === "hidden" ||
                parseFloat(s.opacity) === 0 || collapsedTransform(s.transform))
                return true;
        }
        return false;
    }
    function hiddenElement(node, style) {
        if (style.display === "none" || style.visibility === "hidden" ||
            style.contentVisibility === "hidden" || parseFloat(style.opacity) === 0 ||
            collapsedTransform(style.transform))
            return true;
        if (node.tagName === "BR" || node.tagName === "WBR" || node.tagName === "IMG") return false;
        // Preserve image wrappers that may still be zero-height before lazy images load.
        if (includeImages && node.querySelector("img")) return false;
        const rect = node.getBoundingClientRect();
        return rect.width <= 0.5 || rect.height <= 0.5;
    }
    function walk(node) {
        if (node.nodeType === Node.TEXT_NODE) {
            text += node.textContent.replace(/[\t\r\n ]+/g, " ");
            return;
        }
        if (node.nodeType !== Node.ELEMENT_NODE ||
            node.matches("script,style,noscript,iframe,button,nav,aside,[hidden],[aria-hidden=true]"))
            return;
        const style = getComputedStyle(node);
        if (hiddenElement(node, style)) return;
        if (node.tagName === "IMG") {
            if (!includeImages) return;
            flush();
            const img = node;
            img.loading = "eager";
            const lazy = img.dataset.src || img.dataset.original || img.dataset.lazySrc;
            if (img.dataset.srcset && !img.srcset) img.srcset = img.dataset.srcset;
            if (lazy && !img.srcset && URL.canParse(lazy, document.baseURI)) {
                const u = new URL(lazy, document.baseURI);
                if (u.href !== img.src && ["http:", "https:", "data:", "blob:"].includes(u.protocol))
                    img.src = u.href;
            }
            const block = {alt: img.alt || ""};
            blocks.push(block);
            images.push([img, block]);
            return;
        }
        const boundary = node.tagName === "BR" || ["block", "list-item", "table-row"].includes(style.display);
        if (boundary) flush();
        for (const child of node.childNodes) walk(child);
        if (boundary) flush();
    }
    for (const root of roots) {
        let ancestor = root.parentElement;
        while (ancestor && !selected.has(ancestor)) ancestor = ancestor.parentElement;
        if (ancestor || root.closest("nav,aside,[hidden],[aria-hidden=true]") || hiddenAncestor(root)) continue;
        walk(root);
        flush();
    }
    if (includeImages && images.length) {
        await Promise.race([
            Promise.all(images.map(([img]) => img.decode().catch(() => {}))),
            new Promise(resolve => setTimeout(resolve, 10000))
        ]);
        for (const [img, block] of images) {
            block.src = img.complete && img.naturalWidth ? (img.currentSrc || img.src) : "";
            if (block.src.startsWith("blob:") && img.naturalWidth) {
                try {
                    const canvas = document.createElement("canvas");
                    canvas.width = img.naturalWidth;
                    canvas.height = img.naturalHeight;
                    canvas.getContext("2d").drawImage(img, 0, 0);
                    block.src = canvas.toDataURL("image/png");
                } catch { block.src = ""; }
            }
        }
    }
    return blocks;
}"""


def collect_visible_text(roots):
    return roots.evaluate_all(_COLLECT, False)


class Illustrations:
    def __init__(self, page, folder):
        self.folder = folder
        self.responses = {}
        self.saved = {}
        self.verified = set()
        page.on("response", self._response)
        page.on("framenavigated", self._navigation)

    def available(self, name):
        """Verify cached bytes once per export so a damaged file can be replaced."""
        if not name:
            return False
        if name not in self.verified:
            path = image_path(self.folder, name)
            if not path.is_file() or sha256(path.read_bytes()).hexdigest() != path.stem:
                return False
            self.verified.add(name)
        return True

    def _navigation(self, frame):
        if frame == frame.page.main_frame:
            self.responses.clear()

    def _response(self, response):
        if response.request.resource_type != "image" or not response.ok:
            return
        # currentSrc can refer to the URL before a CDN redirect.
        request = response.request
        while request:
            self.responses[urldefrag(request.url).url] = response
            request = request.redirected_from

    def store(self, src):
        src = urldefrag(src).url
        if src.startswith("data:image/"):
            header, _, payload = src.partition(",")
            data = unquote_to_bytes(payload)
            if ";base64" in header:
                data = b64decode(data)
        elif src in self.responses:
            data = self.responses.pop(src).body()
        elif src in self.saved:
            return self.saved[src]
        else:
            raise ValueError("Image did not load in the reader")
        ext, data = raster(data)
        name = f"{sha256(data).hexdigest()}.{ext}"
        path = image_path(self.folder, name)
        if not self.available(name):
            path.parent.mkdir(exist_ok=True)
            temp = path.with_suffix(".tmp")
            temp.write_bytes(data)
            temp.replace(path)
            self.verified.add(name)
        if not src.startswith("data:"):
            self.saved[src] = name
        return name

    def collect(self, roots, progress):
        blocks = roots.evaluate_all(_COLLECT, True)
        total = sum(isinstance(block, dict) for block in blocks)
        number = 0
        for block in blocks:
            if isinstance(block, str):
                continue
            number += 1
            progress(f"Saving illustration {number} of {total}")
            src = block.pop("src")
            try:
                block["image"] = self.store(src)
            except (ValueError, Error):
                # Preserve the position and flag this chapter for retry next time.
                block["image"] = None
        return blocks
