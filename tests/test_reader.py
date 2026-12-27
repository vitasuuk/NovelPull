"""Run with python -m unittest tests.test_reader. All reader requests use local HTML fixtures."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

from playwright.sync_api import Error, sync_playwright
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage

from novelpull import engine
from novelpull import scripts
from novelpull.scripts import bilinovel, linked


def picture(fmt="PNG"):
    image = QImage(60, 90, QImage.Format_RGB32)
    image.fill(0x276384)
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    assert image.save(buffer, fmt)
    return bytes(buffer.data())


class ReaderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.events = []
        self.hits = []
        self.pages = {}
        self.failures = {}

    def serve(self, route):
        url = route.request.url
        self.hits.append(url)
        if self.failures.get(url):
            route.fulfill(content_type="text/html", **self.failures[url].pop(0))
            return
        if url not in self.pages:
            route.abort()
            return
        if isinstance(self.pages[url], bytes):
            route.fulfill(content_type="image/" + url.rsplit(".", 1)[1], body=self.pages[url])
        else:
            route.fulfill(content_type="text/html;charset=utf-8", body=self.pages[url])

    def pull(self, script, url, fmt, options=None, stopped=lambda: False, images=True):
        open_page = self.browser.new_page

        def new_page(**kwargs):
            page = open_page(**kwargs)
            page.route("**/*", self.serve)
            return page

        def notify(message, **data):
            self.events.append(dict(message=message, **data))

        with patch.object(engine, "ROOT", self.root), patch.object(self.browser, "new_page", new_page):
            engine.pull(self.browser, script, url, fmt, notify, stopped, options,
                        include_illustrations=images)

        return self.events[-1]

    def check_epub(self, path, language):
        with ZipFile(path) as book:
            self.assertEqual(book.read("mimetype"), b"application/epub+zip")
            for name in book.namelist()[1:]:
                if name.startswith("images/"):
                    continue
                xml = ElementTree.fromstring(book.read(name))
                if name.endswith(".xhtml"):
                    self.assertEqual(xml.attrib["lang"], language)
            package = ElementTree.fromstring(book.read("book.opf"))
            self.assertEqual(package.findtext(".//{*}language"), language)
            return book.read("c0.xhtml").decode()

    def test_script_discovery(self):
        (self.root / "example_reader.py").write_text(
            'from novelpull.scripts.linked import catalog, index, chapter\nname = "Example"\n'
        )
        (self.root / "broken_reader.py").write_text('raise ValueError("Broken example")')
        with patch.object(scripts, "__path__", [*scripts.__path__, str(self.root)]):
            readers, warnings = engine.discover_scripts()
        self.assertIn("example_reader", readers)
        self.assertTrue(any("Broken example" in line for line in warnings))

    def test_bilinovel_empty_http_failure_recovers_and_chapter_retries(self):
        url = bilinovel.example_url
        chapter = url.removesuffix("catalog") + "123.html"
        self.pages = {
            url: '<h1 class="book-title">Test</h1><li class="jsChapter"><a href="123.html">One</a></li>',
            chapter: """<h1 id="atitle">One</h1><div id="acontent"><p>Recovered</p></div>
                <script>window.ReadParams={url_next:'/novel/3338/124.html'}</script>""",
        }
        # Chromium rejects goto() for an empty HTTP error, but returns a response
        # for the same error with an HTML body. Both need the same handling.
        self.failures = {
            url: [{"status": 522, "body": "", "headers": {"Retry-After": "120"}},
                  {"status": 502, "body": "<p>Bad gateway</p>"}],
            chapter: [{"status": 429, "headers": {"Retry-After": "37"}, "body": ""}],
        }
        with patch("novelpull.scripts._navigation._wait") as wait:
            result = self.pull(bilinovel, url, "EPUB")
        self.assertEqual(result["state"], "complete", self.events)
        self.assertIn("Recovered", self.check_epub(result["path"], "zh"))
        self.assertEqual(self.hits, [url, url, url, chapter, chapter])
        self.assertEqual([call.args[1] for call in wait.call_args_list], [120, 15, 37])
        retries = [e["message"] for e in self.events if "Retrying" in e["message"]]
        self.assertIn("HTTP 522", retries[0])
        self.assertIn("120 seconds", retries[0])
        self.assertIn("HTTP 502", retries[1])
        self.assertIn("HTTP 429", retries[2])

    def test_catalog_http_errors_are_bounded_and_preserve_saved_chapters(self):
        url = bilinovel.example_url
        cache = self.root / "metadata/Bilinovel/3338/chapters/previous.json"
        cache.parent.mkdir(parents=True)
        cache.write_text('["One", ["Saved"]]')
        for status, headers, attempts in [(403, {}, 1), (429, {}, 1),
                                          (503, {"Retry-After": "3600"}, 1), (504, {}, 3)]:
            with self.subTest(status=status), patch("novelpull.scripts._navigation._wait"):
                self.hits.clear()
                self.failures[url] = [{"status": status, "headers": headers, "body": ""}] * attempts
                with self.assertRaisesRegex(Error, f"Catalog .*HTTP {status}"):
                    self.pull(bilinovel, url, "EPUB")
                self.assertEqual(self.hits, [url] * attempts)
                self.assertEqual(cache.read_text(), '["One", ["Saved"]]')
                self.assertFalse(list(self.root.rglob("*.epub")))

    def test_bilinovel_pagination_and_cache(self):
        url = bilinovel.catalog("https://www.bilinovel.com/novel/3338/catalog?utm_source=test")
        base = url.removesuffix("catalog")
        self.pages[url] = """<html lang="zh-Hans"><h1 class="book-title">Test</h1>
            <li class="chapter-bar">Volume</li>
            <li class="jsChapter"><a href="123.html">One</a></li>"""
        for path, nxt in (("123.html", "123_2.html"), ("123_2.html", "124.html")):
            self.pages[base + path] = f"""<h1 id="atitle">One</h1>
                <div id="acontent"><p>{path} &amp; 中文</p></div>
                <a class="nextlink" href="{nxt}">Next</a>
                <script>window.ReadParams={{url_next:'/novel/3338/{nxt}'}}</script>"""
        result = self.pull(bilinovel, url, "EPUB")
        self.assertEqual(result["state"], "complete")
        body = self.check_epub(result["path"], "zh-Hans")
        self.assertEqual(body.count("&amp; 中文"), 2)
        cache = self.root / "metadata/Bilinovel/3338/chapters/https___www_bilinovel_com_novel_3338_123_html.json"
        self.assertTrue(cache.is_file())
        self.assertIn("Complete - 1 chapter - Text only", Path(result["path"]).name)
        self.assertEqual(Path(result["path"]).parent, self.root / "exports/Bilinovel/Test")
        result = self.pull(bilinovel, url, "PDF")
        self.assertTrue(Path(result["path"]).read_bytes().startswith(b"%PDF"))
        self.assertEqual(sorted(p.suffix for p in Path(result["path"]).parent.iterdir()), [".epub", ".pdf"])
        self.assertEqual(self.hits, [url, base + "123.html", base + "123_2.html", url])

    def test_bilinovel_english_names_keep_original_button_and_contents(self):
        url = bilinovel.example_url
        self.pages = {
            url: """<html lang="zh"><h1 class="book-title">星空</h1>
                <li class="chapter-bar">星空 3</li>
                <li class="jsChapter"><a href="javascript:cid(1)"
                    onclick="location.href='123.html'; return false">序章 起点</a></li>
                <li class="jsChapter"><a href="javascript:cid(2)">第四章 谢肉节（后篇）</a></li>""",
            url.removesuffix("catalog") + "123.html": """<h1 id="atitle">序章 起点</h1>
                <div id="acontent"><p>这是原文。</p></div>
                <script>window.ReadParams={url_next:'/novel/3338/catalog'}</script>""",
        }
        names = {"星空": "Starry Sky", "起点": "Beginning", "谢肉节": "Carnival"}
        with patch("novelpull.scripts._bilinovel_titles._translate",
                   side_effect=lambda batch: [names[x] for x in batch]):
            result = self.pull(bilinovel, url, "EPUB")
        self.assertEqual(result["state"], "partial", self.events)
        path = Path(result["path"])
        self.assertTrue(path.name.startswith("Starry Sky - Partial - 1 chapter"))
        report = Path(result["report"])
        self.assertEqual(report.stem, path.stem)
        text = report.read_text("utf8")
        self.assertIn("Starry Sky", text)
        self.assertIn("Entry 2 · Volume 3 · Chapter 4 - Carnival (Part 2)", text)
        self.assertIn("Skipped", text)
        self.assertIn("chapter link", text)
        self.assertNotIn("谢肉节", text)
        catalog = next(event for event in self.events if "entries" in event)
        self.assertEqual(catalog["entries"][0], "Volume 3 · Prologue - Beginning")
        body = self.check_epub(path, "zh")
        self.assertIn("序章 起点", body)
        self.assertIn("这是原文。", body)
        with patch("novelpull.scripts._bilinovel_titles._translate") as translate:
            again = self.pull(bilinovel, url, "PDF")
        translate.assert_not_called()
        self.assertTrue(Path(again["path"]).name.startswith("Starry Sky - Partial - 1 chapter"))
        # The cached chapter is the anchor for retrying the missing next entry.
        self.assertEqual(self.hits.count(url.removesuffix("catalog") + "123.html"), 2)
        self.assertIn("Reusing Volume 3 · Prologue - Beginning", [e["message"] for e in self.events])

    def test_reader_buttons_override_bad_catalog_and_cross_volume(self):
        url = bilinovel.example_url
        base = url.removesuffix("catalog")
        self.pages = {
            url: """<html lang="en"><h1 class="book-title">Book</h1>
                <li class="chapter-bar">Vol 1</li>
                <li class="jsChapter"><a href="100.html">One</a></li>
                <li class="jsChapter"><a href="javascript:cid(1)">Two</a></li>
                <li class="chapter-bar">Vol 2</li>
                <li class="jsChapter"><a href="999.html">Three</a></li>
                <li class="chapter-bar">Vol 3</li>
                <li class="jsChapter"><a href="400.html">Four</a></li>""",
            base + "100.html": """<h1 id="atitle">One</h1><div id="acontent"><p>First</p>
                <img src="pic.png"></div><a class="nextlink" href="100_2.html"
                onclick="sessionStorage.setItem('clicked','yes')">下一页</a>
                <script>window.ReadParams={url_next:'stale.html'}</script>""",
            base + "pic.png": picture(),
            base + "100_2.html": """<div id="acontent"><p id="last">Not clicked</p></div>
                <script>if (sessionStorage.clicked) document.querySelector('#last').innerText='Second'</script>
                <script>window.ReadParams={url_next:'catalog'}</script>
                <button class="nextlink" onclick="location.href='200.html'">下一章</button>""",
            base + "200.html": """<h1 id="atitle">Two</h1><div id="acontent"><p>Third</p></div>
                <a href="300.html">下一卷</a>""",
            base + "300.html": """<h1 id="atitle">Three</h1><div id="acontent"><p>Fourth</p></div>
                <a class="nextlink" href="catalog">返回目录</a>""",
            base + "400.html": """<h1 id="atitle">Four</h1><div id="acontent"><p>Final</p></div>
                <a class="nextlink" href="100.html">下一章</a>""",
        }
        result = self.pull(bilinovel, url, "EPUB")
        self.assertEqual(result["state"], "complete", self.events)
        self.assertEqual(self.hits, [url] + [base + path for path in
                         ("100.html", "pic.png", "100_2.html", "200.html", "300.html", "400.html")])
        with ZipFile(result["path"]) as book:
            first = book.read("c0.xhtml").decode()
            self.assertLess(first.index("First"), first.index("<img"))
            self.assertLess(first.index("<img"), first.index("Second"))
            self.assertNotIn("Third", first)
            self.assertIn(b"Third", book.read("c1.xhtml"))
            self.assertIn(b"Vol 2", book.read("c2.xhtml"))
            self.assertIn(b"Final", book.read("c3.xhtml"))

    def test_direct_pages_and_real_chapter_and_volume_clicks(self):
        url = bilinovel.example_url
        base = url.removesuffix("catalog")
        self.pages = {
            url: """<html lang="en"><h1 class="book-title">Hybrid</h1>
                <li class="chapter-bar">Vol 1</li>
                <li class="jsChapter"><a href="100.html">One</a></li>
                <li class="jsChapter"><a href="javascript:cid(1)">Two</a></li>
                <li class="chapter-bar">Vol 2</li>
                <li class="jsChapter"><a href="javascript:cid(1)">Three</a></li>""",
            base + "100.html": """<h1 id="atitle">One</h1><div id="acontent"><p>First</p></div>
                <script>window.ReadParams={url_next:'100_2.html?from=reader'}</script>
                <button class="nextlink" onclick="location.href='wrong.html'">下一页</button>
                <div role="dialog" style="position:fixed;inset:0">Unlock more content</div>""",
            base + "100_2.html?from=reader": """<div id="acontent"><p>Second</p></div>
                <a class="nextlink" href="100_3.html">下一頁</a>
                <div style="position:fixed;inset:0">Overlay over a plain link</div>""",
            base + "100_3.html": """<div id="acontent"><p>Third</p></div>
                <script>window.ReadParams={url_next:'100_4.html'}</script>
                <a class="nextlink" onclick="sessionStorage.chapter='yes'" href="200.html">下一章</a>""",
            base + "200.html": """<h1 id="atitle">Two</h1><div id="acontent"><p>Fourth</p></div>
                <script>window.ReadParams={url_next:'300.html'}</script>
                <a class="nextlink" onclick="sessionStorage.volume='yes'" href="300.html">下一卷</a>""",
            base + "300.html": """<h1 id="atitle">Three</h1><div id="acontent"><p id="result">Failed</p></div>
                <script>if (sessionStorage.chapter && sessionStorage.volume)
                    document.getElementById('result').innerText='Both buttons clicked'</script>""",
        }
        result = self.pull(bilinovel, url, "EPUB")
        self.assertEqual(result["state"], "complete", self.events)
        self.assertEqual(self.hits, [url] + [base + path for path in
                         ("100.html", "100_2.html?from=reader", "100_3.html", "200.html", "300.html")])
        self.assertEqual(sum("directly" in item["message"] for item in self.events), 2)
        with ZipFile(result["path"]) as book:
            first = book.read("c0.xhtml")
            self.assertLess(first.index(b"First"), first.index(b"Second"))
            self.assertLess(first.index(b"Second"), first.index(b"Third"))
            self.assertIn(b"Fourth", book.read("c1.xhtml"))
            self.assertIn(b"Both buttons clicked", book.read("c2.xhtml"))

    def test_resume_44_cached_entries_uses_preceding_reader_pages(self):
        url = bilinovel.example_url
        base = url.removesuffix("catalog")
        folder = self.root / "metadata/Bilinovel/3338/chapters"
        folder.mkdir(parents=True)
        rows = ['<h1 class="book-title">Test</h1>']
        for number in range(1, 47):
            if number in (1, 9, 17, 25, 33, 39):
                rows.append(f'<li class="chapter-bar">Part {number}</li>')
            href = "javascript:cid(1)" if number in (22, 44) else f"{number}.html"
            rows.append(f'<li class="jsChapter"><a href="{href}">Name {number}</a></li>')
            if number not in (22, 44):
                saved = [f"Name {number}", [f"Saved {number}"]]
                path = folder / f"https___www_bilinovel_com_novel_3338_{number}_html.json"
                path.write_text(json.dumps({"version": 2, "chapter": saved}))
        self.pages[url] = "".join(rows)
        for number in (21, 43):
            self.pages[base + f"{number}.html"] = f"""<div id="acontent"><p>Anchor</p></div>
                <a class="nextlink" href="{number}_2.html">下一頁</a>"""
            self.pages[base + f"{number}_2.html"] = f"""<div id="acontent"><p>Anchor end</p></div>
                <a class="nextlink" href="{number+1}.html">下一章</a>"""
            self.pages[base + f"{number+1}.html"] = f"""<h1 id="atitle">Name {number+1}</h1>
                <div id="acontent"><p>Recovered {number+1}</p></div>
                <a class="nextlink" href="{number+2}.html">下一章</a>"""
        result = self.pull(bilinovel, url, "EPUB")
        self.assertEqual(result["state"], "complete", self.events)
        self.assertEqual(self.hits, [url] + [base + path for path in
                         ("21.html", "21_2.html", "22.html", "43.html", "43_2.html", "44.html")])
        self.assertEqual(len(list(folder.glob("*.json"))), 46)
        with ZipFile(result["path"]) as book:
            for number in range(1, 47):
                content = book.read(f"c{number-1}.xhtml").decode()
                self.assertNotIn("Anchor", content)
                kind = "Recovered" if number in (22, 44) else "Saved"
                self.assertIn(f"{kind} {number}", content)
        self.hits.clear()
        self.assertEqual(self.pull(bilinovel, url, "EPUB")["state"], "complete")
        self.assertEqual(self.hits, [url])

    def test_next_chapter_loop_keeps_finished_chapter(self):
        url = bilinovel.example_url
        base = url.removesuffix("catalog")
        self.pages[url] = """<h1 class="book-title">Test</h1>
            <li class="jsChapter"><a href="1.html">First</a></li>
            <li class="jsChapter"><a href="javascript:cid(1)">Second</a></li>"""
        self.pages[base + "1.html"] = """<h1 id="atitle">First</h1>
            <div id="acontent"><p>Saved</p></div><a class="nextlink" href="1.html">下一章</a>"""
        result = self.pull(bilinovel, url, "EPUB")
        self.assertEqual(result["state"], "partial")
        self.assertEqual(self.hits, [url, base + "1.html"])
        self.assertIn("repeats", Path(result["report"]).read_text())
        with ZipFile(result["path"]) as book:
            self.assertIn(b"Saved", book.read("c0.xhtml"))
            self.assertNotIn("c1.xhtml", book.namelist())

    def test_reading_popup_on_next_page_and_next_chapter(self):
        url = bilinovel.example_url
        base = url.removesuffix("catalog")
        self.pages = {
            url: """<h1 class="book-title">Test</h1>
                <li class="jsChapter"><a href="1.html">One</a></li>
                <li class="jsChapter"><a href="javascript:cid(1)">Two</a></li>""",
            base + "1.html": """<h1 id="atitle">One</h1><div id="acontent"><p>Before</p></div>
                <button class="nextlink" onclick="location.href='1_2.html'">下一页</button>
                <div role="dialog" style="position:fixed;inset:0;background:#0008">
                  <button aria-label="关闭" onclick="this.parentElement.remove()">×</button>
                  <h2>解锁更多内容</h2><button onclick="location.href='/ad'">观看一则广告</button>
                </div>""",
            base + "1_2.html": """<div id="acontent"><p>After</p></div>
                <a class="nextlink" href="2.html">下一章</a>
                <iframe style="position:fixed;inset:0;width:100%;height:100%"
                        src="https://frame.example/prompt"></iframe>
                <script>onmessage = e => {if(e.data === 'dismiss') document.querySelector('iframe').remove()}</script>""",
            "https://frame.example/prompt": """<div class="fc-dialog">
                <h2>Unlock more content</h2>
                <button onclick="parent.postMessage('watch','*')">Watch a short ad</button>
                <button class="fc-close" onclick="parent.postMessage('dismiss','*')"
                    style="width:20px;height:20px"></button></div>""",
            base + "2.html": """<h1 id="atitle">Two</h1><div id="acontent"><p>Final</p></div>""",
        }
        result = self.pull(bilinovel, url, "EPUB")
        self.assertEqual(result["state"], "complete", self.events)
        self.assertEqual(self.hits, [url, base + "1.html", base + "1_2.html",
                                     "https://frame.example/prompt", base + "2.html"])
        self.assertEqual(sum("Closed the reading popup" in e["message"] for e in self.events), 2)
        with ZipFile(result["path"]) as book:
            first = book.read("c0.xhtml")
            self.assertEqual(first.count(b"Before"), 1)
            self.assertEqual(first.count(b"After"), 1)
            self.assertIn(b"Final", book.read("c1.xhtml"))

    def test_bilinovel_skipped_page_does_not_cache_truncated_chapter(self):
        url = bilinovel.example_url
        base = url.removesuffix("catalog")
        self.pages[url] = """<h1 class="book-title">Test</h1>
            <li class="jsChapter"><a href="1.html">First</a></li>
            <li class="jsChapter"><a href="2.html">Second</a></li>"""
        self.pages[base + "1.html"] = """<h1 id="atitle">First</h1>
            <div id="acontent"><p>Incomplete</p></div>
            <script>window.ReadParams={url_next:'1_3.html'}</script>
            <a class="nextlink" href="1_3.html">下一页</a>"""
        self.pages[base + "2.html"] = """<h1 id="atitle">Second</h1>
            <div id="acontent"><p>Remaining chapter</p></div>"""
        result = self.pull(bilinovel, url, "EPUB")
        self.assertEqual(result["state"], "partial", self.events)
        self.assertIn("skips a page", Path(result["report"]).read_text())
        self.assertEqual(self.hits, [url, base + "1.html", base + "2.html"])
        self.assertEqual(len(list((self.root / "metadata/Bilinovel/3338/chapters").glob("*.json"))), 1)
        with ZipFile(result["path"]) as book:
            self.assertIn(b"Remaining chapter", book.read("c0.xhtml"))
            self.assertNotIn(b"Incomplete", book.read("c0.xhtml"))

    def test_bilinovel_skips_css_hidden_decoy_paragraphs(self):
        url = bilinovel.example_url
        base = url.removesuffix("catalog")
        self.pages = {
            url: """<html lang="zh"><h1 class="book-title">Test</h1>
                <li class="jsChapter"><a href="123.html">Prologue</a></li>""",
            base + "123.html": """<h1 id="atitle">Prologue</h1>
                <div id="acontent"><div class="contente">
                  <p data-k1 style="position:absolute;transform:scale(0)">Later decoy</p>
                  <p data-k2>Opening</p>
                  <p data-k3 style="opacity:0">Opacity decoy</p>
                  <p data-k4 style="font-size:0;line-height:0">Tiny decoy</p>
                  <p data-k5 style="content-visibility:hidden">CV decoy</p>
                  <div style="transform:scale(0)"><p data-k6>Wrapped decoy</p></div>
                  <p data-k7>Middle <span style="transform:scale(0)">inline trap</span>end</p>
                  <p data-k8>Later decoy</p>
                </div></div>""",
        }
        for illustrated in (True, False):
            with self.subTest(illustrated=illustrated):
                tmp = TemporaryDirectory()
                self.addCleanup(tmp.cleanup)
                self.root = Path(tmp.name)
                result = self.pull(bilinovel, url, "EPUB", images=illustrated)
                self.assertEqual(result["state"], "complete", self.events)
                body = self.check_epub(result["path"], "zh")
                xml = ElementTree.fromstring(body)
                paragraphs = [node.text for node in xml.iter() if node.tag.endswith("}p")]
                self.assertEqual(paragraphs, ["Opening", "Middle end", "Later decoy"])

    def test_bilinovel_images_in_both_formats_and_cache_upgrade(self):
        url = bilinovel.example_url
        base = url.removesuffix("catalog")
        art = "https://art.example/plate.png"
        self.pages = {
            url: """<html lang="en"><h1 class="book-title">Book</h1>
                <li class="jsChapter"><a href="123.html">One</a></li>""",
            base + "123.html": f"""<h1 id="atitle">One</h1>
                <img src="/logo.png"><div id="acontent"><p>Before</p>
                <img class="imagecontent" src="{art}" alt="A &amp; B">
                <p>Between</p></div>
                <script>window.ReadParams={{url_next:'/novel/3338/123_2.html'}}</script>""",
            base + "123_2.html": f"""<div id="acontent">
                <p><img class="imagecontent" data-src="{art}">After</p></div>
                <script>window.ReadParams={{url_next:'/novel/3338/124.html'}}</script>""",
            art: picture(),
            "https://www.bilinovel.com/logo.png": picture("JPEG"),
        }
        folder = self.root / "books/Bilinovel/3338"
        folder.mkdir(parents=True)
        old = folder / "https___www_bilinovel_com_novel_3338_123_html.json"
        saved = json.dumps(["One", ["Before", "Between", "After"]])
        old.write_text(saved)
        result = self.pull(bilinovel, url, "EPUB")
        self.assertEqual(result["state"], "complete", self.events)
        metadata = self.root / "metadata/Bilinovel/3338"
        self.assertEqual((metadata / "text-backup" / old.name).read_text(), saved)
        self.assertTrue((metadata / "chapters" / old.name).is_file())
        self.assertFalse(old.exists())
        self.assertIn("Complete - 1 chapter - Illustrated", Path(result["path"]).name)
        body = self.check_epub(result["path"], "en")
        self.assertIn('alt="A &amp; B"', body)
        self.assertNotIn(art, body)
        xml = ElementTree.fromstring(body)
        nodes = [node for node in xml.iter() if node.tag.endswith(("}p", "}img"))]
        self.assertEqual([node.text for node in nodes], ["Before", None, "Between", None, "After"])
        with ZipFile(result["path"]) as book:
            art_paths = [name for name in book.namelist() if name.startswith("images/")]
            self.assertEqual(art_paths, [nodes[1].attrib["src"]])
            self.assertEqual(nodes[1].attrib["src"], nodes[3].attrib["src"])
            self.assertEqual(book.read(art_paths[0]), self.pages[art])
            manifest = ElementTree.fromstring(book.read("book.opf"))
            self.assertEqual(manifest.find('.//{*}item[@media-type="image/png"]').attrib["href"],
                             art_paths[0])
        self.hits.clear()
        result = self.pull(bilinovel, url, "PDF")
        self.assertIn(b"/Subtype /Image", Path(result["path"]).read_bytes())
        result = self.pull(bilinovel, url, "EPUB", images=False)
        body = self.check_epub(result["path"], "en")
        self.assertNotIn("<img", body)
        self.assertIn("After", body)
        self.assertEqual(self.hits, [url, url])

    def test_linked_image_only_and_failed_image_retry(self):
        url = "https://example.org/book"
        self.pages = {
            url: '<h1>Book</h1><nav><a href="/gallery">Gallery</a><a href="/text">Text</a></nav>',
            "https://example.org/gallery": '<article><img data-src="/cover.webp"></article>',
            "https://example.org/cover.webp": picture("WEBP"),
            "https://example.org/text": '<article><p>Start</p><img src="/art.png"><p>End</p></article>',
            "https://example.org/art.png": b"not an image",
        }
        options = {"links": "nav a", "body": "article"}
        result = self.pull(linked, url, "EPUB", options)
        self.assertEqual(result["state"], "partial", self.events)
        report = Path(result["report"])
        destination = Path(result["path"])
        self.assertIn("unavailable illustration", report.read_text())
        self.assertEqual(report.stem, destination.stem)
        self.assertIn("Partial - 2 chapters - Illustrated", destination.stem)
        self.assertEqual(report.parent.name, "reports")
        self.assertEqual(destination.parent, self.root / "exports/Linked chapters/Book")
        self.assertEqual(report.parent.parent.parent, self.root / "metadata/Linked chapters")
        self.assertEqual(list(destination.parent.iterdir()), [destination])
        with ZipFile(result["path"]) as book:
            self.assertIn(b"<img", book.read("c0.xhtml"))
            self.assertIn(b"End", book.read("c1.xhtml"))
            self.assertNotIn(b"<img", book.read("c1.xhtml"))
        self.pages["https://example.org/art.png"] = picture()
        self.hits.clear()
        result = self.pull(linked, url, "EPUB", options)
        self.assertEqual(result["state"], "complete", self.events)
        self.assertNotIn("https://example.org/gallery", self.hits)
        with ZipFile(result["path"]) as book:
            self.assertIn(b"<img", book.read("c1.xhtml"))
            entry = ElementTree.fromstring(book.read("c0.xhtml"))
            cover = entry.find(".//{*}img").attrib["src"]
        path = report.parent.parent / cover
        path.rename(path.with_suffix(".bak"))
        self.hits.clear()
        result = self.pull(linked, url, "EPUB", options)
        self.assertEqual(result["state"], "complete", self.events)
        self.assertTrue(path.is_file())
        self.assertIn("https://example.org/gallery", self.hits)
        restored = path.read_bytes()
        path.write_bytes(b"damaged")
        self.hits.clear()
        result = self.pull(linked, url, "PDF", options)
        self.assertEqual(result["state"], "complete", self.events)
        self.assertEqual(path.read_bytes(), restored)
        self.assertNotIn("https://example.org/text", self.hits)

    def test_text_only_omits_gallery_before_and_after_illustrated_export(self):
        url = "https://example.org/list"
        options = {"links": "nav a", "body": "article"}
        self.pages = {
            url: '<nav><a href="/gallery">Art</a><a href="/story">One</a></nav>',
            "https://example.org/gallery": '<article><img src="/art.jpeg"></article>',
            "https://example.org/art.jpeg": picture("JPEG"),
            "https://example.org/story": '<article><p>Story</p></article>',
        }
        for illustrated in (False, True, False):
            self.hits.clear()
            result = self.pull(linked, url, "EPUB", options, images=illustrated)
            self.assertEqual(result["state"], "complete", self.events)
            with ZipFile(result["path"]) as book:
                images = [name for name in book.namelist() if name.startswith("images/")]
                if illustrated:
                    self.assertEqual(book.read(images[0]), self.pages["https://example.org/art.jpeg"])
                    self.assertIn(b"<img", book.read("c0.xhtml"))
                    self.assertIn(b"Story", book.read("c1.xhtml"))
                else:
                    self.assertFalse(images)
                    self.assertIn(b"Story", book.read("c0.xhtml"))
                    self.assertNotIn("c1.xhtml", book.namelist())
        self.assertEqual(self.hits, [url])

    def test_linked_chapters_stop_resume_and_language(self):
        origin = "https://example.org"
        url = origin + "/shelf?id=1"
        self.pages = {
            url: """<html lang="fr"><h1>La forêt</h1><nav>
                <a href="/one">Un</a><a href="/one#again">Duplicate</a>
                <a href="https://elsewhere.example/two">Other site</a>
                <a href="/two">Deux</a></nav>""",
            origin + "/one": '<article>Le début.</article><a href="/more">Suivant</a>',
            origin + "/more": '<article>La fin.</article><a href="/two">Deux</a>',
            origin + "/two": '<article>Le retour.</article>',
        }
        options = {"links": "nav a", "body": "article", "next": "a"}
        result = self.pull(linked, url, "EPUB", options, lambda: len(self.hits) == 3)
        self.assertEqual(result["state"], "partial")
        body = self.check_epub(result["path"], "fr")
        self.assertIn("Le début.", body)
        self.assertIn("La fin.", body)
        self.assertNotIn("Le retour.", body)
        result = self.pull(linked, url, "EPUB", options)
        self.assertEqual(result["state"], "complete")
        self.assertEqual(self.hits, [url, origin + "/one", origin + "/more", url, origin + "/two"])
        with ZipFile(result["path"]) as book:
            self.assertIn("Le retour.", book.read("c1.xhtml").decode())

    def test_unknown_language_and_text_direction(self):
        path = self.root / "unknown.epub"
        engine.write(path, "Test", [("عنوان", ["نص", "日本語"])], self.browser)
        text = self.check_epub(path, "und")
        self.assertIn('<p dir="auto">نص</p>', text)
        self.assertIn("日本語", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
