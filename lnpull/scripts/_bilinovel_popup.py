"""Handle the dismissible reading prompt while keeping the same reader page."""

import re

from playwright.sync_api import Error, TimeoutError as ReaderTimeout


_OFFER = re.compile(
    r"解[锁鎖]更多[内內]容|[观觀]看一[则則](?:短)?[广廣]告|"
    r"unlock more content|watch a (?:short )?ad\b", re.I
)

# Keep the search inside the panel that contains the offer. In particular,
# never use a page-wide close button or choose the watch-ad action.
_CLOSE = r"""heading => {
    const closeName = /^(?:×|✕|✖|x|close(?: (?:dialog|window|message|popup))?|dismiss|(?:关闭|關閉)(?:窗口|視窗|訊息|消息|对话框|對話框|弹窗)?)$/i;
    if (heading.closest('#acontent')) return null;
    for (let panel = heading.parentElement; panel; panel = panel.parentElement) {
        if (panel === document.body && window === window.top) break;
        for (const el of panel.querySelectorAll(
                'button, [role=button], [aria-label], [title], [class*="close" i], [id*="close" i], span, a')) {
            if (!el.getClientRects().length || getComputedStyle(el).visibility !== "visible") continue;
            const labels = [el.getAttribute("aria-label"), el.getAttribute("title"), el.textContent];
            if (labels.some(s => typeof s === "string" && closeName.test(s.trim()))) return el;
            if (/(^|[\s_-])close($|[\s_-])/i.test([el.className, el.id].join(" "))
                && !el.textContent.trim()) return el;
        }
        if (panel.matches('body, dialog, [role=dialog], [aria-modal=true], .fc-dialog') ||
            getComputedStyle(panel).position === "fixed") break;
    }
    return null;
}"""


def _close_offer(page):
    # The offer may live in an embedded frame that disappears as it closes.
    for frame in page.frames:
        try:
            heading = frame.get_by_text(_OFFER).first
            if not heading.is_visible():
                continue
            handle = heading.evaluate_handle(_CLOSE, timeout=700)
            try:
                close = handle.as_element()
                if close:
                    close.click(timeout=1500)
                    return True
            finally:
                handle.dispose()
        except Error:
            if page.is_closed():
                raise
    return False


def _covered(button):
    # Test the same point a normal pointer click would use without firing it.
    return button.evaluate("""el => {
        const r = el.getBoundingClientRect();
        const x = (Math.max(0, r.left) + Math.min(innerWidth, r.right)) / 2;
        const y = (Math.max(0, r.top) + Math.min(innerHeight, r.bottom)) / 2;
        const hit = document.elementFromPoint(x, y);
        return !!hit && !el.contains(hit);
    }""", timeout=1000)


def clear_obstruction(page, button, options):
    """Called only when Playwright cannot reach a reader control."""
    if not button.is_visible() or not _covered(button):
        return
    if _close_offer(page):
        try:
            button.click(trial=True, timeout=1500)
        except ReaderTimeout:
            pass  # The panel may still need a decision from the user.
        else:
            notify = getattr(options, 'notify', None)
            if notify:
                notify("Closed the reading popup. Continuing on the same page.")
            return

    if not button.is_visible() or not _covered(button):
        return
    interact = getattr(options, 'on_verification', None)
    if not interact:
        raise Error("A popup is blocking the reader button. Close it in Live page to continue.")

    def state():
        return "verification" if _covered(button) else "ready"

    interact(page, state, prompt=(
        "A popup is covering the reader. Close it in Live page or complete the site's prompt. "
        "The export resumes automatically."
    ))
