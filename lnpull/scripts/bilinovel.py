from dataclasses import dataclass
import re
from urllib.parse import urljoin, urlsplit

from playwright.sync_api import Locator, TimeoutError as ReaderTimeout

from lnpull.scripts import Catalog, Entry
from lnpull.scripts._bilinovel_popup import clear_obstruction
from lnpull.scripts._bilinovel_titles import prepare_titles
from lnpull.scripts._navigation import navigate

name = 'Bilinovel'
description = 'bilinovel.com'
example_url = 'https://www.bilinovel.com/novel/3338/catalog'
verification_hint = (
    "Click the field in Live page, type the code from the image and click the blue button. "
    "The export resumes automatically."
)
locale = 'zh-CN'
origin = 'https://www.bilinovel.com'

# The site can serve the verification form at the normal reading URL, or
# redirect there. Check the visible prompt before waiting for novel content.
_PAGE_STATE = r"""([selector, requireText]) => {
    if (!document.body) return false;
    const fields = document.querySelectorAll('input:not([type=hidden])');
    if ([...fields].some(el => el.getClientRects().length)) {
        const text = document.body.innerText.replace(/\s+/g, '');
        if (/人[机機][阅閱][读讀][验驗][证證]|[输輸]入[图圖].{0,20}[验驗][证證][码碼]/.test(text))
            return 'verification';
    }
    const target = document.querySelector(selector);
    if (!target) return false;
    if (requireText) {
        if (/內容加載失敗|内容加载失败|請刷新|请刷新/.test(target.innerText)) return false;
        if (!target.innerText.trim() && !target.querySelector('img')) return false;
    }
    return 'ready';
}"""


def wait_for_target(page, selector, options, *, require_text=False, timeout=20000):
    """Wait in the same page, including after an incorrect manual submission."""
    def current_state():
        if urlsplit(page.url).hostname not in ('www.bilinovel.com', 'bilinovel.com'):
            raise ValueError('Verification left Bilinovel.')
        return page.evaluate(_PAGE_STATE, [selector, False])

    while True:
        state = page.wait_for_function(_PAGE_STATE, arg=[selector, require_text], timeout=timeout)
        try:
            if state.json_value() == 'ready':
                return
        finally:
            state.dispose()
        verify = getattr(options, 'on_verification', None)
        if not verify:
            raise RuntimeError('Bilinovel needs manual verification in Live page.')
        verify(page, current_state)


def catalog(url):
    u = urlsplit(url.strip())
    match = re.fullmatch(r'/novel/(\d+)(?:/catalog)?/?', u.path)
    if u.hostname not in ('bilinovel.com', 'www.bilinovel.com') or not match:
        raise ValueError('Enter a Bilinovel book or catalog URL.')
    return origin + '/novel/' + match[1] + '/catalog'


def scroll(page):
    page.evaluate("""async () => {
        let bottom = 0
        for (let i=0; i<150 && bottom<3; i++) {
            window.scrollBy(0, innerHeight * .85)
            await new Promise(resolve => setTimeout(resolve, 120))
            bottom = scrollY + innerHeight >= document.documentElement.scrollHeight-2 ? bottom+1 : 0
        }
    }""")


def verification_visible(page):
    return (urlsplit(page.url).hostname in ('www.bilinovel.com', 'bilinovel.com')
            and page.evaluate(_PAGE_STATE, ['#acontent', False]) == 'verification')


def _resolve_link(base, raw):
    if not isinstance(raw, str):
        return None
    raw = raw.strip()
    if not raw or raw.lower().startswith(('javascript:', '#')):
        return None
    try:
        return urljoin(base, raw)
    except ValueError:
        return None


def index(page, url, options):
    navigate(page, url, options, is_verification=verification_visible)
    wait_for_target(page, '.jsChapter a', options)
    scroll(page)
    title = page.locator('h1.book-title').inner_text().strip()
    rows = page.locator('.chapter-bar, li.jsChapter').evaluate_all("""items =>
        items.map(el => [el.matches('.chapter-bar'), el.textContent.trim(),
                         el.querySelector('a')?.href])""")
    volume = ''
    entries = []
    used_keys = set()
    route = _Route(url)
    for header, label, href in rows:
        if header:
            volume = label
        else:
            position = len(entries)
            # Preserve the keys used by earlier versions of the Bilinovel reader.
            key = re.sub(r'[^a-zA-Z0-9_-]', '_', href or '')
            if not (href or '').startswith('https://') or key in used_keys:
                key = f'button_{position + 1}_' + re.sub(r'[^\w]', '_', label)[:50]
            used_keys.add(key)
            route.add(volume, href, label)
            entries.append(Entry(label, key, (volume, position, route)))
    language = page.locator('html').get_attribute('lang') or 'zh'
    return Catalog(title, entries, language, urlsplit(url).path.split('/')[2])


