"""AudioHub のエントリーポイント（PySide6 製 GUI）。
タブ：出力・セット・入力・ミキサー・EQ・自動化・設定。閉じるボタンでトレイに常駐する（設定で変更可）。"""
import os
import sys

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
                               QPushButton, QSystemTrayIcon, QTabWidget, QVBoxLayout, QWidget)

import linux_setup as ls
from audio_backend import create_backend
from audio_backend.base import BackendError
from automation import DeviceWatcher, rules_for_events
from config import Config, data_dir, resource_path
from db import Database
from hotkeys import HotkeyManager
from i18n import set_language, t
from routing import (RouteRegistry, RoutingError, activate_input_set, activate_set, apply_device_levels,
                     deactivate_input_set, relink_all, restore_session)
from single_instance import notify_running_instance, start_server
from tray import Tray
from ui.automation_tab import AutomationTab
from ui.common import err_text
from ui.eq_tab import EqTab
from ui.input_tab import InputTab
from ui.mixer_tab import MixerTab
from ui.output_tab import OutputTab
from ui.sets_tab import SetsTab
from ui.settings_tab import SettingsTab
from ui.setup_dialog import SetupDialog
from ui.theme import apply_theme


class MainWindow(QMainWindow):
    def __init__(self, config, config_path, db, backend):
        super().__init__()
        self.config = config
        self.config_path = config_path
        self.db = db
        self.backend = backend
        self.registry = RouteRegistry(backend)
        self.devices = []
        self.inputs = []
        self.device_levels = {}  # device_id -> (音量, バランス)
        self.quitting = False
        self.setWindowTitle("AudioHub")
        self.setWindowIcon(QIcon(resource_path("assets", "icon.png")))
        self.resize(920, 720)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        self._read_devices()
        self.tabs = QTabWidget()
        self.output_tab = OutputTab(self)
        self.sets_tab = SetsTab(self)
        self.input_tab = InputTab(self)
        self.mixer_tab = MixerTab(self)
        self.eq_tab = EqTab(self)
        self.automation_tab = AutomationTab(self)
        self.settings_tab = SettingsTab(self)
        for widget, key in ((self.output_tab, "tab_output"), (self.sets_tab, "tab_sets"),
                            (self.input_tab, "tab_input"), (self.mixer_tab, "tab_mixer"),
                            (self.eq_tab, "tab_eq"), (self.automation_tab, "tab_automation"),
                            (self.settings_tab, "tab_settings")):
            self.tabs.addTab(widget, t(key))
        layout.addWidget(self.tabs, 1)

        # 画面下のお知らせ（Linux で音声基盤が無い時）
        self.banner = QFrame()
        self.banner.setFrameShape(QFrame.Shape.StyledPanel)
        banner_row = QHBoxLayout(self.banner)
        self.banner_label = QLabel()
        self.banner_label.setWordWrap(True)
        setup_btn = QPushButton(t("setup_open"))
        setup_btn.clicked.connect(self.open_setup)
        banner_row.addWidget(self.banner_label, 1)
        banner_row.addWidget(setup_btn)
        layout.addWidget(self.banner)
        self.setCentralWidget(central)

        self.output_tab.reload()
        self.sets_tab.reload_devices()
        self.reload_tabs()
        self.update_banner()

        self.tray = Tray(self)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()
        self.watcher = DeviceWatcher()
        self.poll_timer = QTimer(self)
        self.poll_timer.timeout.connect(self._poll)
        self.poll_timer.start(3000)
        self.hotkeys = HotkeyManager()
        self.hotkeys.triggered.connect(self._on_hotkey)
        self.restart_hotkeys()

    # ---------- 表示・終了 ----------
    def show_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def quit_app(self):
        self.quitting = True
        self.save_config()
        self.close()
        QApplication.quit()

    def closeEvent(self, event):
        if self.config.close_to_tray and not self.quitting and QSystemTrayIcon.isSystemTrayAvailable():
            event.ignore()
            self.hide()
            return
        self.save_config()
        event.accept()

    def save_config(self):
        self.config.save(self.config_path)

    def notify(self, text: str):
        self.statusBar().showMessage(text, 6000)

    def _report_problems(self, problems):
        if problems:
            self.notify(t("restore_problems", msg="; ".join(problems)))

    # ---------- デバイス ----------
    def _read_devices(self):
        try:
            self.devices = self.backend.list_outputs()
        except Exception as e:  # 音声機器の状態に依存するため、落とさずに理由を表示する
            self.devices = []
            self.notify(str(e))
        try:
            self.inputs = self.backend.list_inputs()
        except Exception:
            self.inputs = []
        for d in self.devices:
            self.db.upsert_device(d.device_id, self.backend.name, d.connection_type, "output")
        for d in self.inputs:
            self.db.upsert_device(d.device_id, self.backend.name, d.connection_type, "input")

    def refresh_devices(self):
        self._read_devices()
        self.output_tab.reload()
        self.sets_tab.reload_devices()
        self.input_tab.reload()

    def reload_tabs(self):
        for tab in (self.sets_tab, self.input_tab, self.mixer_tab, self.eq_tab, self.automation_tab):
            tab.reload()

    def _try(self, fn, *args, refresh=True) -> bool:
        try:
            fn(*args)
        except (BackendError, RoutingError, ValueError) as e:
            QMessageBox.warning(self, "AudioHub", err_text(e))
            return False
        if refresh:
            QTimer.singleShot(0, self.refresh_devices)
        return True

    def set_device_levels(self, device_id, volume=None, balance=None):
        default = next(((d.volume, d.balance) for d in self.devices if d.device_id == device_id), (1.0, 0.0))
        cur_volume, cur_balance = self.device_levels.get(device_id, default)
        v = cur_volume if volume is None else volume
        b = cur_balance if balance is None else balance
        self.device_levels[device_id] = (v, b)
        self._try(apply_device_levels, self.backend, device_id, v, b, refresh=False)

    def set_device_mute(self, device_id, muted):
        self._try(self.backend.set_mute, device_id, muted, refresh=False)

    def set_default_device(self, device_id):
        self._try(self.backend.set_default, device_id)

    def set_alias(self, device_id, text):
        self._try(self.db.set_device_alias, device_id, text)

    # ---------- セット ----------
    def apply_set_id(self, set_id):
        try:
            activate_set(self.db, self.backend, self.registry, set_id)
        except (RoutingError, BackendError) as e:
            QMessageBox.warning(self, "AudioHub", err_text(e))
            return
        self.notify(t("active_set", name=self.db.get_set(set_id)["name"]))
        self.sets_tab.reload()
        QTimer.singleShot(0, self.refresh_devices)

    def apply_input_set_id(self, set_id) -> bool:
        data = self.db.get_input_set(set_id)
        if data and data["dsp_enabled"]:
            if QMessageBox.question(self, "AudioHub", t("confirm_restart_pipewire")) != QMessageBox.StandardButton.Yes:
                return False
        try:
            result = activate_input_set(self.db, self.backend, self.registry, set_id)
        except (RoutingError, BackendError) as e:
            QMessageBox.warning(self, "AudioHub", err_text(e))
            return False
        if result["restarted"]:
            # 再起動で消えた他の接続を張り直す
            self._report_problems(relink_all(self.db, self.backend, self.registry, exclude=set_id))
        self.notify(t("input_applied"))
        self.input_tab.reload()
        return True

    def deactivate_input_set_id(self, set_id, quiet=False):
        try:
            deactivate_input_set(self.db, self.backend, self.registry, set_id)
        except BackendError as e:
            self.notify(str(e))
        if not quiet:
            self.notify(t("input_stopped"))
            self.input_tab.reload()

    def restore_session(self):
        self._report_problems(restore_session(self.db, self.backend, self.registry))
        self.refresh_devices()
        self.reload_tabs()

    # ---------- 音声基盤（Linux のセットアップ） ----------
    def update_banner(self):
        show = sys.platform.startswith("linux") and not ls.audio_stack_ready()
        self.banner.setVisible(show)
        self.banner_label.setText(t("setup_needed"))

    def open_setup(self):
        if not sys.platform.startswith("linux"):
            return
        dialog = SetupDialog(self, ls.detect_family(), ls.detect_running_server())
        dialog.installed.connect(self.reload_backend)
        dialog.exec()

    def reload_backend(self):
        """導入の後に、音声バックエンドを作り直す。"""
        self.backend = create_backend()
        self.registry = RouteRegistry(self.backend)
        self.refresh_devices()
        self.reload_tabs()
        self.update_banner()

    # ---------- ホットキー・自動切替 ----------
    def restart_hotkeys(self):
        if not HotkeyManager.available():
            return
        try:
            self.hotkeys.start(self.config.hotkeys)
        except Exception as e:
            self.notify(str(e))

    def _on_hotkey(self, action, arg):
        if action == "apply_set":
            self.apply_set_id(int(arg))
        elif action == "mute_input":
            self._try(self.backend.toggle_default_input_mute, refresh=False)
        elif action == "mute_output":
            self._try(self.backend.toggle_default_output_mute, refresh=False)

    def _poll(self):
        try:
            ids = [d.device_id for d in self.backend.list_outputs()]
            ids += [d.device_id for d in self.backend.list_inputs()]
        except Exception:
            return
        events = self.watcher.update(ids)
        if not events:
            return
        self.refresh_devices()
        for rule in rules_for_events(self.db.list_rules(), events):
            if rule["target_kind"] == "output":
                self.apply_set_id(rule["target_set_id"])
                continue
            data = self.db.get_input_set(rule["target_set_id"])
            if data is None:
                continue
            if data["dsp_enabled"]:
                self.notify(t("auto_skip_dsp"))  # 処理付きは再起動を伴うので、自動では行わない
                continue
            self.apply_input_set_id(rule["target_set_id"])


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("AudioHub")
    app.setWindowIcon(QIcon(resource_path("assets", "icon.png")))
    app.setQuitOnLastWindowClosed(False)  # トレイ常駐のため、ウィンドウを閉じても終了しない

    if notify_running_instance():
        return 0

    data = data_dir()
    config_path = os.path.join(data, "config.json")
    config = Config.load(config_path)
    set_language(config.language)
    apply_theme(app, config.theme)
    db = Database(os.path.join(data, "audiohub.db"))
    backend = create_backend()

    win = MainWindow(config, config_path, db, backend)
    server = start_server(win.show_window)
    win.show()
    if config.restore_on_start:
        win.restore_session()
    code = app.exec()
    win.hotkeys.stop()
    server.close()
    db.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
