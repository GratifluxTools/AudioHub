"""システムトレイ常駐。右クリックからセットの切り替えと終了ができる。"""
import os

from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QApplication, QMenu, QStyle, QSystemTrayIcon

from config import resource_path
from i18n import t


class Tray(QSystemTrayIcon):
    def __init__(self, window, parent=None):
        super().__init__(parent)
        self.window = window
        icon_file = resource_path("assets", "icon.png")
        if os.path.exists(icon_file):
            self.setIcon(QIcon(icon_file))
        else:
            self.setIcon(QApplication.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon))
        self.setToolTip("AudioHub")

        self.menu = QMenu()
        self.set_menu = QMenu(t("tab_sets"))
        self.menu.aboutToShow.connect(self._rebuild_sets)
        self.menu.addMenu(self.set_menu)
        self.menu.addSeparator()
        act_show = QAction(t("show"), self.menu)
        act_show.triggered.connect(window.show_window)
        act_quit = QAction(t("quit"), self.menu)
        act_quit.triggered.connect(window.quit_app)
        self.menu.addAction(act_show)
        self.menu.addAction(act_quit)
        self.setContextMenu(self.menu)
        self.activated.connect(self._on_activated)

    def _rebuild_sets(self):
        self.set_menu.clear()
        for s in self.window.db.list_sets():
            act = QAction(s["name"], self.set_menu)
            act.triggered.connect(lambda checked=False, sid=s["set_id"]: self.window.apply_set_id(sid))
            self.set_menu.addAction(act)

    def _on_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.window.show_window()
