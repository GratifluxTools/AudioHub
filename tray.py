"""システムトレイ常駐。セットの切り替え（適用中はチェック表示）、ミュート切替、表示・終了。"""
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
        self.menu.aboutToShow.connect(self._rebuild)
        self.setContextMenu(self.menu)
        self.activated.connect(self._on_activated)

    def _rebuild(self):
        self.menu.clear()
        set_menu = self.menu.addMenu(t("tab_sets"))
        for s in self.window.db.list_sets():
            act = QAction(s["name"], set_menu)
            act.setCheckable(True)
            act.setChecked(bool(s["is_active"]))
            act.triggered.connect(lambda checked=False, sid=s["set_id"]: self.window.apply_set_id(sid))
            set_menu.addAction(act)
        self.menu.addSeparator()
        act_mute_out = QAction(t("act_mute_output"), self.menu)
        act_mute_out.triggered.connect(lambda: self.window.toggle_output_mute())
        act_mute_in = QAction(t("act_mute_input"), self.menu)
        act_mute_in.triggered.connect(lambda: self.window.toggle_input_mute())
        self.menu.addAction(act_mute_out)
        self.menu.addAction(act_mute_in)
        self.menu.addSeparator()
        act_show = QAction(t("show"), self.menu)
        act_show.triggered.connect(self.window.show_window)
        act_quit = QAction(t("quit"), self.menu)
        act_quit.triggered.connect(self.window.quit_app)
        self.menu.addAction(act_show)
        self.menu.addAction(act_quit)

    def _on_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.window.show_window()
