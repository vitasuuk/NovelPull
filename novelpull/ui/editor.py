"""Script picker and export settings. Input drafts stay with their script."""

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QScrollArea, QStyle, QStyledItemDelegate,
    QVBoxLayout, QWidget,
)

from novelpull.ui.icons import icon


def label(text, role="fieldLabel"):
    widget = QLabel(text)
    widget.setTextFormat(Qt.PlainText)
    widget.setObjectName(role)
    return widget


def button(text, symbol="", role="", color="#d9dde3"):
    widget = QPushButton(text)
    widget.setObjectName(role)
    widget.setCursor(Qt.PointingHandCursor)
    if symbol:
        widget.setIcon(icon(symbol, color))
        widget.setIconSize(QSize(18, 18))
    return widget


class ScriptRow(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(1, self.parent().row_height)

    def paint(self, painter, option, index):
        selected = option.state & QStyle.State_Selected
        rect = option.rect
        reader = self.parent().readers[index.row()]
        painter.save()
        if selected or option.state & QStyle.State_MouseOver:
            painter.setBrush(QColor("#273f3b" if selected else "#292c31"))
            painter.setPen(Qt.NoPen)
            painter.drawRoundedRect(rect.adjusted(0, 1, 0, -1), 4, 4)
        painter.setPen(QColor("#edf1f3"))
        size = option.fontMetrics.height()
        middle = rect.center().y() - size // 2
        symbol = "scripts" if getattr(reader, "fields", None) else "globe"
        color = "#82e3c8" if selected else "#abb4bf"
        icon(symbol, color).paint(painter, QRect(12, middle, size, size))
        if selected:
            icon("check", color).paint(painter, QRect(rect.right() - 12 - size, middle, size, size))

        text = rect.adjusted(24 + size, 0, -24 - size, 0)
        metrics = option.fontMetrics
        name = metrics.elidedText(reader.name, Qt.ElideRight, text.width())
        painter.drawText(text, Qt.AlignVCenter | Qt.AlignLeft, name)
        description = getattr(reader, "description", "")
        if text.width() >= metrics.horizontalAdvance(name + description) + 14:
            painter.setPen(QColor("#b5c2c7"))
            painter.drawText(text, Qt.AlignVCenter | Qt.AlignRight, description)
        painter.restore()


class ExportEditor(QWidget):
    export_requested = Signal()
    exports_requested = Signal()
    scripts_requested = Signal()

    def __init__(self, readers):
        super().__init__()
        self.running = False
        self.drafts = {}
        self.reader = None
        self.options = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Only the form scrolls. The export/stop button stays reachable.
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        root.addWidget(self.scroll, 1)
        form = QWidget()
        self.form = QVBoxLayout(form)
        self.form.setSpacing(7)
        self.scroll.setWidget(form)

        self.script_folder = button("Scripts folder", "folder", "link")
        self.script_folder.setToolTip("Place trusted Python scripts here, then restart NovelPull")
        self.script_folder.clicked.connect(self.scripts_requested)
        self.form.addLayout(self.heading("Website script", self.script_folder))
        self.scripts = QListWidget()
        self.scripts.readers = list(readers.values())
        self.scripts.row_height = 44
        self.scripts.setAccessibleName("Website script")
        self.scripts.setUniformItemSizes(True)
        self.scripts.setItemDelegate(ScriptRow(self.scripts))
        self.scripts.setMouseTracking(True)
        self.scripts.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for reader in self.scripts.readers:
            item = QListWidgetItem(reader.name, self.scripts)
            item.setToolTip(getattr(reader, "description", reader.name))
        self.form.addWidget(self.scripts)

        self.example = button("Use example", role="link")
        self.example.hide()
        self.example.clicked.connect(self.use_example)
        self.form.addSpacing(7)
        self.form.addLayout(self.heading("Book or catalog URL", self.example))
        self.url = QLineEdit()
        self.url.setAccessibleName("Book or catalog URL")
        self.url.setPlaceholderText("Paste a book link")
        self.url.setClearButtonEnabled(True)
        self.url.textChanged.connect(self.validate)
        self.form.addWidget(self.url)
        self.fields = QVBoxLayout()
        self.form.addLayout(self.fields)

        self.form.addSpacing(10)
        self.form.addWidget(label("File format"))
        self.formats = QButtonGroup(self)
        row = QHBoxLayout()
        for fmt, symbol, tip in (("EPUB", "book", "Resizable text for e-readers"),
                                 ("PDF", "pdf", "Fixed page layout")):
            choice = button(fmt, symbol)
            choice.setCheckable(True)
            choice.setToolTip(tip)
            self.formats.addButton(choice)
            row.addWidget(choice, 1)
        self.formats.buttons()[0].setChecked(True)
        self.formats.buttonClicked.connect(self.validate)
        self.form.addLayout(row)
        self.illustrations = QCheckBox("Include illustrations")
        self.illustrations.setChecked(True)
        self.illustrations.setToolTip(
            "Embed chapter images for offline reading. Older text-only chapters are checked again."
        )
        self.form.addWidget(self.illustrations)
        self.hint = label("Saved chapters are reused automatically.", "hint")
        self.hint.setWordWrap(True)
        self.form.addWidget(self.hint)
        self.form.addStretch(1)

        self.actions = QHBoxLayout()
        self.actions.setSpacing(10)
        self.exports = button("Exports", "folder")
        self.exports.setToolTip("Open the library of exported EPUB and PDF files")
        self.exports.clicked.connect(self.exports_requested)
        self.submit = button("Export EPUB", "export", "export", "#112820")
        self.submit.setToolTip("Start or resume the export (Ctrl+Enter)")
        self.submit.clicked.connect(self.export_requested)
        self.actions.addWidget(self.exports, 2)
        self.actions.addWidget(self.submit, 3)
        root.addLayout(self.actions)

        self.scripts.currentRowChanged.connect(self.select)
        self.scripts.setCurrentRow(0)
        self.validate()

    @staticmethod
    def heading(title, action):
        row = QHBoxLayout()
        row.addWidget(label(title))
        row.addStretch()
        row.addWidget(action)
        return row

    def use_example(self):
        self.url.setText(self.reader.example_url)
        self.url.setFocus()
        self.url.selectAll()

    def values(self):
        return {key: box.text().strip() for key, box in self.options.items()}

    def select(self, row):
        if self.reader:
            self.drafts[self.reader.name] = self.url.text(), self.values()
        while self.fields.count():
            widget = self.fields.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        self.options.clear()
        if row < 0:
            self.reader = None
            self.validate()
            return
        self.reader = self.scripts.readers[row]
        self.example.setVisible(bool(getattr(self.reader, "example_url", "")))
        url, options = self.drafts.get(self.reader.name, ("", {}))
        self.url.setText(url)
        self.url.setCursorPosition(0)
        for field in getattr(self.reader, "fields", []):
            title = field["label"] + (" (optional)" if field.get("optional") else "")
            caption = label(title)
            caption.setWordWrap(True)
            self.fields.addWidget(caption)
            box = QLineEdit(options.get(field["key"], ""))
            box.setAccessibleName(title)
            box.setPlaceholderText(field.get("placeholder", ""))
            box.textChanged.connect(self.validate)
            self.options[field["key"]] = box
            self.fields.addWidget(box)
        self.hint.setText(getattr(self.reader, "hint", "Saved chapters are reused automatically."))
        self.scroll.verticalScrollBar().setValue(0)
        self.validate()

    def validate(self):
        if self.running:
            return
        self.submit.setText("Export " + self.formats.checkedButton().text())
        valid = bool(self.reader and self.url.text().strip())
        for field in getattr(self.reader, "fields", []):
            box = self.options.get(field["key"])
            if not field.get("optional") and (box is None or not box.text().strip()):
                valid = False
        self.submit.setEnabled(valid)

    def set_running(self, running):
        self.running = running
        for control in (self.scripts, self.example, self.url, self.illustrations,
                        *self.options.values(), *self.formats.buttons()):
            control.setEnabled(not running)
        self.submit.setEnabled(True)
        self.submit.setObjectName("cancel" if running else "export")
        self.submit.style().unpolish(self.submit)
        self.submit.style().polish(self.submit)
        if running:
            self.submit.setText("Stop and save")
            self.submit.setIcon(icon("stop", "#ffb4a7"))
            self.submit.setToolTip("Finish the current operation and save completed chapters")
        else:
            self.submit.setIcon(icon("export", "#112820"))
            self.submit.setToolTip("Start or resume the export (Ctrl+Enter)")
            self.validate()

    def set_density(self, size):
        pad = int(size * 1.45)
        self.form.setContentsMargins(pad, size, pad, size)
        self.actions.setContentsMargins(pad, 10, pad, pad)
        self.scripts.row_height = size * 3
        self.scripts.setMinimumHeight(min(2, max(1, self.scripts.count())) * size * 3 + 8)
        self.scripts.setMaximumHeight(max(2, min(5, self.scripts.count())) * size * 3 + 8)
        self.scripts.doItemsLayout()
        for action in (self.exports, self.submit, *self.formats.buttons()):
            action.setMinimumHeight(round(size * 2.8))