@dataclass
class _Next:
    button: Locator | None
    href: str | None
    is_page: bool


class _Route:
    """One catalog's reader position. The engine can skip cached entries between calls."""

    def __init__(self, url):
        self.catalog = url
        self.pattern = re.compile(re.escape(url.removesuffix('catalog')) + r'(\d+)(?:_(\d+))?\.html')
        self.rows = []
        self.known = {}
        self.finished = None
        self.attempted = None
        self.forward = None
        self.visited = set()

    def address(self, href):
        if not href:
            return None
        match = self.pattern.fullmatch(href.split('#')[0].split('?')[0])
        if match:
            return match[1], int(match[2] or 1)
        return None

    def add(self, volume, href, label):
        address = self.address(href)
        if address:
            self.known.setdefault(address, set()).add(len(self.rows))
        self.rows.append((volume, href, label))

    def first_in_volume(self, pos):
        return not pos or self.rows[pos][0] != self.rows[pos - 1][0]

    def start(self, page, pos, options, progress):
        _, href, label = self.rows[pos]
        progress(f'Opening entry {pos + 1} from the catalog')
        page.wait_for_timeout(1600)
        if self.address(href):
            navigate(page, href, options, referer=self.catalog, label=f'Entry {pos + 1}',
                     is_verification=verification_visible)
            return
        if page.url != self.catalog:
            navigate(page, self.catalog, options, is_verification=verification_visible)
            wait_for_target(page, '.jsChapter a', options)
            scroll(page)
        link = page.locator('li.jsChapter').nth(pos).locator('a').first
        if not link.count() or link.inner_text().strip() != label or link.evaluate('a => a.href') != href:
            raise ValueError('The catalog order changed. Run the export again.')
        if not (href or '').lower().startswith('javascript:'):
            raise ValueError('The catalog did not provide a usable starting chapter link.')
        navigate(page, None, options, button=link, label=f'Entry {pos + 1}',
                 is_verification=verification_visible, on_obstruction=clear_obstruction)

    def next_control(self, page, current):
        button = page.locator('a.nextlink:visible, button.nextlink:visible, '
                              '.nextlink a:visible, #next_url:visible, a[rel=next]:visible').first
        if not button.count():
            button = page.locator('a:visible, button:visible, [role=button]:visible, .nextlink:visible').filter(
                has_text=re.compile(r'下\s*一?\s*[页頁章卷]|next\s+(?:page|chapter|volume)', re.I)
            ).first
        text = ''
        href = None
        plain_link = False
        if button.count():
            text, raw, plain_link = button.evaluate("""el => [
                el.innerText || el.getAttribute('aria-label') || el.title || '',
                el.getAttribute('href') || el.dataset.href || el.dataset.url,
                el.matches('a[href]') && !el.onclick]""")
            href = _resolve_link(page.url, raw)
        else:
            button = None
        more_pages = bool(re.search(r'下\s*一?\s*[页頁]|next\s+page', text, re.I))
        next_chapter = bool(re.search(r'下\s*一?\s*[章卷]|next\s+(?:chapter|volume)', text, re.I))
        expected = (current[0], current[1] + 1)
        # Only take the URL shortcut for the exact next page of this chapter.
        # At a boundary, the live button can work even when URL data is stale.
        if not next_chapter:
            param = _resolve_link(page.url, page.evaluate("() => window.ReadParams?.url_next"))
            if self.address(param) == expected:
                return _Next(None, param, True)
            if button is None:
                href = param
        address = self.address(href)
        if href and not address:
            if more_pages:
                raise ValueError('The next page link leaves this book.')
            return None
        if not href and button is None:
            return None
        if not next_chapter and address and address[0] == current[0] and address[1] > 1:
            more_pages = True
        if more_pages and address:
            if address != expected:
                raise ValueError('The next page link repeats or skips a page.')
            if plain_link:
                return _Next(None, href, True)
        return _Next(button, href, more_pages)

    def follow(self, page, step, label, options):
        page.wait_for_timeout(1600)
        navigate(page, step.href, options, button=step.button, label=label,
                 referer=page.url, is_verification=verification_visible,
                 on_obstruction=clear_obstruction)

    def open_entry(self, page, pos, step, options, progress):
        if step is not None:
            destination = self.address(step.href)
            if destination and (destination[1] != 1 or destination in self.visited):
                raise ValueError('The next chapter link repeats an earlier page.')
            if destination in self.known and pos not in self.known[destination]:
                raise ValueError('The next chapter link points to a different catalog entry.')
            control = 'Next volume' if self.first_in_volume(pos) else 'Next chapter'
            progress(f'Following {control} to entry {pos + 1}')
            self.follow(page, step, f'Entry {pos + 1}', options)
            if page.url == self.catalog and self.first_in_volume(pos):
                self.start(page, pos, options, progress)
        elif self.first_in_volume(pos):
            self.start(page, pos, options, progress)
        else:
            raise ValueError('The reader did not offer a next chapter link.')

    def read(self, page, pos, label, options, progress):
        # Defer the next chapter click until the preceding chapter has been
        # committed to disk. A stop or failed click cannot discard that chapter.
        previous, step = self.finished, self.forward
        recovering = self.attempted == pos - 1 and previous is None
        self.attempted = pos
        self.finished = self.forward = None
        if previous == pos - 1:
            self.open_entry(page, pos, step, options, progress)
        elif recovering and self.address(self.rows[pos][1]):
            # A broken next link must not make the rest of the volume unreachable.
            # Use the already loaded catalog's URL without revisiting the catalog.
            progress(f'Recovering after a broken reader link at entry {pos}')
            self.start(page, pos, options, progress)
        else:
            # On resume, the preceding chapters may exist only on disk. Open
            # the closest preceding anchor and walk its pagination without
            # adding the saved text or pictures a second time.
            self.visited.clear()
            anchor = pos
            if not self.first_in_volume(pos):
                anchor -= 1
                while not self.first_in_volume(anchor) and not self.address(self.rows[anchor][1]):
                    anchor -= 1
                progress(f'Resuming through saved entry {anchor + 1}')
            self.start(page, anchor, options, progress)
            for cached in range(anchor, pos):
                _, step = self.pages(page, cached, options, progress)
                self.open_entry(page, cached + 1, step, options, progress)

        chapter, self.forward = self.pages(page, pos, options, progress, label)
        self.finished = pos
        return chapter

    def pages(self, page, pos, options, progress, label=None):
        volume, _, heading = self.rows[pos]
        collect = label is not None
        label = label or f'Saved entry {pos + 1}'
        blocks = []
        chapter_id = None
        number = 1
        while True:
            progress(f'{label} · page {number}')
            wait_for_target(page, '#acontent', options)
            address = self.address(page.url)
            if not address or address in self.visited:
                raise ValueError('The reader left the book or repeated a page.')
            if number == 1:
                chapter_id = address[0]
                if address in self.known and pos not in self.known[address]:
                    raise ValueError('The reader opened a different catalog entry.')
            if address != (chapter_id, number):
                raise ValueError('The reader skipped a page or changed chapters unexpectedly.')
            self.visited.add(address)
            scroll(page)
            try:
                wait_for_target(page, '#acontent', options, require_text=True, timeout=8000)
            except ReaderTimeout:
                progress(f'{label} · retrying page {number}')
                navigate(page, None, options, label=f'{label} · page {number}',
                         is_verification=verification_visible)
                wait_for_target(page, '#acontent', options)
                scroll(page)
                wait_for_target(page, '#acontent', options, require_text=True, timeout=15000)
            if self.address(page.url) != address:
                raise ValueError('The reader redirected away from the chapter.')

            if collect:
                if number == 1:
                    heading = page.locator('#atitle').inner_text()
                if getattr(options, 'images', None):
                    lines = options.images.collect(page.locator('#acontent p, #acontent img'), progress)
                else:
                    text = page.locator('#acontent p').all_inner_texts()
                    lines = [line.strip() for line in text if line.strip()]
                if not lines and not page.locator('#acontent img').count():
                    raise ValueError('No readable paragraphs')
                blocks.extend(lines)

            step = self.next_control(page, address)
            if step is None or not step.is_page:
                return [' · '.join(filter(None, [volume, heading])), blocks], step
            number += 1
            if step.button is None:
                progress(f'Opening page {number} directly')
            else:
                progress(f'Following Next page to page {number}')
            self.follow(page, step, f'{label} · page {number}', options)


def chapter(page, url, entry, progress, options):
    _, position, route = entry.data
    return route.read(page, position, entry.display_label or entry.label, options, progress)
