"""テーマ（ライト・ダーク・OSに合わせる）。"""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette


def _dark_palette() -> QPalette:
    p = QPalette()
    colors = {
        QPalette.ColorRole.Window: QColor(37, 37, 40),
        QPalette.ColorRole.WindowText: QColor(230, 230, 235),
        QPalette.ColorRole.Base: QColor(27, 27, 30),
        QPalette.ColorRole.AlternateBase: QColor(37, 37, 40),
        QPalette.ColorRole.ToolTipBase: QColor(45, 45, 50),
        QPalette.ColorRole.ToolTipText: QColor(230, 230, 235),
        QPalette.ColorRole.Text: QColor(230, 230, 235),
        QPalette.ColorRole.Button: QColor(50, 50, 56),
        QPalette.ColorRole.ButtonText: QColor(230, 230, 235),
        QPalette.ColorRole.BrightText: QColor(255, 90, 90),
        QPalette.ColorRole.Link: QColor(56, 189, 248),
        QPalette.ColorRole.Highlight: QColor(109, 40, 217),
        QPalette.ColorRole.HighlightedText: QColor(255, 255, 255),
    }
    for role, color in colors.items():
        p.setColor(role, color)
    return p


def _system_is_dark(app) -> bool:
    try:
        return app.styleHints().colorScheme() == Qt.ColorScheme.Dark
    except AttributeError:
        return False


def apply_theme(app, mode: str) -> None:
    app.setStyle("Fusion")
    dark = mode == "dark" or (mode == "system" and _system_is_dark(app))
    app.setPalette(_dark_palette() if dark else app.style().standardPalette())
