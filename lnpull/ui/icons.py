"""Small, scalable desktop toolbar symbols."""

from functools import lru_cache

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer


SYMBOLS = {
    "logo": 'M3 4h6l3 3 3-3h6v15h-6l-3 2-3-2H3z M12 7v14',
    "minimize": "M4 12h16",
    "maximize": "M4 4h16v16H4z",
    "restore": "M4 8h12v12H4z M8 8V4h12v12h-4",
    "close": "M5 5l14 14M5 19 19 5",
    "folder": "M3 19V4h7l2 3h8v3 M3 19l3-9h16l-3 9z",
    "scripts": "M9 7l-6 5 6 5 M15 7l6 5-6 5 M14 3l-4 18",
    "globe": "M22 12A10 10 0 1 1 2 12 10 10 0 1 1 22 12 M2 12h20 M12 2Q3 12 12 22Q21 12 12 2",
    "book": "M5 4q0-2 3-2h11v16H8q-3 0-3 2V4 M5 20q0 2 3 2h11 M9 2v16",
    "pdf": "M5 2h9l5 5v15H5z M14 2v6h5M9 12h6M9 16h5",
    "export": "M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5",
    "stop": "M5 5h14v14H5z",
    "panel": "M2 4h20v16H2z M14 4v16",
    "live": "M2 4h20v13H2z M8 21h8M12 17v4",
    "check": "M4 12l5 5L20 6",
    "help": "M22 12A10 10 0 1 1 2 12 10 10 0 1 1 22 12 M9 9a3 3 0 1 1 4 3q-1 .5-1 2 M12 17v.1",
    "list": "M3 6h1m4 0h13M3 12h1m4 0h13M3 18h1m4 0h13",
    "log": "M4 6l6 6-6 6M13 18h7",
}


@lru_cache(maxsize=64)
def icon(name, color="#d9dde3"):
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">
        <path d="{SYMBOLS[name]}" stroke="{color}" fill="none"
         stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>
        </svg>'''
    image = QPixmap(64, 64)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    return QIcon(image)
