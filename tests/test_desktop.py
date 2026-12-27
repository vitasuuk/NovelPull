"""Exercise real Qt controls and the headless worker with local fixtures only."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
from zipfile import ZipFile

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from playwright.sync_api import Browser
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QToolButton

from novelpull import engine
from novelpull.app import application, MainWindow
from novelpull.scripts import bilinovel, linked


class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        with patch("novelpull.app.discover_scripts", return_value=({"one": bilinovel, "two": linked}, [])):
            self.window = MainWindow()
        self.editor = self.window.editor
        self.work = self.window.work
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window.close()
        self.wait_for(lambda: self.window.job is None)
        self.window.deleteLater()
        self.app.processEvents()

    def wait_for(self, condition):
        end = time.monotonic() + 20
        while not condition():
            self.app.processEvents()
            if time.monotonic() >= end:
                self.fail(f"Timed out. {self.work.log.toPlainText()}")
            time.sleep(0.01)

    def test_controls_and_resizing(self):
        window = self.window
        editor = self.editor
        self.assertTrue(editor.illustrations.isChecked())
        editor.illustrations.click()
        self.assertFalse(editor.submit.isEnabled())
        editor.example.click()
        self.assertEqual(editor.url.text(), bilinovel.example_url)
        self.assertTrue(editor.submit.isEnabled())
        editor.scripts.setCurrentRow(1)
        self.assertFalse(editor.example.isVisible())
        self.assertFalse(editor.submit.isEnabled())
        editor.url.setText("https://example.org/book")
        editor.options["links"].setText("nav a")
        editor.options["body"].setText("article")
        editor.formats.buttons()[1].click()
        self.assertTrue(editor.submit.isEnabled())
        self.assertEqual(editor.submit.text(), "Export PDF")
        self.assertFalse(editor.illustrations.isChecked())
        editor.scripts.setCurrentRow(0)
        self.assertEqual(editor.url.text(), bilinovel.example_url)
        editor.scripts.setCurrentRow(1)
        self.assertEqual(editor.options["links"].text(), "nav a")

        window.toggle.click()
        window.resize(395, 545)
        self.app.processEvents()
        self.assertEqual(window.split.orientation(), Qt.Vertical)
        self.assertTrue(editor.submit.isVisible())
        original = editor.url.size()
        for width, height in [(770, 640), (1180, 865), (1700, 1150)]:
            window.resize(width, height)
            self.app.processEvents()
            self.assertEqual(window.split.orientation(), Qt.Horizontal)
            self.assertEqual(editor.scroll.horizontalScrollBar().maximum(), 0)
            self.assertTrue(self.work.page.isVisible())
        self.assertGreater(editor.url.width(), original.width())
        self.assertGreater(editor.url.height(), original.height())
        self.assertTrue(self.work.docked)
        window.toggle.click()
        self.app.processEvents()
        self.assertTrue(self.work.isHidden())
        self.assertFalse(self.work.docked)

    def test_notifications_for_action_and_completion(self):
        with patch.object(self.window, "notify_user") as notify:
            self.window.report({"stage": "popup", "message": "Popup blocking reader.",
                                "controls": object(), "instruction": "Close the popup."})
            self.window.report({"stage": "verification", "message": "Verify in Live page.",
                                "controls": object(), "instruction": "Complete verification."})
            self.window.report({"state": "complete", "message": "Book · 10 chapters saved\nExtra line"})
            self.window.report({"state": "partial", "message": "Book · 9 chapters saved"})
            self.window.report({"state": "error", "message": "Network error"})
            self.window.report({"state": "stopped", "message": "Stopped by user"})
        self.assertEqual(notify.call_args_list, [
            (("NovelPull — Action needed", "Popup blocking reader."),),
            (("NovelPull — Verification needed", "Verify in Live page."),),
            (("NovelPull — Export complete", "Book · 10 chapters saved"),),
            (("NovelPull — Partial export", "Book · 9 chapters saved"),),
            (("NovelPull — Export failed", "Network error"),),
        ])

        def which(cmd):
            return "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe" if cmd in ("wslpath", "powershell.exe") else None

        with patch("novelpull.app.sys.platform", "linux"), \
                patch("novelpull.app.QApplication.platformName", return_value="xcb"), \
                patch("novelpull.app.QApplication.alert") as alert, \
                patch("novelpull.app.shutil.which", side_effect=which), \
                patch.object(self.window, "_notification_icon", return_value=Path("/tmp/novelpull-icon.png")), \
                patch("novelpull.app.subprocess.check_output", return_value=r"C:\tmp\novelpull-icon.png"), \
                patch("novelpull.app.subprocess.Popen") as popen:
            self.window.notify_user("NovelPull — Action needed", "Close 'this'\npopup")
        alert.assert_called_once_with(self.window)
        args = popen.call_args.args[0]
        self.assertEqual(args[-2], "-Command")
        self.assertIn("$aumid = 'NovelPull'", args[-1])
        self.assertIn("DisplayName", args[-1])
        self.assertIn(r"C:\tmp\novelpull-icon.png", args[-1])
        self.assertIn("Close ''this'' popup", args[-1])
        self.assertIn("NovelPull — Action needed", args[-1])

    def test_window_buttons(self):
        window = self.window
        title = window.titlebar
        title.maximize.click()
        self.app.processEvents()
        self.assertTrue(window.isMaximized())
        title.maximize.click()
        self.app.processEvents()
        self.assertFalse(window.isMaximized())
        self.assertFalse(window.toggle.isChecked())
        title.findChild(QToolButton, "minimize").click()
        self.assertTrue(window.isMinimized())
        window.showNormal()
        title.findChild(QToolButton, "close").click()
        self.assertFalse(window.isVisible())

    def test_export_and_report_folders(self):
        with patch.object(self.window, "open_folder") as open_folder:
            self.editor.exports.click()
            open_folder.assert_called_once_with(engine.ROOT / "exports")
        export = engine.ROOT / "exports/Bilinovel/3338/book.epub"
        report = engine.ROOT / "metadata/Bilinovel/3338/reports/book.txt"
        opened = []
        self.work.folder_requested.disconnect()
        self.work.folder_requested.connect(opened.append)
        self.window.toggle.click()
        self.work.begin("Bilinovel")
        self.work.record(dict(message="Partial", state="partial", path=str(export), report=str(report)))
        self.work.location.click()
        self.work.reports.click()
        self.assertEqual(opened, [export.parent, report.parent])
        self.work.begin("Bilinovel")
        self.work.record(dict(message="No book saved", state="error", report=str(report)))
        self.assertTrue(self.work.location.isHidden())
        self.assertTrue(self.work.reports.isVisible())
        self.work.begin("Bilinovel")
        self.work.record(dict(message="Saved", state="complete", path=str(export)))
        self.assertTrue(self.work.reports.isHidden())
        self.assertTrue(self.work.location.isVisible())

    def test_manual_verification_mid_chapter(self):
        # A local form with a dummy text field. No requests leave the fixture.
        original = Browser.new_page
        hits = []
        prompt = """<h1>人机阅读验证</h1>
            <form onsubmit="event.preventDefault();
              if (this.elements.note.value === 'demo') location.replace('123_2.html');
              else document.querySelector('output').textContent='Try again'">
              <input name="note" style="position:absolute;top:100px;left:50px;width:150px;height:36px">
              <button style="position:absolute;top:180px;left:50px;width:120px;height:40px">Continue</button>
              <output></output>
            </form>"""

        def serve(route):
            path = route.request.url.rsplit("/", 1)[-1]
            hits.append(path)
            if path == "catalog":
                body = """<h1 class="book-title">Test</h1>
                    <li class="jsChapter"><a href="123.html">First</a></li>"""
            elif path == "123.html":
                body = """<h1 id="atitle">First</h1><div id="acontent"><p>Before.</p></div>
                    <a class="nextlink" href="123_2.html">下一页</a>"""
            elif path == "123_2.html" and hits.count(path) == 1:
                body = prompt
            elif path == "123_2.html":
                body = """<div id="acontent"><p>After.</p></div>
                    <script>window.ReadParams={url_next:'/novel/3338/124.html'}</script>"""
            else:
                route.abort()
                return
            route.fulfill(content_type="text/html;charset=utf-8", body=body)

        def open_page(browser, **kwargs):
            page = original(browser, **kwargs)
            page.route("**/*", serve)
            return page

        page = self.work.page

        def click(x, y):
            rect = page.image_rect()
            pos = QPoint(rect.x() + round(x * rect.width() / 560),
                         rect.y() + round(y * rect.height() / 440))
            QTest.mouseClick(page, Qt.LeftButton, pos=pos)

        with TemporaryDirectory() as folder, patch.object(engine, "ROOT", Path(folder)), \
                patch.object(Browser, "new_page", open_page):
            self.editor.example.click()
            self.editor.submit.click()
            self.assertFalse(self.editor.illustrations.isEnabled())
            self.assertTrue(self.window.job.include_illustrations)
            self.window.toggle.click()
            self.wait_for(lambda: self.work.prompt.isVisible())
            self.assertTrue(self.window.toggle.isChecked())
            self.assertIs(self.work.tabs.currentWidget(), page)
            self.assertIn("Paused", self.window.status.text())
            self.assertEqual(self.work.bar.value(), 0)
            self.assertFalse(list(Path(folder).rglob("*.json")))
            self.window.resize(1140, 760)
            self.app.processEvents()
            click(100, 120)
            QTest.keyClicks(page, "x")
            click(100, 200)
            self.wait_for(lambda: page.controls.empty())
            self.assertTrue(self.work.prompt.isVisible())
            click(100, 120)
            QTest.keyClick(page, Qt.Key_Backspace)
            QTest.keyClicks(page, "demo")
            click(100, 200)
            self.wait_for(lambda: self.window.job is None)
            self.assertIsNone(page.controls)
            self.assertTrue(self.editor.illustrations.isEnabled())
            self.assertFalse(self.work.prompt.isVisible())
            self.assertNotIn("demo", self.work.log.toPlainText())
            self.assertEqual(hits, ["catalog", "123.html", "123_2.html", "123_2.html"])
            with ZipFile(next(Path(folder).rglob("*.epub"))) as book:
                text = book.read("c0.xhtml").decode()
                self.assertEqual(text.count("Before."), 1)
                self.assertEqual(text.count("After."), 1)
                self.assertNotIn("人机阅读验证", text)

    def test_popup_needing_user_action_resumes_on_same_page(self):
        original = Browser.new_page
        hits = []

        def serve(route):
            path = route.request.url.rsplit("/", 1)[-1]
            hits.append(path)
            body = {
                "catalog": """<h1 class="book-title">Test</h1>
                    <li class="jsChapter"><a href="1.html">One</a></li>""",
                "1.html": """<h1 id="atitle">One</h1><div id="acontent"><p>Before</p></div>
                    <button class="nextlink" onclick="location.href='1_2.html'">下一页</button>
                    <div role="dialog" style="position:fixed;inset:0;background:#eee">
                      <h2>Unlock more content</h2>
                      <button style="position:absolute;left:40%;top:40%;width:20%;height:20%"
                        onclick="this.parentElement.remove()">Continue reading</button></div>""",
                "1_2.html": '<div id="acontent"><p>After</p></div>',
            }[path]
            route.fulfill(content_type="text/html;charset=utf-8", body=body)

        def open_page(browser, **kwargs):
            page = original(browser, **kwargs)
            page.route("**/*", serve)
            return page

        with TemporaryDirectory() as folder, patch.object(engine, "ROOT", Path(folder)), \
                patch.object(Browser, "new_page", open_page):
            self.editor.example.click()
            self.editor.submit.click()
            self.window.toggle.click()
            self.wait_for(lambda: self.work.prompt.isVisible())
            self.assertIn("popup", self.work.prompt.text())
            self.assertIn("popup", self.window.status.text())
            self.assertIs(self.work.tabs.currentWidget(), self.work.page)
            self.assertEqual(hits, ["catalog", "1.html"])
            self.app.processEvents()
            QTest.mouseClick(self.work.page, Qt.LeftButton, pos=self.work.page.image_rect().center())
            self.wait_for(lambda: self.window.job is None)
            self.assertIsNone(self.work.page.controls)
            self.assertEqual(hits, ["catalog", "1.html", "1_2.html"])
            with ZipFile(next(Path(folder).rglob("*.epub"))) as book:
                text = book.read("c0.xhtml")
                self.assertIn(b"Before", text)
                self.assertIn(b"After", text)

    def test_stop_during_catalog_verification(self):
        original = Browser.new_page

        def open_page(browser, **kwargs):
            page = original(browser, **kwargs)
            page.route("**/*", lambda route: route.fulfill(
                status=403, content_type="text/html;charset=utf-8", body="<h1>人機閱讀驗證</h1><input>"))
            return page

        with TemporaryDirectory() as folder, patch.object(engine, "ROOT", Path(folder)), \
                patch.object(Browser, "new_page", open_page):
            self.editor.example.click()
            self.editor.submit.click()
            self.wait_for(lambda: self.work.prompt.isVisible())
            self.editor.submit.click()
            self.wait_for(lambda: self.window.job is None)
            self.assertIn("Export stopped", self.window.status.text())
            self.assertIsNone(self.work.page.controls)
            self.assertTrue(self.editor.url.isEnabled())
            self.assertFalse(list(Path(folder).iterdir()))

    def test_stop_during_catalog_retry(self):
        original = Browser.new_page
        hits = []

        def serve(route):
            hits.append(route.request.url)
            route.fulfill(status=503, content_type="text/html", body="")

        def open_page(browser, **kwargs):
            page = original(browser, **kwargs)
            page.route("**/*", serve)
            return page

        with TemporaryDirectory() as folder, patch.object(engine, "ROOT", Path(folder)), \
                patch.object(Browser, "new_page", open_page):
            self.editor.example.click()
            self.editor.submit.click()
            self.wait_for(lambda: "Retrying" in self.work.log.toPlainText())
            self.assertIn("HTTP 503", self.work.detail.text())
            self.editor.submit.click()
            self.wait_for(lambda: self.window.job is None)
            self.assertIn("Export stopped", self.window.status.text())
            self.assertEqual(hits, [bilinovel.example_url])
            self.assertFalse(list(Path(folder).iterdir()))

    def test_live_export_stop_and_resume(self):
        original = Browser.new_page
        hits = []

        def serve(route):
            path = route.request.url.rsplit("/", 1)[-1]
            hits.append(path)
            if path == "book":
                body = """<html lang="en"><h1>The Signal</h1><nav>
                    <a href="/one">Arrival</a><a href="/two">Return</a></nav>"""
            else:
                body = f"<article>The reader opened page {path}.</article>"
            route.fulfill(content_type="text/html;charset=utf-8", body=body)

        def open_page(browser, **kwargs):
            page = original(browser, **kwargs)
            page.route("**/*", serve)
            return page

        editor = self.editor
        editor.scripts.setCurrentRow(1)
        editor.url.setText("https://example.org/book")
        editor.options["links"].setText("nav a")
        editor.options["body"].setText("article")
        with TemporaryDirectory() as folder, patch.object(engine, "ROOT", Path(folder)), \
                patch.object(Browser, "new_page", open_page):
            editor.submit.click()
            self.assertTrue(self.work.isVisible())
            self.assertFalse(editor.url.isEnabled())
            self.wait_for(lambda: self.work.chapters.topLevelItemCount() == 2
                          and not self.work.page.image.isNull())
            self.window.resize(1100, 790)
            self.app.processEvents()
            self.assertGreater(self.work.page.image.width(), 0)
            editor.submit.click()
            self.wait_for(lambda: self.window.job is None)
            self.assertTrue(editor.url.isEnabled())
            self.assertIn("Stopped", next(Path(folder).rglob("*.txt")).read_text("utf8"))
            editor.submit.click()
            self.wait_for(lambda: self.window.job is None)
            self.assertTrue(next(Path(folder).rglob("*.epub")).is_file())
            self.assertEqual(self.work.bar.value(), 2)
            self.assertEqual(self.work.chapters.topLevelItem(1).text(2), "Saved")
            self.assertEqual(hits.count("one"), 1)
            self.assertEqual(hits.count("two"), 1)
            self.assertIn("2 chapters saved", self.work.log.toPlainText())


if __name__ == "__main__":
    unittest.main(verbosity=2)
