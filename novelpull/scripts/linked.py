"""Reader for a single catalog of chapter links on the same website."""

from urllib.parse import urldefrag, urlsplit

from novelpull.scripts import Catalog, Entry, identifier
from novelpull.scripts._navigation import navigate

name = "Linked chapters"
description = "CSS selectors"
hint = (
    "Use a catalog that lists all chapters on one page. Enter CSS selectors for the links "
    "and the container with the story and illustrations. Leave the last field blank for single-page chapters."
)
fields = [
    {"key": "links", "label": "Chapter links", "placeholder": ".chapters a"},
    {"key": "body", "label": "Chapter content", "placeholder": "article"},
    {"key": "next", "label": "Next page within a chapter", "placeholder": "a.next-page",
     "optional": True},
]


def catalog(raw):
    url = urldefrag(raw.strip()).url
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username:
        raise ValueError("Enter an HTTP or HTTPS catalog URL.")
    return url


def same_site(url, target):
    parsed = urlsplit(target)
    return parsed.scheme in ("http", "https") and parsed.netloc == urlsplit(url).netloc


def index(page, url, options):
    navigate(page, url, options)
    if not same_site(url, page.url):
        raise ValueError("Use the final catalog URL after the redirect.")
    page.wait_for_selector("css=" + options["links"], state="attached", timeout=10000)
    rows = page.eval_on_selector_all(
        "css=" + options["links"],
        "links => links.map(a => [a.innerText?.trim(), a.href])",
    )
    entries = []
    catalog_links = {urldefrag(page.url).url}
    for label, href in rows:
        if not href or not same_site(url, href):
            continue
        link = urldefrag(href).url
        if link not in catalog_links:
            catalog_links.add(link)
            # Share the catalog URLs so a pagination selector cannot merge chapters.
            data = (link, catalog_links)
            entries.append(Entry(label or f"Chapter {len(entries) + 1}", identifier(link), data))
    if not entries:
        raise ValueError("The chapter selector must match links on the catalog's own site.")
    title = page.locator("h1").first
    return Catalog(title.inner_text().strip() if title.count() else page.title(), entries)


def chapter(page, url, entry, progress, options):
    link, catalog_links = entry.data
    seen = set()
    blocks = []
    while link:
        if link in seen or not same_site(url, link):
            raise ValueError("The next page loops or leaves the catalog website.")
        seen.add(link)
        progress(f"{entry.label} · page {len(seen)}")
        page.wait_for_timeout(1000)
        response = navigate(page, link, options, label=f"{entry.label} · page {len(seen)}")
        if not response or not response.ok or not same_site(url, page.url):
            raise ValueError("Chapter unavailable or redirected to another website.")
        body = page.locator("css=" + options["body"])
        body.first.wait_for(state="attached", timeout=10000)
        # An image-only container can be zero-height until its lazy image loads.
        has_images = body.evaluate_all(
            "roots => roots.some(el => el.matches('img') || el.querySelector('img'))"
        )
        if not has_images:
            body.first.wait_for(state="visible", timeout=10000)
        if getattr(options, "images", None):
            lines = options.images.collect(body, progress)
        else:
            lines = [line.strip() for block in body.all_inner_texts()
                     for line in block.splitlines() if line.strip()]
        if not lines and not has_images:
            raise ValueError("No readable content matched the chapter selector.")
        blocks.extend(lines)
        link = None
        if options.get("next"):
            button = page.locator("css=" + options["next"])
            if button.count():
                href = button.evaluate("el => el.href")
                if not href:
                    raise ValueError("The next page selector must match a link.")
                link = urldefrag(href).url
                if link in catalog_links and link not in seen:
                    break
    return [entry.label, blocks]
