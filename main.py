"""AudioHub のエントリーポイント（PySide6 製 GUI）。
タブ：出力・セット・入力・ミキサー・EQ・自動化・設定。閉じるボタンでトレイに常駐する（設定で変更可）。

画面のスレッドでは、音声機器への問い合わせ（pactl など）を直接行わない。
デバイスの監視は別スレッドで行い、重い処理（セットの適用・PipeWire の再起動）は run_busy で待つ。"""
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
from dsp_engine import OUT_EQ_SINK
from routing import (SET_SINK_NAME, RouteRegistry, RoutingError, activate_input_set, activate_set, apply_device_levels,
                     deactivate_input_set, input_needs_restart, input_stop_needs_restart, relink_all,
                     restore_session, set_needs_restart)
from single_instance import notify_running_instance, start_server
from tasks import Task, run_busy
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
import dataclasses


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
        self.aliases = {}
        self.busy = False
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
        self.sets_tab.reload()
        self.input_tab.reload()
        self.reload_tabs()
        self.update_banner()

        self.tray = Tray(self)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()
        self.watcher = DeviceWatcher()
        self._poll_task = None
        self._last_ids = None
        self.tabs.currentChanged.connect(self._tab_changed)
        self.poll_timer = QTimer(self)
        self.poll_timer.timeout.connect(self._poll_tick)
        self.poll_timer.start(2000)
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
        self.close()

    def closeEvent(self, event):
        tray_ok = QSystemTrayIcon.isSystemTrayAvailable()
        if self.config.close_to_tray and not self.quitting and tray_ok:
            event.ignore()
            self.hide()
            return
        self.save_config()
        event.accept()
        QApplication.quit()  # トレイに残さない時は、ここで必ず終了する（残ると多重起動防止も外れない）

    def save_config(self):
        self.config.save(self.config_path)

    def notify(self, text: str):
        self.statusBar().showMessage(text, 6000)

    def _confirm(self, text: str) -> bool:
        return QMessageBox.question(self, "AudioHub", text) == QMessageBox.StandardButton.Yes

    def _report(self, problems):
        if problems:
            self.notify(t("restore_problems", msg="; ".join(err_text(p) for p in problems)))

    def busy_call(self, text, fn, *args):
        """時間のかかる処理を別スレッドで行い、終わるまで待つ（画面は描画を続ける）。"""
        self.busy = True
        try:
            return run_busy(self, text, fn, *args)
        finally:
            self.busy = False

    # ---------- デバイス ----------
    def display_name(self, device_id, fallback=None) -> str:
        return self.aliases.get(device_id) or fallback or device_id

    def _read_devices(self):
        try:
            self.devices = self.backend.list_outputs()
        except Exception as e:
            self.devices = []
            self.notify(str(e))
        try:
            self.inputs = self.backend.list_inputs()
        except Exception:
            self.inputs = []
        self._save_devices_to_db()

    def _save_devices_to_db(self):
        for d in self.devices:
            self.db.upsert_device(d.device_id, d.name, d.connection_type, "output")
        for d in self.inputs:
            self.db.upsert_device(d.device_id, d.name, d.connection_type, "input")
        self.aliases = self.db.device_aliases()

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
        """音量・バランスを設定する。画面の表示用の値も更新する（古いキャッシュは持たない）。"""
        current = next((d for d in self.devices if d.device_id == device_id), None)
        if current is None:
            return
        v = current.volume if volume is None else volume
        b = current.balance if balance is None else balance
        if self._try(apply_device_levels, self.backend, device_id, v, b, refresh=False):
            self.devices = [dataclasses.replace(d, volume=v, balance=b) if d.device_id == device_id else d
                            for d in self.devices]

    def set_device_mute(self, device_id, muted):
        self._try(self.backend.set_mute, device_id, muted, refresh=False)

    def set_default_device(self, device_id):
        self._try(self.backend.set_default, device_id)

    def set_alias(self, device_id, text):
        if self._try(self.db.set_device_alias, device_id, text):
            self.refresh_names()

    def refresh_names(self):
        """カスタム名を、すべてのタブの表示に反映する。"""
        self.aliases = self.db.device_aliases()
        self.output_tab.reload()
        self.sets_tab.reload_devices()
        self.input_tab.reload()
        self.automation_tab.reload()
        if self.tabs.currentWidget() is self.mixer_tab:
            self.mixer_tab.reload()

    def _tab_changed(self, index):
        """ミキサーを開いた時に、アプリの一覧を最新にする。"""
        if self.tabs.widget(index) is self.mixer_tab:
            self.mixer_tab.reload()

    def toggle_output_mute(self):
        self._try(self.backend.toggle_default_output_mute, refresh=False)

    def toggle_input_mute(self):
        self._try(self.backend.toggle_default_input_mute, refresh=False)

    # ---------- セット ----------
    def _after_restart(self, include_output=True):
        """PipeWire を再起動した後、接続を張り直す。出力セットを適用した直後は include_output=False
        （出力は適用の中で張り直し済み。二重に作らないため）。"""
        self._report(self.busy_call(t("applying"), lambda: relink_all(
            self.db, self.backend, self.registry, include_output=include_output)))

    def _busy_guard(self) -> bool:
        """別の処理の途中なら、操作を受け付けない（ホットキーやトレイからの再入を防ぐ）。"""
        if self.busy:
            self.notify(t("busy_wait"))
            return True
        return False

    def active_output_sink(self):
        """今の出力セットが実際に使っている出力の名前（EQ があれば EQ の入口）。無ければ None。"""
        set_id = self.db.active_set_id()
        data = self.db.get_set(set_id) if set_id is not None else None
        if not data or not data["members"]:
            return None
        if data["eq_preset_id"]:
            return OUT_EQ_SINK
        return SET_SINK_NAME if len(data["members"]) > 1 else data["members"][0]["device_id"]

    def apply_set_id(self, set_id, automated=False) -> bool:
        if self._busy_guard():
            return False
        try:
            if set_needs_restart(self.db, self.backend, set_id):
                if automated:
                    self.notify(t("auto_skip_restart"))
                    return False
                if not self._confirm(t("confirm_restart_pipewire")):
                    return False
            result = self.busy_call(t("applying"), activate_set, self.db, self.backend, self.registry, set_id, True)
        except (RoutingError, BackendError) as e:
            if not automated:
                QMessageBox.warning(self, "AudioHub", err_text(e))
            else:
                self.notify(err_text(e))
            return False
        if result["restarted"]:
            self._after_restart(include_output=False)  # 出力は適用の中で張り直し済み
        text = t("active_set", name=self.db.get_set(set_id)["name"])
        if not result.get("default_switched", True):
            text += "  " + t("set_default_unsupported")
        self.notify(text)
        self.sets_tab.reload()
        return True

    def apply_eq_to_active_set(self, preset_id) -> bool:
        """EQ はセットに属する。有効なセットの EQ を差し替えて、適用し直す。"""
        if self._busy_guard():
            return False
        set_id = self.db.active_set_id()
        if set_id is None:
            QMessageBox.information(self, "AudioHub", t("eq_need_set"))
            return False
        data = self.db.get_set(set_id)
        self.db.save_set(set_id, data["master_volume"], preset_id, data["members"])
        return self.apply_set_id(set_id)

    # ---------- 入力 ----------
    def apply_input_set_id(self, set_id, automated=False) -> bool:
        if self._busy_guard():
            return False
        try:
            if input_needs_restart(self.db, self.backend, set_id):
                if automated:
                    self.notify(t("auto_skip_dsp"))
                    return False
                if not self._confirm(t("confirm_restart_pipewire")):
                    return False
            result = self.busy_call(t("applying"), activate_input_set, self.db, self.backend, self.registry,
                                    set_id, True)
        except (RoutingError, BackendError) as e:
            if not automated:
                QMessageBox.warning(self, "AudioHub", err_text(e))
            return False
        if result["restarted"]:
            self._report(self.busy_call(t("applying"), lambda: relink_all(self.db, self.backend, self.registry,
                                                                          exclude=set_id)))
        self.notify(t("input_applied"))
        self.input_tab.reload()
        return True

    def deactivate_input_set_id(self, set_id, quiet=False) -> bool:
        """入力セットを止める。成功（または止める必要がない）なら True。確認で「いいえ」・失敗なら False。"""
        if self._busy_guard():
            return False
        try:
            if input_stop_needs_restart(self.backend, set_id) and not self._confirm(t("confirm_restart_pipewire")):
                return False
            result = self.busy_call(t("applying"), deactivate_input_set, self.db, self.backend, self.registry,
                                    set_id, True)
            if result["restarted"]:
                self._after_restart()
        except (RoutingError, BackendError) as e:
            QMessageBox.warning(self, "AudioHub", err_text(e))
            return False
        if not quiet:
            self.notify(t("input_stopped"))
        self.input_tab.reload()
        return True

    def restore_session(self):
        problems = self.busy_call(t("applying"), restore_session, self.db, self.backend, self.registry)
        self._report(problems)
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
        self.backend = create_backend()
        self.registry = RouteRegistry(self.backend)
        self.refresh_devices()
        self.reload_tabs()
        self.update_banner()
        self.settings_tab.update_backend_label()

    # ---------- ホットキー・自動切替・監視 ----------
    def restart_hotkeys(self):
        if not HotkeyManager.available():
            return
        try:
            invalid = self.hotkeys.start(self.config.hotkeys)
        except Exception as e:
            self.notify(str(e))
            return
        if invalid:
            self.notify(t("hotkey_invalid_saved", keys=", ".join(invalid)))

    def _on_hotkey(self, action, arg):
        if action == "apply_set":
            self.apply_set_id(int(arg))
        elif action == "mute_input":
            self.toggle_input_mute()
        elif action == "mute_output":
            self.toggle_output_mute()

    def _poll_tick(self):
        """デバイスの変化を、別スレッドで取りに行く。画面のスレッドは待たない。"""
        if self._poll_task is not None:
            if self._poll_task.isFinished():
                task, self._poll_task = self._poll_task, None
                if task.error is None:
                    self._on_devices_polled(task.value)
            return
        if self.busy:
            return
        self._poll_task = Task(self._fetch_devices)
        self._poll_task.start()

    def _fetch_devices(self):
        """別スレッドで実行する。機器の ID だけを軽く比べ、変わった時だけ一覧と音量を読む。"""
        ids = tuple(self.backend.device_ids())
        if ids == self._last_ids:
            return None
        return ids, self.backend.list_outputs(), self.backend.list_inputs()

    def _on_devices_polled(self, payload):
        if payload is None:
            return
        ids, outputs, inputs = payload
        self._last_ids = ids
        events = self.watcher.update(ids)
        if not events:
            return
        self.devices, self.inputs = outputs, inputs
        self._save_devices_to_db()
        self.output_tab.reload()
        self.notify(t("device_changed"))
        for rule in rules_for_events(self.db.list_rules(), events):
            if rule["target_kind"] == "output":
                self.apply_set_id(rule["target_set_id"], automated=True)
            else:
                self.apply_input_set_id(rule["target_set_id"], automated=True)


def main() -> int:
    if sys.platform == "win32":
        import comtypes
        comtypes.CoInitialize()  # 画面のスレッドでも COM を使えるように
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
    win.poll_timer.stop()
    if win._poll_task is not None:
        win._poll_task.wait(3000)  # 監視の途中で終わらないように待つ
    win.hotkeys.stop()
    server.close()
    db.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
