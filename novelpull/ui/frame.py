"""Client-side title bar with platform-managed window moves and edge resizing."""

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QToolButton, QWidget

from novelpull.ui.icons import icon


class TitleBar(QWidget):
    help_requested = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("titlebar")
        self.setAttribute(Qt.WA_StyledBackground)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 0, 0, 0)
        layout.setSpacing(0)
        mark = QLabel()
        mark.setPixmap(icon("logo", "#72dfc2").pixmap(21, 21))
        layout.addWidget(mark)
        layout.addSpacing(9)
        brand = QLabel("NovelPull")
        brand.setObjectName("brand")
        layout.addWidget(brand)
        layout.addStretch()
        self.button("help", "Quick guide (F1)", self.help_requested.emit)
        self.button("minimize", "Minimize", parent.showMinimized)
        self.maximize = self.button("maximize", "Maximize", self.toggle_size)
        self.button("close", "Close", parent.close)

    def button(self, name, label, callback):
        button = QToolButton()
        button.setObjectName(name)
        button.setIcon(icon(name))
        button.setIconSize(QSize(17, 17))
        button.setToolTip(label)
        button.setAccessibleName(label)
        button.clicked.connect(lambda: callback())
        self.layout().addWidget(button)
        return button

    def toggle_size(self):
        if self.window().isMaximized():
            self.window().showNormal()
        else:
            self.window().showMaximized()

    def update_state(self):
        action = "restore" if self.window().isMaximized() else "maximize"
        self.maximize.setIcon(icon(action))
        self.maximize.setToolTip(action.title())
        self.maximize.setAccessibleName(action.title())

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.toggle_size()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.window().windowHandle().startSystemMove()


class ResizeHandle(QWidget):
    """Thin transparent edges let the compositor do the actual resize."""

    def __init__(self, parent, edges):
        super().__init__(parent)
        self.edges = edges
        if edges in (Qt.TopEdge, Qt.BottomEdge):
            self.setCursor(Qt.SizeVerCursor)
        elif edges in (Qt.LeftEdge, Qt.RightEdge):
            self.setCursor(Qt.SizeHorCursor)
        elif edges in (Qt.LeftEdge | Qt.TopEdge, Qt.RightEdge | Qt.BottomEdge):
            self.setCursor(Qt.SizeFDiagCursor)
        else:
            self.setCursor(Qt.SizeBDiagCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.window().windowHandle().startSystemResize(self.edges)


class DesktopWindow(QWidget):
    def __init__(self):
        super().__init__(None, Qt.Window | Qt.FramelessWindowHint)
        self.setWindowTitle("NovelPull")
        self.setWindowIcon(icon("logo", "#72dfc2"))
        self.titlebar = TitleBar(self)
        self.handles = [
            ResizeHandle(self, edge) for edge in (
                Qt.LeftEdge, Qt.RightEdge, Qt.TopEdge, Qt.BottomEdge,
                Qt.LeftEdge | Qt.TopEdge, Qt.RightEdge | Qt.TopEdge,
                Qt.LeftEdge | Qt.BottomEdge, Qt.RightEdge | Qt.BottomEdge,
            )
        ]

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange:
            self.titlebar.update_state()
            for handle in self.handles:
                handle.setVisible(not self.isMaximized())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        w, h = self.width(), self.height()
        edge, corner = 5, 9
        rects = [
            (0, 0, edge, h), (w - edge, 0, edge, h),
            (0, 0, w, edge), (0, h - edge, w, edge),
            (0, 0, corner, corner), (w - corner, 0, corner, corner),
            (0, h - corner, corner, corner), (w - corner, h - corner, corner, corner),
        ]
        for handle, rect in zip(self.handles, rects):
            handle.setGeometry(*rect)
            handle.raise_()
