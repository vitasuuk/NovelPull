"""Live page, manual site verification, chapter states and activity log."""

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFontDatabase, QImage, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView, QHeaderView, QHBoxLayout, QPlainTextEdit, QProgressBar,
    QSizePolicy, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from novelpull.ui.editor import button, label
from novelpull.ui.icons import icon


class PageView(QWidget):
    def __init__(self):
        super().__init__()
        self.image = QImage()
        self.controls = None
        self.placeholder = "Start an export to follow the reader here."
        self.setAccessibleName("Live reader preview")

    def set_controls(self, controls):
        self.controls = controls
        self.setFocusPolicy(Qt.ClickFocus if controls is not None else Qt.NoFocus)
        self.setCursor(Qt.PointingHandCursor if controls is not None else Qt.ArrowCursor)
        if controls is None:
            self.clearFocus()

    def image_rect(self):
        target = self.rect()
        target.setSize(self.image.size().scaled(self.size(), Qt.KeepAspectRatio))
        target.moveCenter(self.rect().center())
        return target

    def mousePressEvent(self, event):
        if self.controls is None or self.image.isNull() or event.button() != Qt.LeftButton:
            return super().mousePressEvent(event)
        target = self.image_rect()
        point = event.position()
        if target.contains(point.toPoint()):
            self.setFocus(Qt.MouseFocusReason)
            self.controls.put(("click", ((point.x() - target.x()) / target.width(),
                                         (point.y() - target.y()) / target.height())))

    def keyPressEvent(self, event):
        if self.controls is None:
            return super().keyPressEvent(event)
        keys = {Qt.Key_Return: "Enter", Qt.Key_Enter: "Enter", Qt.Key_Backspace: "Backspace",
                Qt.Key_Delete: "Delete", Qt.Key_Left: "ArrowLeft", Qt.Key_Right: "ArrowRight",
                Qt.Key_Home: "Home", Qt.Key_End: "End"}
        if event.key() in keys:
            self.controls.put(("key", keys[event.key()]))
        elif event.text() and event.text().isprintable():
            self.controls.put(("text", event.text()))
        else:
            super().keyPressEvent(event)

    def wheelEvent(self, event):
        if self.controls is not None:
            self.controls.put(("scroll", -event.angleDelta().y()))
        else:
            super().wheelEvent(event)

    def receive(self, data):
        image = QImage.fromData(data)
        if not image.isNull():
            self.image = image
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#121416"))
        if self.image.isNull():
            painter.setPen(QColor("#b4bbc4"))
            painter.drawText(self.rect().adjusted(14, 8, -14, -8),
                             Qt.AlignCenter | Qt.TextWordWrap, self.placeholder)
        else:
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            painter.drawImage(self.image_rect(), self.image)
        painter.end()


