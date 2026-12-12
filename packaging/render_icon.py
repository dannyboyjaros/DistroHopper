#!/usr/bin/env python3
"""Render the SVG application icon to PNG for AppImage / PyInstaller."""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage, QPainter  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    source = ROOT / "distrohopper" / "assets" / "icon.svg"
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist" / "distrohopper.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    app = QGuiApplication(sys.argv[:1])
    renderer = QSvgRenderer(str(source))
    for size in (256, 512):
        image = QImage(size, size, QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        renderer.render(painter)
        painter.end()
        if size == 256:
            image.save(str(target))
        else:
            image.save(str(target.with_name("distrohopper-512.png")))
    app.quit()
    print(target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
