"""NovelPull desktop window and startup."""

import os
import shutil
import subprocess
import sys

from PySide6.QtCore import QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QFont, QShortcut
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QMessageBox, QSizePolicy, QSplitter, QSystemTrayIcon,
    QVBoxLayout, QWidget,
)

from novelpull.engine import PACKAGE, ROOT, discover_scripts
from novelpull.storage import migrate_library
from novelpull.ui.editor import ExportEditor, button, label
from novelpull.ui.frame import DesktopWindow
from novelpull.ui.work import WorkPane
from novelpull.worker import ExportJob


def application():
    if sys.platform.startswith("linux") and os.getenv("WAYLAND_DISPLAY"):
        os.environ.setdefault("QT_QPA_PLATFORM", "wayland;xcb")
    QApplication.setAttribute(Qt.AA_UseStyleSheetPropagationInWidgetStyles)
    app = QApplication(sys.argv)
    app.setApplicationName("NovelPull")
    app.setStyle("Fusion")
    app.setStyleSheet((PACKAGE / "ui" / "desktop.qss").read_text("utf8"))
    return app


class MainWindow(DesktopWindow):
    def __init__(self):
        super().__init__()
        self.job = None
        self.closing = False
        self.compact_size = None
        self.density = 0
        self.auto_open = False
        self.tray = None
        self.setMinimumSize(380, 410)
        readers, warnings = discover_scripts()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.titlebar)
        self.titlebar.help_requested.connect(self.show_help)

        self.split = QSplitter(Qt.Horizontal)
        self.split.setHandleWidth(4)
        self.split.setChildrenCollapsible(False)
        self.editor = ExportEditor(readers)
        self.editor.setMinimumWidth(330)
        self.editor.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.work = WorkPane()
        self.split.addWidget(self.editor)
        self.split.addWidget(self.work)
        self.split.setStretchFactor(0, 1)
        self.split.setStretchFactor(1, 1)
        self.split.splitterMoved.connect(self.fit_editor)
        self.editor.scripts.currentRowChanged.connect(self.fit_editor)
        self.work.hide()
        layout.addWidget(self.split, 1)

        footer = QWidget()
        footer.setObjectName("statusbar")
        footer.setAttribute(Qt.WA_StyledBackground)
        row = QHBoxLayout(footer)
        row.setContentsMargins(14, 4, 8, 4)
        self.status = label("Ready", "hint")
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.toggle = button("Work view", "panel", "toggle")
        self.toggle.setToolTip("Show or hide work view (F6)")
        self.toggle.setCheckable(True)
        self.toggle.toggled.connect(self.show_work)
        row.addWidget(self.status, 1)
        row.addWidget(self.toggle)
        layout.addWidget(footer)

        self.editor.export_requested.connect(self.start_or_stop)
        self.editor.exports_requested.connect(lambda: self.open_folder(ROOT / "exports"))
        self.editor.scripts_requested.connect(lambda: self.open_folder(PACKAGE / "scripts"))
        self.work.folder_requested.connect(self.open_folder)
        QShortcut("F1", self, self.show_help)
        QShortcut("F6", self, self.toggle.toggle)
        QShortcut("Ctrl+L", self, self.focus_url)
        QShortcut("Ctrl+Return", self, self.start_if_ready)
        QShortcut("Ctrl+Enter", self, self.start_if_ready)
        self.work.log.appendPlainText(f"Loaded {len(readers)} website scripts.")
        for warning in warnings:
            self.work.log.appendPlainText(warning)
        if not readers or warnings:
            self.status.setText("Check scripts in Work view → Log")
            self.work.tabs.setCurrentIndex(2)
        self.resize(510, 552)

    def focus_url(self):
        self.editor.url.setFocus()
        self.editor.url.selectAll()

    def show_help(self):
        QMessageBox.information(
            self, "NovelPull",
            "Select a website script, paste a book link and choose EPUB or PDF. "
            "Include illustrations embeds artwork in the book. Clear it for a text-only copy. "
            "Linked chapters takes CSS selectors for sites with a single list of links.\n\n"
            "Work view follows the page, chapter list and log. Drag the divider to resize. "
            "Stop and save keeps completed chapters for the next run.\n\n"
            "Exports opens all your EPUBs and PDFs. Book exports opens the current book's folder. "
            "Reports opens the issue logs for that book. Saved chapters, images and reports "
            "live separately under metadata.\n\n"
            "Bilinovel opens page URLs directly when available and clicks Next chapter "
            "or Next volume at chapter boundaries. When resuming, "
            "it may reopen a saved chapter to reach a missing one. "
            "It uses English names in filenames, reports and the chapter list. "
            "The book keeps its original text and headings.\n\n"
            "If a popup blocks the reader, you can close it in Live page when prompted. "
            "If Bilinovel asks for verification, click the field in Live page, type the code "
            "and click the site's blue button. The export resumes automatically.\n\n"
            "To add a reader, place its trusted Python module in Scripts folder and restart.\n\n"
            "Ctrl+L     Focus book URL\nCtrl+Enter     Start export\nF6     Toggle work view",
        )

    def open_folder(self, path):
        try:
            path.mkdir(parents=True, exist_ok=True)
            if sys.platform == "linux" and shutil.which("explorer.exe") and shutil.which("wslpath"):
                win_path = subprocess.check_output(["wslpath", "-w", str(path)], text=True).strip()
                subprocess.Popen(["explorer.exe", win_path])
                return
            if QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                return
        except (OSError, subprocess.SubprocessError):
            pass
        QApplication.clipboard().setText(str(path))
        QMessageBox.information(self, "Folder location", f"Copied the folder path to the clipboard.\n{path}")

    def show_work(self, visible):
        self.auto_open = False
        if visible:
            if not self.isMaximized() and self.width() < 760:
                self.compact_size = self.size()
                bounds = self.screen().availableGeometry()
                self.resize(min(bounds.width() - 30, max(960, self.width() * 2)),
                            min(bounds.height() - 60, max(self.height(), 710)))
            self.work.show()
            self.arrange()
        else:
            self.work.hide()
            if self.compact_size and not self.isMaximized():
                self.resize(self.compact_size)
            self.compact_size = None
        QTimer.singleShot(0, self.fit_editor)

    def arrange(self):
        horizontal = self.width() >= 760
        self.split.setOrientation(Qt.Horizontal if horizontal else Qt.Vertical)
        self.editor.setMinimumHeight(0 if horizontal else 150)
        self.split.setSizes([4300, 5700] if horizontal else [5200, 4800])

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.width() >= 960 and event.oldSize().width() < 960 and not self.toggle.isChecked() and not self.job:
            self.toggle.setChecked(True)
            self.auto_open = True
        elif self.auto_open and self.width() < 960:
            self.auto_open = False
            self.toggle.setChecked(False)
        if self.toggle.isChecked() and (self.width() >= 760) != (self.split.orientation() == Qt.Horizontal):
            self.arrange()
        self.fit_editor()

    def fit_editor(self):
        # Cap typography for a narrow control column even on a very tall monitor.
        target = min(15 + (self.height() - 550) / 95, self.editor.width() / 22)
        size = round(min(18, max(13, target)))
        if self.density != size:
            self.density = size
            font = QFont(QApplication.font())
            if sys.platform.startswith("linux"):
                font.setFamilies(["Ubuntu Sans", "DejaVu Sans"])
            font.setPixelSize(size)
            self.setFont(font)
            self.editor.set_density(size)
        # On tall windows the log can stay visible below the controls alongside the page.
        dock = self.editor.height() >= (980 if self.editor.options else 600)
        self.work.dock_log(self.editor, dock and self.toggle.isChecked())

    def start_if_ready(self):
        if not self.job and self.editor.submit.isEnabled():
            self.start_or_stop()

    def start_or_stop(self):
        if self.job:
            self.job.requestInterruption()
            self.editor.submit.setEnabled(False)
            self.editor.submit.setText("Stopping…")
            self.status.setText("Saving completed chapters…")
            return

        editor = self.editor
        self.toggle.setChecked(True)
        self.auto_open = False
        self.work.begin(editor.reader.name)
        editor.set_running(True)
        self.status.setText("Starting export…")
        self.status.setToolTip("")
        # Size the capture once. Later resizes scale the preview without changing the site layout.
        pane = self.work.page.size()
        viewport = QSize(max(1, pane.width()), max(1, pane.height()))
        viewport.scale(980, 980, Qt.KeepAspectRatio)
        self.job = ExportJob(
            editor.reader, editor.url.text().strip(), editor.formats.checkedButton().text(),
            editor.values(), {"width": max(540, viewport.width()), "height": max(420, viewport.height())},
            include_illustrations=editor.illustrations.isChecked(),
        )
        self.job.progress.connect(self.report)
        self.job.frame.connect(self.work.page.receive)
        self.job.finished.connect(self.finished)
        self.job.start()

    def _notification_icon(self):
        path = ROOT / "metadata" / "novelpull-icon.png"
        if not path.is_file():
            path.parent.mkdir(parents=True, exist_ok=True)
            self.windowIcon().pixmap(128, 128).save(str(path), "PNG")
        return path

    def notify_user(self, title, message):
        """Highlight the window and send a best-effort OS notification."""
        QApplication.alert(self)
        text = " ".join(message.splitlines()).strip()
        if QApplication.platformName() == "offscreen":
            return
        try:
            if sys.platform == "linux" and shutil.which("wslpath"):
                ps = shutil.which("powershell.exe")
                if ps:
                    safe_title = title.replace("'", "''")
                    safe_text = text.replace("'", "''")
                    win_icon = subprocess.check_output(
                        ["wslpath", "-w", str(self._notification_icon())], text=True
                    ).strip().replace("'", "''")
                    script = (
                        "$aumid = 'NovelPull';"
                        "$reg = \"HKCU:\\Software\\Classes\\AppUserModelId\\$aumid\";"
                        "$iconDir = Join-Path $env:LOCALAPPDATA 'NovelPull';"
                        "$icon = Join-Path $iconDir 'icon.png';"
                        "if (-not (Test-Path $icon)) {"
                        " New-Item -ItemType Directory -Path $iconDir -Force | Out-Null;"
                        f" Copy-Item -Path '{win_icon}' -Destination $icon -Force }};"
                        "if (-not (Test-Path $reg) -or (Get-ItemProperty -Path $reg -ErrorAction SilentlyContinue).DisplayName -ne 'NovelPull' -or -not (Get-ItemProperty -Path $reg -ErrorAction SilentlyContinue).IconUri) {"
                        " New-Item -Path $reg -Force | Out-Null;"
                        " Set-ItemProperty -Path $reg -Name 'DisplayName' -Value 'NovelPull';"
                        " Set-ItemProperty -Path $reg -Name 'IconUri' -Value $icon;"
                        " Set-ItemProperty -Path $reg -Name 'IconBackgroundColor' -Value 'FF10181C' };"
                        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
                        "$xml = [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]::new();"
                        "$xml.LoadXml('<toast><visual><binding template=\"ToastGeneric\"><text/><text/></binding></visual></toast>');"
                        "$t = $xml.GetElementsByTagName('text');"
                        f"$t.Item(0).AppendChild($xml.CreateTextNode('{safe_title}')) > $null;"
                        f"$t.Item(1).AppendChild($xml.CreateTextNode('{safe_text}')) > $null;"
                        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($aumid)"
                        ".Show([Windows.UI.Notifications.ToastNotification]::new($xml))"
                    )
                    subprocess.Popen(
                        [ps, "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", script],
                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    )
                    return
            notify_send = shutil.which("notify-send")
            if sys.platform.startswith("linux") and notify_send:
                subprocess.Popen(
                    [notify_send, "--app-name=NovelPull", title, text],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                return
            if QSystemTrayIcon.isSystemTrayAvailable():
                if self.tray is None:
                    self.tray = QSystemTrayIcon(self.windowIcon(), self)
                    self.tray.show()
                self.tray.showMessage(title, text)
                return
        except (OSError, subprocess.SubprocessError):
            pass
        QApplication.beep()

    def report(self, event):
        if event.get("stage") in ("verification", "popup"):
            self.toggle.setChecked(True)
            is_popup = event["stage"] == "popup"
            self.status.setText("Paused for a popup in Live page" if is_popup
                                else "Paused for verification in Live page")
            self.notify_user(
                "NovelPull — Action needed" if is_popup else "NovelPull — Verification needed",
                event["message"],
            )
            self.work.record(event)
            return
        self.work.record(event)
        state = event.get("state")
        if state:
            status = {"error": "Export failed", "complete": "Export complete",
                      "partial": "Partial export", "stopped": "Export stopped"}
            summary = event["message"].splitlines()[0]
            self.status.setText(status[state] + "  ·  " + summary)
            self.status.setToolTip(event["message"])
            if state in ("complete", "partial", "error"):
                self.notify_user(f"NovelPull — {status[state]}", summary)
        elif event.get("stage") == "writing":
            self.editor.submit.setEnabled(False)
            self.status.setText(event["message"])
        elif self.toggle.isChecked() and not self.job.isInterruptionRequested():
            self.status.setText(f"Exporting {self.job.fmt} with {self.job.script.name}…")
        elif not self.job.isInterruptionRequested():
            counter = f'{event["current"]}/{event["total"]}  ·  ' if "current" in event else ""
            self.status.setText(counter + event["message"])

    def finished(self):
        if self.work.page.controls is not None:
            self.work.set_verification(None)
        self.job.deleteLater()
        self.job = None
        self.editor.set_running(False)
        if self.closing:
            self.close()

    def closeEvent(self, event):
        if self.job:
            self.closing = True
            self.start_or_stop()
            event.ignore()
        else:
            event.accept()


def main():
    app = application()
    window = MainWindow()
    try:
        migrate_library(ROOT)
    except OSError as exc:
        window.status.setText("Could not move all previous books. See the log.")
        window.work.log.appendPlainText(f"Could not organize previous books. {exc}")
    window.show()
    return app.exec()
