# NovelPull

NovelPull is a Qt desktop app for saving web novels as **EPUB** or **PDF**. Choose a website script, paste a book or catalog URL, and export the text and illustrations in reading order.

**The script follows the site's layout. The book can be in any language.** Each script finds chapters and reads their pages. NovelPull handles the script picker, progress, saved chapters, and file creation. It keeps the original text for reading or later translation in a separate tool.

![NovelPull with export settings and the live page side by side](docs/novelpull.png)

*Work view during an export using local sample pages.* [See the compact window](docs/setup.png).

## Choose a script

NovelPull discovers the readers in [`novelpull/scripts/`](novelpull/scripts/) at startup. Two are included.

| Script | When to use it | What to enter |
| --- | --- | --- |
| **Bilinovel** | A book on bilinovel.com | A book or catalog URL. **Use example** fills in a sample catalog. The script uses [direct page URLs and chapter buttons](#how-bilinovel-navigation-works) and [English names](#english-names-for-bilinovel) in filenames and reports. |
| **Linked chapters** | A site with a single catalog of chapter links on the same host | The catalog URL and CSS selectors for chapter links and content. An optional selector follows links to further pages within a chapter. |

For example, if a catalog lists chapters inside `<div class="chapters">` and each chapter has a single `<article>` containing the story and artwork, choose **Linked chapters** and enter `.chapters a` for **Chapter links** and `article` for **Chapter content**. A selector like `article p` would miss images between paragraphs. Leave **Next page within a chapter** empty for single-page chapters. For chapters with several pages, use a selector such as `a.next-page` that matches the link to the next page.

Selectors depend on the website. Use your browser's Inspect tool to identify the right elements. Sites with button-only navigation, multiple catalog pages, or unusual loading behavior may need a dedicated script.

## Run NovelPull

From the project folder with the environment already installed, run `.venv/bin/python -m novelpull` on Linux or macOS, or `.venv\Scripts\python.exe -m novelpull` on Windows. The interface uses PySide6 widgets. Playwright runs Chromium in the background for reading pages and printing PDFs. No separate browser window opens.

If upgrading from the web UI, activate the project's virtual environment and rerun `python -m pip install -r requirements.txt` to install PySide6. NovelPull organizes existing files into [separate export and metadata folders](#find-your-books) at startup.

For a fresh setup, use Python 3.10 or newer and a graphical desktop. On WSL, use WSLg with a working Wayland display.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install chromium
python -m novelpull.setup_titles
python -m novelpull
```

On Windows, use `py -m venv .venv` and activate with `.venv\Scripts\Activate.ps1` in PowerShell. For PDF output, install fonts that cover the characters in your books.

## Export and resume

1. Choose a script and enter the address and any script-specific settings.
2. Choose **EPUB** for resizable text or **PDF** for fixed pages. **Include illustrations** is on by default. Clear it for a text-only copy that skips image-only entries. Select **Export EPUB** or **Export PDF**.
3. **Work view** opens automatically. **Live page** shows the actual page as it loads and scrolls. It accepts input during manual verification. **Chapters** tracks pending, active, saved, reused and skipped entries. The activity log appears below the controls when space allows and in the **Log** tab on shorter windows.
4. Drag the divider to change the pane sizes, or press **F6** to hide or show the work pane. Narrow windows stack the panes vertically. You can minimize the app during an export.
5. Choose **Book exports** in Work view to see the current book's EPUBs and PDFs. **Exports** opens the entire export library. If there were issues, **Reports** opens the folder with the details.

Because larger novels can take a while and sites can occasionally pause for a popup or verification, NovelPull highlights the taskbar and sends a desktop notification when user action is needed or when an export completes, finishes partially, or fails. (Manual **Stop and save** does not send one.) Under WSL it registers a per-user **NovelPull** Windows toast with the app icon; on native Linux it uses `notify-send`, falling back to the system tray or a beep.

Other shortcuts include **Ctrl+L** for the URL field, **Ctrl+Enter** to start an export, and **F1** for the quick guide.

**Stop and save** takes effect between reader operations. Closing during a run requests the same stop and waits for the worker to finish saving. Completed chapters are reused when you run the same script, URL and settings again, even if you change the output format. To fetch revised text, move the corresponding JSON files out of the book's `metadata` chapter folder.

Use NovelPull for material you have permission to save.

### How Bilinovel navigation works

NovelPull loads the catalog to establish chapter order and volume boundaries. It opens the first entry and collects the text and illustrations on each page.

Within a chapter, NovelPull opens `ReadParams.url_next` directly when it points to the exact next page of the same chapter and book. If that value is missing or stale, NovelPull can open a plain **Next page** link directly or click a scripted control. The activity log indicates which route it used.

At a chapter boundary NovelPull saves the chapter and clicks the reader's **Next chapter** or **Next volume** button. If there is no visible button, it can follow the reader's published next link. When a volume ends without a forward link, NovelPull uses the next volume's first catalog entry. If a link repeats or skips a page, NovelPull reports the problem and can continue from a later valid catalog link.

To retry a partial export, use the same book URL and leave your saved chapters in place. For a missing chapter in the middle of a volume, NovelPull can reopen the closest preceding entry and follow its pages to reach the gap. Those saved pages appear in **Live page** during the retry and are included only once in the book.

To start over for one book, close the app and remove its `metadata/<script>/<book ID>/` folder. This also clears image files, reports, backups and saved English names. To fetch chapters again while keeping those files, remove just the `chapters/` subfolder. Your EPUBs and PDFs stay in `exports/`.

If the “Unlock more content” popup covers a navigation button, NovelPull looks for the popup's own **×** or **Close** control. It leaves the ad option alone. If the reader is still blocked, the desktop app pauses and brings **Live page** forward. Close the popup or respond to the site there. The same export resumes once the button is available.

## Find your books

The **Exports** button opens `exports/`. Each script and book title (using the translated English name when available) has its own folder, while resumable data under `metadata/` stays keyed by book ID. Filenames show the title, completion status, number of saved chapters, whether artwork is included, and the local date and time. For example, `The Lighthouse - Partial - 2 chapters - Illustrated - 2026-12-26 18-03-18.epub` contains two chapters with images.

| Folder under the project | Contents |
| --- | --- |
| `exports/<script>/<title>/` | EPUB and PDF files ready to read or copy |
| `metadata/<script>/<book ID>/reports/` | Text reports for skipped entries, missing images and interrupted runs |
| `metadata/<script>/<book ID>/chapters/` | Saved chapter data used when resuming or changing formats |
| `metadata/<script>/<book ID>/images/` | Local copies of the artwork |
| `metadata/<script>/<book ID>/text-backup/` | Original chapters saved before an illustrated upgrade |
| `metadata/Bilinovel/<book ID>/titles.en.json` | Saved English names for Bilinovel titles |

For the sample Bilinovel book, open `exports/Bilinovel/Witches and hounds/`. A **Partial** book has a matching `.txt` file under `metadata/Bilinovel/3338/reports/`. If a run ends before it saves any content, it can produce just a report. Each export keeps its own filename so earlier versions remain available.

At startup NovelPull moves existing exports and cached data out of the old mixed `books/` folders. It reads the chapter count and illustration status from older NovelPull EPUBs when available. The book contents stay intact and cached chapters can still be reused.

### English names for Bilinovel

NovelPull uses English titles for Bilinovel EPUB, PDF and report filenames, the chapter list and the activity log. Reports show the catalog entry number, the volume when available, the chapter title and the reason for each issue. You can match the entry number to the **Chapters** tab. The book retains its original title, chapter headings, text, illustrations and language.

For an existing installation, run `python -m pip install -r requirements.txt` and `python -m novelpull.setup_titles` once with the virtual environment active. The setup command downloads a 72 MiB Chinese-to-English model into `models/`. Translation runs locally. NovelPull sends no book text or titles to a translation service. If the model is unavailable, the app keeps any saved translations and uses original names where needed.

Machine translations can miss nuances and proper names. To correct one, edit the English value next to its original title in `metadata/Bilinovel/<book ID>/titles.en.json` before your next export. Leave the original title on the left intact. Corrections are reused for both formats and reports without changing chapter cache keys.

The [Argos Chinese-to-English package](https://github.com/argosopentech/argospm-index) uses the OPUS-MT model by Jörg Tiedemann and Santhosh Thottingal, licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The downloaded package's attribution is kept in `models/translate-zh_en-1_9/README.md`.

### When a page fails to load

Both included scripts retry temporary connection and server errors twice, normally after 5 and 15 seconds. The activity log shows the HTTP status when available and the delay before the next attempt. **Stop and save** works during the wait.

An HTTP 522 means the site's server timed out. Leave the app running while it retries. If all three attempts fail, wait for the interval in the log and export the same URL again.

If the site limits requests (HTTP 429), NovelPull waits for the delay the site specifies. If no delay is supplied for a rate limit, or the requested wait exceeds two minutes, the export stops so you can try again later. A failed catalog request leaves saved chapters and earlier exports in place.

### Illustrations

Both included scripts save chapter images in their original reading order, including pages made entirely of illustrations. The finished EPUB or PDF contains the images and works offline. NovelPull reads `<img>` elements in the chapter content, including common lazy-loaded images. It supports JPEG, PNG and GIF, and converts WebP to PNG. Background images and artwork drawn on a canvas need a site-specific reader.

To add illustrations to an older export, run the same book again with **Include illustrations** checked. NovelPull revisits chapters saved as text only, backs up the original chapter files under `text-backup/` and stores the artwork under `images/` in the book's metadata folder. Earlier EPUBs and PDFs remain available in **Exports**.

If an image fails to load, NovelPull saves the available content and lists the affected chapter in the report. Run the same export again to retry those chapters. NovelPull also checks cached images for damage and revisits chapters with missing or damaged files.

### When Bilinovel asks for verification

NovelPull pauses on the current page and brings **Live page** to the front. Click the field inside the site's form, type the code you see in the image, then click the blue **继续阅读** (Continue reading) button. If the site shows another prompt, try again in the same pane.

The app waits while the form is visible and resumes when the site returns to the book. You can still use **Stop and save**. If an earlier run already ended with a partial export, run the same book URL again to reuse your saved chapters.

## Add a website script

Select **Scripts folder** to open the reader directory. Put a trusted Python module such as `my_site.py` in that folder and restart NovelPull. Its name appears in **Website scripts** automatically. Python modules execute when loaded, so review third-party code first.

For a site that works with **Linked chapters**, you can save its selectors in a small reusable script. Replace the example host and selectors with the site's own values.

```python
from urllib.parse import urlsplit

from novelpull.scripts import linked

name = "My reading site"
description = "novels.example"
selectors = {"links": ".chapters a", "body": "article", "next": ""}


def catalog(raw):
    url = linked.catalog(raw)
    if urlsplit(url).hostname != description:
        raise ValueError("Enter a catalog URL from novels.example.")
    return url


def index(page, url, options):
    options.update(selectors)
    return linked.index(page, url, options)


def chapter(page, url, entry, progress, options):
    return linked.chapter(page, url, entry, progress, options)
```

### Script interface

For a custom reader, see [the data types](novelpull/scripts/__init__.py), [Linked chapters](novelpull/scripts/linked.py) and [Bilinovel](novelpull/scripts/bilinovel.py).

- `name` is the unique display name. Optional `description`, `hint` and `example_url` customize the picker. Set `locale` only when a site needs a specific browser locale. Use `fields` to declare text inputs whose values arrive in `options`.
- `catalog(raw)` validates the address and returns a canonical URL. The application uses the URL and settings to identify saved chapters.
- `index(page, url, options)` reads the catalog with a Playwright page and returns `Catalog(title, entries)`. Each `Entry(label, key, data)` needs a stable key unique within the book. Store script-specific navigation details in `data`. Set `book_id` on the catalog if the site has its own stable identifier.
- The optional `prepare_titles(book, metadata, options)` hook can set `book.display_title` and `entry.display_label` for filenames, reports and the UI. The original title and labels remain available for navigation and book content.
- `chapter(page, url, entry, progress, options)` returns `[heading, blocks]`. Each paragraph is a string. To include illustrations when `options.images` is set, call `options.images.collect(content_locator, progress)` on each page before navigating away. Append the returned blocks in order with `blocks.extend(...)`. When illustrations are off, return the paragraphs alone.
- Call `progress(message)` between page operations to update Activity and honor stop requests. Raise `ValueError` for an unreadable entry.
- Set `Catalog.language` to a language tag when known. Otherwise NovelPull uses the catalog's HTML language, falling back to `und` (undetermined). This metadata is separate from the browser locale.

## Project layout

| Path | Contents |
| --- | --- |
| `novelpull/` | The application. `app.py` is the main window, `worker.py` runs the browser thread and `engine.py` runs the export. |
| `novelpull/scripts/` | Website scripts |
| `novelpull/ui/` | Qt widgets and the stylesheet |
| `tests/` | Offline tests |
| `docs/` | Screenshots for this README |

`exports/`, `metadata/` and `models/` are created in the project folder as you use the app. Git ignores them.

## Run the tests

From the project folder, run `python -m unittest -v` in the activated environment for offline tests covering the Qt controls, resizing, live preview, manual verification with a local form, script selection, pagination, English titles and reports, language metadata, stop and resume, embedded illustrations, library migration, cache upgrades, missing images and both export formats.