class WorkPane(QWidget):
    folder_requested = Signal(Path)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(230, 150)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setDrawBase(False)
        layout.addWidget(self.tabs, 1)

        self.page = PageView()
        self.chapters = QTreeWidget()
        self.chapters.setRootIsDecorated(False)
        self.chapters.setUniformRowHeights(True)
        self.chapters.setAlternatingRowColors(True)
        self.chapters.setHeaderLabels(["#", "Chapter", "State"])
        self.chapters.setSelectionMode(QAbstractItemView.SingleSelection)
        header = self.chapters.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.resizeSection(0, 55)
        header.resizeSection(2, 104)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        self.log.setMinimumHeight(72)
        self.log.setMaximumBlockCount(1000)
        self.log.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.tabs.addTab(self.page, icon("live"), "Live page")
        self.tabs.addTab(self.chapters, icon("list"), "Chapters")
        self.tabs.addTab(self.log, icon("log"), "Log")
        self.log_title = label("Activity log")
        self.log_title.setParent(self)
        self.log_title.hide()
        self.docked = False

        self.prompt = label("", "warning")
        self.prompt.setWordWrap(True)
        self.prompt.setContentsMargins(16, 6, 16, 14)
        self.prompt.hide()
        layout.addWidget(self.prompt)

        self.summary = QWidget()
        footer = QVBoxLayout(self.summary)
        footer.setContentsMargins(16, 6, 16, 14)
        row = QHBoxLayout()
        self.title = label("Work view")
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.count = label("", "hint")
        self.reports = button("Reports", "log", "link")
        self.reports.clicked.connect(lambda: self.folder_requested.emit(self.report_path.parent))
        self.reports.hide()
        self.location = button("Book exports", "folder", "link")
        self.location.clicked.connect(lambda: self.folder_requested.emit(self.path.parent))
        self.location.hide()
        row.addWidget(self.title, 1)
        row.addWidget(self.count)
        row.addWidget(self.reports)
        row.addWidget(self.location)
        footer.addLayout(row)

        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(5)
        self.bar.setRange(0, 1)
        self.bar.setValue(0)
        footer.addWidget(self.bar)
        self.detail = label("No active export", "hint")
        self.detail.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        footer.addWidget(self.detail)
        layout.addWidget(self.summary)

    def set_verification(self, controls):
        active = controls is not None
        self.page.set_controls(controls)
        self.prompt.setVisible(active)
        self.summary.setVisible(not active)
        if active:
            self.tabs.setCurrentWidget(self.page)

    def dock_log(self, editor, dock):
        if dock == self.docked:
            return
        self.docked = dock
        if dock:
            self.tabs.removeTab(self.tabs.indexOf(self.log))
            form = editor.form
            form.insertWidget(form.count() - 1, self.log_title)
            form.insertWidget(form.count() - 1, self.log, 100)
            self.log_title.show()
            self.log.show()
        else:
            self.log_title.hide()
            editor.form.removeWidget(self.log_title)
            editor.form.removeWidget(self.log)
            self.tabs.addTab(self.log, icon("log"), "Log")

    def begin(self, script):
        self.page.image = QImage()
        self.page.placeholder = "Opening the reader…"
        self.page.update()
        self.chapters.clear()
        self.log.clear()
        self.tabs.setCurrentIndex(0)
        self.tabs.setTabText(0, "Live page")
        self.title.setText(script)
        self.title.setToolTip(script)
        self.reports.hide()
        self.location.hide()
        self.count.clear()
        self.bar.setRange(0, 0)
        self.record({"message": "Starting export…"})

    def record(self, data):
        message = data["message"]
        stage = data.get("stage")
        state = data.get("state")
        if stage in ("verification", "popup"):
            self.prompt.setText(data["instruction"])
        if self.page.controls is not None or stage in ("verification", "popup"):
            self.set_verification(data.get("controls"))
        self.log.appendPlainText(datetime.now().strftime("%H:%M:%S  ") + message)
        self.detail.setText(message.splitlines()[0] if message else "")
        self.detail.setToolTip(message)
        if "entries" in data:
            self.title.setText(data["title"])
            self.title.setToolTip(data["title"])
            for i, name in enumerate(data["entries"], 1):
                item = QTreeWidgetItem(self.chapters, [str(i), name, "Pending"])
                item.setToolTip(1, name)
                item.setForeground(2, QColor("#a4acb5"))
            self.bar.setRange(0, data["total"])
            self.bar.setValue(0)
        if "current" in data:
            index, total = data["current"], data["total"]
            self.count.setText(f"{index} / {total}")
            item = self.chapters.topLevelItem(index - 1)
            if item is not None:
                item.setText(2, stage.title())
                colors = {"reading": "#95c6ff", "skipped": "#ffc888",
                          "interrupted": "#ffc888", "partial": "#ffc888"}
                color = colors.get(stage, "#86e4cb")
                item.setForeground(2, QColor(color))
                item.setToolTip(2, message)
                if stage in ("reading", "interrupted"):
                    self.chapters.scrollToItem(item)
                else:
                    self.bar.setValue(index)
        if stage == "no_preview":
            self.page.placeholder = "Live preview unavailable. See Chapters or Log."
            self.tabs.setCurrentWidget(self.chapters if self.docked else self.log)
        if state:
            if self.page.image.isNull():
                self.page.placeholder = "No page captured for this export."
            if self.bar.maximum() == 0:
                self.bar.setRange(0, 1)
                self.bar.setValue(0)
            if data.get("report"):
                self.report_path = Path(data["report"])
                self.reports.setToolTip(f"Open the reports folder for {self.report_path.name}")
                self.reports.show()
                self.count.clear()
            if data.get("path"):
                self.path = Path(data["path"])
                self.location.show()
                self.count.clear()
                self.location.setToolTip(str(self.path))
                self.log.appendPlainText(str(self.path))
            if state == "error":
                self.tabs.setCurrentWidget(self.chapters if self.docked else self.log)
            elif self.tabs.currentIndex() == 0:
                self.tabs.setCurrentIndex(1)
            self.tabs.setTabText(0, "Last page")
