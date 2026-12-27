"""Playwright stays on one worker thread. Qt widgets stay on the GUI thread."""

from base64 import b64decode
from queue import SimpleQueue
from time import monotonic

from playwright.sync_api import Error, sync_playwright
from PySide6.QtCore import QThread, Signal

from novelpull.engine import pull


class ExportJob(QThread):
    progress = Signal(dict)
    frame = Signal(bytes)

    def __init__(self, script, url, fmt, options, viewport, include_illustrations=True):
        super().__init__()
        self.script = script
        self.url = url
        self.fmt = fmt
        self.options = options
        self.viewport = viewport
        self.include_illustrations = include_illustrations
        self.streaming = False
        self.interactive = False

    def notify(self, message, **data):
        self.progress.emit({"message": message, **data})

    def watch(self, page):
        """Mirror Chromium's actual viewport without a web view or a second window."""
        page.set_viewport_size(self.viewport)
        last_frame = 0

        def receive(frame):
            nonlocal last_frame
            try:
                session.send("Page.screencastFrameAck", {"sessionId": frame["sessionId"]})
            except Error:
                return  # The reader was closed with a frame still in flight.
            now = monotonic()
            if self.interactive or now - last_frame >= 0.08:
                self.frame.emit(b64decode(frame["data"]))
                last_frame = now

        try:
            session = page.context.new_cdp_session(page)
            session.on("Page.screencastFrame", receive)
            session.send("Page.startScreencast", {"format": "jpeg", "quality": 80})
            self.streaming = True
        except Error as exc:
            self.notify(f"Page preview unavailable. {exc}", stage="no_preview")

    def verify(self, page, page_state, *, prompt=None):
        """Hand the live page to the user. Only Chromium's thread touches the page."""
        commands = SimpleQueue()
        # Enlarge the verification form. A popup needs its original layout so
        # the blocked control stays in view while the user closes the panel.
        view = self.viewport if prompt else {"width": 560, "height": 440}
        reason = "popup" if prompt else "verification"
        self.interactive = True
        try:
            if not prompt:
                page.set_viewport_size(view)
            self.frame.emit(page.screenshot(timeout=5000))
            message = ("A popup is blocking the reader in Live page." if prompt else
                       f"{self.script.name} is waiting for your verification in Live page.")
            self.notify(message, stage=reason, controls=commands,
                        instruction=prompt or getattr(self.script, "verification_hint",
                                                     "Complete the site's verification in Live page to resume."))
            last_prompt = last_image = monotonic()
            while True:
                if self.isInterruptionRequested():
                    raise InterruptedError
                page.wait_for_timeout(60)
                try:
                    state = page_state()
                except Error as exc:
                    if "Execution context was destroyed" in str(exc):
                        continue  # The site is navigating after the user's submission.
                    raise
                if state == "ready":
                    break
                if state != "verification":
                    if monotonic() - last_prompt > 20:
                        raise Error("The site did not return to the book after verification.")
                    continue
                last_prompt = monotonic()
                if not self.streaming and last_prompt - last_image > 0.4:
                    self.frame.emit(page.screenshot(timeout=5000))
                    last_image = last_prompt
                # Forward direct user gestures only. Recheck the page after each
                # click or key so no queued input is sent to a returned chapter.
                if commands.empty():
                    continue
                action, value = commands.get_nowait()
                if action == "click":
                    x, y = value
                    page.mouse.click(x * view["width"], y * view["height"])
                elif action == "text":
                    page.keyboard.type(value)
                elif action == "key":
                    page.keyboard.press(value)
                elif action == "scroll":
                    page.mouse.wheel(0, value)
        finally:
            self.interactive = False
            if not prompt and not page.is_closed():
                page.set_viewport_size(self.viewport)
        message = "Popup closed." if prompt else "Verification complete."
        self.notify(f"{message} Resuming the export.", stage="verified")

    def run(self):
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True, channel="chromium")
                try:
                    pull(browser, self.script, self.url, self.fmt, self.notify,
                         self.isInterruptionRequested, self.options, self.watch, self.verify,
                         include_illustrations=self.include_illustrations)
                finally:
                    browser.close()
        except Exception as exc:
            self.notify(str(exc) or type(exc).__name__, state="error")
