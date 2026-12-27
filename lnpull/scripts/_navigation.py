"""Load reader documents and recover from temporary network and server failures."""

from email.utils import parsedate_to_datetime
from math import ceil
from time import monotonic, time

from playwright.sync_api import Error, TimeoutError as ReaderTimeout


RETRY_DELAYS = (5, 15)
TRANSIENT_HTTP = {408, 500, 502, 503, 504, 520, 521, 522, 523, 524}
TRANSIENT_NETWORK = (
    "ERR_HTTP_RESPONSE_CODE_FAILURE", "ERR_TIMED_OUT", "ERR_CONNECTION_TIMED_OUT",
    "ERR_CONNECTION_RESET", "ERR_CONNECTION_CLOSED", "ERR_EMPTY_RESPONSE",
    "ERR_NETWORK_CHANGED", "ERR_HTTP2_PROTOCOL_ERROR",
)


def retry_after(header):
    if not header:
        return None
    if header.isdecimal():
        return int(header)
    try:
        return max(0, ceil(parsedate_to_datetime(header).timestamp() - time()))
    except (TypeError, ValueError, OverflowError):
        return None


def _wait(page, seconds, stopped):
    # Pump the browser's events while keeping Stop and save responsive.
    end = monotonic() + seconds
    while (remaining := end - monotonic()) > 0:
        if stopped():
            raise InterruptedError
        page.wait_for_timeout(min(200, ceil(1000 * remaining)))


def navigate(page, url, options, *, label="Catalog", referer=None, is_verification=None,
             button=None, on_obstruction=None):
    """Follow a reader control, visit a URL or reload the current document."""
    notify = getattr(options, "notify", None)
    stopped = getattr(options, "stopped", None) or (lambda: False)
    observed = None

    def observe(response):
        # Chromium can emit the HTTP status and then reject goto() when an
        # error response has no body. Ignore failures from images and iframes.
        nonlocal observed
        if response.request.is_navigation_request() and response.frame == page.main_frame:
            observed = response

    for attempt in range(len(RETRY_DELAYS) + 1):
        if stopped():
            raise InterruptedError
        observed = None
        delay = None
        page.on("response", observe)
        try:
            if button is not None and attempt == 0:
                before = page.url
                if on_obstruction:
                    try:
                        button.click(trial=True, timeout=700)
                    except ReaderTimeout:
                        on_obstruction(page, button, options)
                try:
                    button.click(timeout=10000)
                except ReaderTimeout as exc:
                    # A delayed overlay can appear after the trial click. Never
                    # repeat a click that has already started a navigation.
                    if (not on_obstruction or observed is not None or page.url != before
                            or "intercepts pointer events" not in str(exc)):
                        raise
                    on_obstruction(page, button, options)
                    button.click(timeout=10000)
                if not (is_verification and is_verification(page)):
                    try:
                        page.wait_for_url(lambda current: current != before,
                                          wait_until="domcontentloaded", timeout=8000)
                    except ReaderTimeout:
                        if observed is None and not (is_verification and is_verification(page)):
                            raise ValueError("The reader button did not open another page.")
                        if observed is not None:
                            raise
                response = observed
            elif url is None:
                response = page.reload(wait_until="domcontentloaded")
            else:
                response = page.goto(url, referer=referer, wait_until="domcontentloaded")
        except Error as exc:
            response = observed
            if response is None or response.status < 400:
                if isinstance(exc, ReaderTimeout):
                    reason = "the request timed out"
                else:
                    code = next((code for code in TRANSIENT_NETWORK if code in str(exc)), None)
                    if not code:
                        raise
                    reason = f"the browser could not load the page ({code})"
                response = None
        else:
            if response is None or response.ok:
                return response
            if is_verification and is_verification(page):
                # Let the reader hand this existing form to the user.
                return response
        finally:
            page.remove_listener("response", observe)

        if response is not None:
            status = response.status
            reason = f"HTTP {status} {response.status_text}".strip()
            if status == 522:
                reason = "HTTP 522 (the site's server did not respond)"
            delay = retry_after(response.headers.get("retry-after"))
            if status in (401, 403):
                raise Error(f"{label} · {reason}. Access denied. Check the link in your browser.")
            if status in (404, 410):
                raise ValueError(f"{label} · {reason}. The page is unavailable.")
            if status == 429 and delay is None:
                raise Error(f"{label} · HTTP 429. The site is limiting requests. Try again later.")
            if status not in TRANSIENT_HTTP and status != 429:
                raise Error(f"{label} · {reason}. Check the link in your browser.")

        if delay is not None and delay > 120:
            raise Error(f"{label} · {reason}. The site asks you to wait {delay} seconds before retrying.")
        # A JavaScript-only button may have no published URL. Reloading its
        # source page would put the reader back on the previous chapter.
        if button is not None and url is None:
            raise Error(f"{label} · {reason}. Try the export again later.")
        if attempt == len(RETRY_DELAYS):
            advice = f"Try again in {delay} seconds." if delay else "Try again later."
            raise Error(f"{label} · {reason} after {attempt + 1} attempts. {advice}")
        seconds = max(RETRY_DELAYS[attempt], delay or 0)
        if notify:
            notify(f"{label} · {reason}. Retrying in {seconds} seconds "
                   f"({attempt + 1}/{len(RETRY_DELAYS)})…")
        _wait(page, seconds, stopped)
