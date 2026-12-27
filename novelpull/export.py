import re
from datetime import datetime, timezone
from html import escape
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from novelpull.illustrations import MEDIA_TYPES, image_path


def document(title, body, language):
    return f'''<html xmlns="http://www.w3.org/1999/xhtml"
 xmlns:epub="http://www.idpf.org/2007/ops" lang="{language}" xml:lang="{language}">
<head><title>{escape(title)}</title><style>
body {{line-height:1.75;font-family:serif;overflow-wrap:anywhere}}
section {{break-before:page}}
h1 {{font-size:1.45em}}
p {{white-space:pre-wrap}}
.illustration {{margin:1em 0;text-align:center;line-height:0;break-inside:avoid}}
img {{max-width:100%;max-height:90vh;width:auto;height:auto;object-fit:contain}}
@media print {{
    img {{max-height:168mm}}
    h1 + .illustration img {{max-height:140mm}}
}}
@page {{size:A5;margin:16mm}}
</style></head><body>{body}</body></html>'''


def write(path, title, chapters, browser, language="und", *, metadata=None):
    # "und" is the standard language code for undetermined text.
    language = (language or "").strip().replace("_", "-")
    if not re.fullmatch(r"[a-zA-Z]{2,8}(?:-[a-zA-Z0-9]{1,8})*", language):
        language = "und"

    heading = f'<h1 dir="auto">{escape(title)}</h1>'
    parts = []
    images = {}
    # Intercept the PDF renderer's image requests locally. This keeps large books
    # out of a single base64-encoded HTML string and needs no network access.
    prefix = "https://novelpull.invalid/" if path.suffix == ".pdf" else ""

    def render(block):
        if isinstance(block, str):
            return f'<p dir="auto">{escape(block)}</p>'
        if metadata is None:
            raise ValueError("Illustrated exports need the book's metadata folder.")
        file = image_path(metadata, block["image"])
        src = f"{prefix}images/{file.name}"
        images[src] = (file, MEDIA_TYPES[file.suffix[1:]])
        alt = escape(block.get("alt") or "Illustration")
        return f'<div class="illustration"><img src="{src}" alt="{alt}" /></div>'

    for chapter_title, blocks in chapters:
        text = "".join(render(block) for block in blocks)
        parts.append(f'<section><h1 dir="auto">{escape(chapter_title)}</h1>{text}</section>')

    if path.suffix == ".pdf":
        page = browser.new_page()
        try:
            def serve_image(route):
                file, mime = images[route.request.url]
                route.fulfill(path=file, content_type=mime)

            if images:
                page.route(prefix + "images/*", serve_image)
            page.set_content(document(title, heading + "".join(parts), language))
            if images and not page.evaluate("Array.from(document.images).every(i => i.naturalWidth > 0)"):
                raise ValueError("An illustration failed to render in the PDF.")
            page.pdf(path=str(path), prefer_css_page_size=True, outline=True, tagged=True)
        finally:
            page.close()
        return

    with ZipFile(path, "w", ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip", ZIP_STORED)
        z.writestr("META-INF/container.xml", '''<container version="1.0"
 xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>
 <rootfile full-path="book.opf" media-type="application/oebps-package+xml"/>
 </rootfiles></container>''')
        links, manifest, spine = [], [], []
        for i, (src, (file, mime)) in enumerate(images.items()):
            z.write(file, src, compress_type=ZIP_STORED)
            manifest.append(f'<item id="img{i}" href="{src}" media-type="{mime}"/>')
        for i, ((chapter_title, _), body) in enumerate(zip(chapters, parts)):
            z.writestr(f"c{i}.xhtml", document(chapter_title, body, language))
            links.append(f'<li dir="auto"><a href="c{i}.xhtml">{escape(chapter_title)}</a></li>')
            manifest.append(f'<item id="c{i}" href="c{i}.xhtml" media-type="application/xhtml+xml"/>')
            spine.append(f'<itemref idref="c{i}"/>')

        nav = f'<nav epub:type="toc">{heading}<ol>{"".join(links)}</ol></nav>'
        z.writestr("nav.xhtml", document(title, nav, language))
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        z.writestr("book.opf", f'''<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:identifier id="id">urn:uuid:{uuid4()}</dc:identifier>
<dc:title>{escape(title)}</dc:title><dc:language>{language}</dc:language>
<meta property="dcterms:modified">{stamp}</meta></metadata>
<manifest><item id="nav" href="nav.xhtml" properties="nav" media-type="application/xhtml+xml"/>
{''.join(manifest)}</manifest><spine>{''.join(spine)}</spine></package>''')
