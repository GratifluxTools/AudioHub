"""AudioHub のエントリーポイント（PySide6 製 GUI）。

タブ構成: 出力 / セット / EQ / 設定。閉じるボタンでトレイに常駐する（設定で変更可）。
"""
import json
import os
import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog, QGridLayout, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
                               QMessageBox, QPushButton, QScrollArea, QSlider, QSpinBox, QTabWidget,
                               QVBoxLayout, QWidget)

import routing
from app_version import __version__
from audio_backend import create_backend
from audio_backend.base import BackendError, Unsupported
from config import Config, data_dir, resource_path
from db import Database
from dsp_engine import BAND_FREQS, auto_preamp, make_bands
from i18n import set_language, t
from routing import RoutingError, activate_set
from single_instance import notify_running_instance, start_server
from tray import Tray
from updater import check_latest


def err_text(exc) -> str:
    """例外を表示用の文言にする。理由コードは i18n の err_* に対応させる。"""
    key = f"err_{exc}"
    text = t(key)
    return str(exc) if text == key else text


def clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


class MainWindow(QMainWindow):
    def __init__(self, config, config_path, db, backend):
        super().__init__()
        self.config = config
        self.config_path = config_path
        self.db = db
        self.backend = backend
        self.devices = []
        self.quitting = False
        self.setWindowTitle("AudioHub")
        self.setWindowIcon(QIcon(resource_path("assets", "icon.png")))
        self.resize(820, 680)

        self.tabs = QTabWidget()
        self.output_tab = OutputTab(self)
        self.sets_tab = SetsTab(self)
        self.eq_tab = EqTab(self)
        self.settings_tab = SettingsTab(self)
        self.tabs.addTab(self.output_tab, t("tab_output"))
        self.tabs.addTab(self.sets_tab, t("tab_sets"))
        self.tabs.addTab(self.eq_tab, t("tab_eq"))
        self.tabs.addTab(self.settings_tab, t("tab_settings"))
        self.setCentralWidget(self.tabs)

        self.refresh_devices()
        self.sets_tab.reload()
        self.eq_tab.reload()

        self.tray = Tray(self)
        if QSystemTrayIcon_available():
            self.tray.show()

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
        if self.config.close_to_tray and not self.quitting and QSystemTrayIcon_available():
            event.ignore()
            self.hide()
            return
        self.save_config()
        event.accept()

    def save_config(self):
        self.config.save(self.config_path)

    def notify(self, text: str):
        self.statusBar().showMessage(text, 6000)

    # ---------- デバイス操作 ----------
    def refresh_devices(self):
        try:
            self.devices = self.backend.list_outputs()
        except Exception as e:  # 音声機器の状態に依存するため、落とさずに理由を表示する
            self.devices = []
            self.notify(str(e))
        for d in self.devices:
            self.db.upsert_device(d.device_id, self.backend.name, d.connection_type)
        self.output_tab.reload()
        self.sets_tab.reload_devices()

    def _try(self, fn, *args, refresh=True) -> bool:
        try:
            fn(*args)
        except (BackendError, RoutingError, ValueError) as e:
            QMessageBox.warning(self, "AudioHub", err_text(e))
            return False
        if refresh:
            QTimer.singleShot(0, self.refresh_devices)
        return True

    def set_device_volume(self, device_id, percent):
        self._try(self.backend.set_volume, device_id, percent / 100, refresh=False)

    def set_device_mute(self, device_id, muted):
        self._try(self.backend.set_mute, device_id, muted, refresh=False)

    def set_default_device(self, device_id):
        self._try(self.backend.set_default, device_id)

    def set_alias(self, device_id, text):
        self._try(self.db.set_device_alias, device_id, text)

    def apply_set_id(self, set_id):
        try:
            activate_set(self.db, self.backend, set_id)
        except (RoutingError, BackendError) as e:
            QMessageBox.warning(self, "AudioHub", err_text(e))
            return
        self.notify(t("active_set", name=self.db.get_set(set_id)["name"]))
        self.sets_tab.reload()
        QTimer.singleShot(0, self.refresh_devices)


def QSystemTrayIcon_available() -> bool:
    from PySide6.QtWidgets import QSystemTrayIcon
    return QSystemTrayIcon.isSystemTrayAvailable()


def scroll_wrap(widget: QWidget) -> QScrollArea:
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(widget)
    return scroll


def volume_slider(value_percent: int, on_change) -> QSlider:
    slider = QSlider(Qt.Orientation.Horizontal)
    slider.setRange(0, 100)
    slider.setValue(value_percent)
    slider.setTracking(False)  # ドラッグ中ではなく離した時だけ反映する
    slider.valueChanged.connect(on_change)
    return slider


class OutputTab(QWidget):
    def __init__(self, win: MainWindow):
        super().__init__()
        self.win = win
        root = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addStretch()
        btn = QPushButton(t("refresh"))
        btn.clicked.connect(win.refresh_devices)
        top.addWidget(btn)
        root.addLayout(top)
        self.list_host = QWidget()
        self.list_layout = QVBoxLayout(self.list_host)
        self.list_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        root.addWidget(scroll_wrap(self.list_host))

    def reload(self):
        clear_layout(self.list_layout)
        if not self.win.devices:
            self.list_layout.addWidget(QLabel(t("no_devices")))
            return
        aliases = self.win.db.device_aliases()
        for d in self.win.devices:
            self.list_layout.addWidget(self._row(d, aliases.get(d.device_id, "")))

    def _row(self, d, alias: str) -> QGroupBox:
        box = QGroupBox(alias or d.name)
        grid = QGridLayout(box)
        badge = f"  ·  {t('is_default')}" if d.is_default else ""
        grid.addWidget(QLabel(f"{d.name}  [{t('conn_' + d.connection_type)}]{badge}"), 0, 0, 1, 3)

        slider = volume_slider(round(d.volume * 100),
                               lambda v, did=d.device_id: self.win.set_device_volume(did, v))
        grid.addWidget(QLabel(t("volume")), 1, 0)
        grid.addWidget(slider, 1, 1)

        mute = QCheckBox(t("mute"))
        mute.setChecked(d.muted)
        mute.toggled.connect(lambda v, did=d.device_id: self.win.set_device_mute(did, v))
        grid.addWidget(mute, 1, 2)

        if not d.is_default:
            btn_default = QPushButton(t("set_default"))
            btn_default.clicked.connect(lambda _=False, did=d.device_id: self.win.set_default_device(did))
            grid.addWidget(btn_default, 2, 0)

        edit = QLineEdit(alias)
        edit.setPlaceholderText(t("alias"))
        btn_save = QPushButton(t("save"))
        btn_save.clicked.connect(lambda _=False, did=d.device_id, e=edit: self.win.set_alias(did, e.text()))
        grid.addWidget(edit, 2, 1)
        grid.addWidget(btn_save, 2, 2)
        return box


class SetsTab(QWidget):
    def __init__(self, win: MainWindow):
        super().__init__()
        self.win = win
        self.current_id = None
        self.member_rows = {}  # device_id -> (チェック, 音量, 遅延, ミュート)

        root = QHBoxLayout(self)
        left = QVBoxLayout()
        self.set_list = QListWidget()
        self.set_list.currentItemChanged.connect(self._on_select)
        self.new_edit = QLineEdit()
        self.new_edit.setPlaceholderText(t("set_name"))
        btn_new = QPushButton(t("create"))
        btn_new.clicked.connect(self._create)
        btn_del = QPushButton(t("delete"))
        btn_del.clicked.connect(self._delete)
        left.addWidget(self.set_list)
        left.addWidget(self.new_edit)
        left.addWidget(btn_new)
        left.addWidget(btn_del)

        right = QVBoxLayout()
        self.master = volume_slider(100, lambda _v: None)
        self.preset = QComboBox()
        self.members_host = QWidget()
        self.members_layout = QVBoxLayout(self.members_host)
        self.members_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        btn_save = QPushButton(t("save"))
        btn_save.clicked.connect(self._save)
        btn_apply = QPushButton(t("apply"))
        btn_apply.clicked.connect(self._apply)
        right.addWidget(QLabel(t("master")))
        right.addWidget(self.master)
        right.addWidget(QLabel(t("eq_preset")))
        right.addWidget(self.preset)
        right.addWidget(scroll_wrap(self.members_host), 1)
        buttons = QHBoxLayout()
        buttons.addWidget(btn_save)
        buttons.addWidget(btn_apply)
        right.addLayout(buttons)

        root.addLayout(left, 1)
        root.addLayout(right, 2)

    def reload(self):
        """セット一覧とプリセット一覧を読み直す。"""
        self.set_list.clear()
        for s in self.win.db.list_sets():
            label = s["name"] + ("  ✓" if s["is_active"] else "")
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, s["set_id"])
            self.set_list.addItem(item)
        self.preset.clear()
        self.preset.addItem(t("none"), None)
        for p in self.win.db.list_eq_presets():
            self.preset.addItem(p["name"], p["preset_id"])
        target_row = -1
        for i in range(self.set_list.count()):
            if self.set_list.item(i).data(Qt.ItemDataRole.UserRole) == self.current_id:
                target_row = i
        self.set_list.setCurrentRow(target_row)  # 変更時に _on_select が呼ばれる
        self.reload_devices()

    def reload_devices(self):
        """接続中のデバイスに合わせて、メンバーの行を作り直す。"""
        clear_layout(self.members_layout)
        self.member_rows = {}
        for d in self.win.devices:
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            chk = QCheckBox(d.name)
            vol = QSpinBox()
            vol.setRange(0, 100)
            vol.setSuffix(" %")
            delay = QSpinBox()
            delay.setRange(0, 2000)
            delay.setSuffix(" ms")
            mute = QCheckBox(t("mute"))
            h.addWidget(chk, 1)
            h.addWidget(vol)
            h.addWidget(delay)
            h.addWidget(mute)
            self.members_layout.addWidget(row)
            self.member_rows[d.device_id] = (chk, vol, delay, mute)
        self._load()

    def _on_select(self, current, _previous=None):
        self.current_id = current.data(Qt.ItemDataRole.UserRole) if current else None
        self._load()

    def _load(self):
        data = self.win.db.get_set(self.current_id) if self.current_id else None
        self.master.setValue(round(data["master_volume"] * 100) if data else 100)
        preset_index = self.preset.findData(data["eq_preset_id"]) if data and data["eq_preset_id"] else -1
        self.preset.setCurrentIndex(max(preset_index, 0))
        members = {m["device_id"]: m for m in data["members"]} if data else {}
        for device_id, (chk, vol, delay, mute) in self.member_rows.items():
            m = members.get(device_id)
            chk.setChecked(m is not None)
            vol.setValue(round(m["volume"] * 100) if m else 100)
            delay.setValue(int(m["delay_ms"]) if m else 0)
            mute.setChecked(bool(m["is_muted"]) if m else False)

    def _save(self):
        if not self.current_id:
            return
        members = []
        for device_id, (chk, vol, delay, mute) in self.member_rows.items():
            if chk.isChecked():
                members.append({"device_id": device_id, "volume": vol.value() / 100,
                                "is_muted": mute.isChecked(), "delay_ms": float(delay.value()), "balance": 0})
        try:
            routing.check_members(members, self.win.db.connection_types())
        except RoutingError as e:
            QMessageBox.warning(self, "AudioHub", err_text(e))
            return
        self.win.db.save_set(self.current_id, self.master.value() / 100, self.preset.currentData(), members)
        self.win.notify(t("saved"))

    def _apply(self):
        if self.current_id:
            self._save()
            self.win.apply_set_id(self.current_id)

    def _create(self):
        try:
            self.current_id = self.win.db.create_set(self.new_edit.text())
        except ValueError as e:
            QMessageBox.warning(self, "AudioHub", err_text(e))
            return
        self.new_edit.clear()
        self.reload()

    def _delete(self):
        if not self.current_id:
            return
        answer = QMessageBox.question(self, "AudioHub", t("confirm_delete_set"))
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.win.db.delete_set(self.current_id)
        self.current_id = None
        self.reload()


class EqTab(QWidget):
    def __init__(self, win: MainWindow):
        super().__init__()
        self.win = win
        self.sliders = []
        root = QVBoxLayout(self)

        top = QHBoxLayout()
        self.preset = QComboBox()
        self.preset.activated.connect(self._load_selected)
        top.addWidget(QLabel(t("eq_preset")))
        top.addWidget(self.preset, 1)
        root.addLayout(top)

        bands = QHBoxLayout()
        for f in BAND_FREQS:
            col = QVBoxLayout()
            value_label = QLabel("+0.0")
            value_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            slider = QSlider(Qt.Orientation.Vertical)
            slider.setRange(-120, 120)  # 0.1 dB 単位
            slider.setValue(0)
            slider.valueChanged.connect(lambda v, lab=value_label: lab.setText(f"{v / 10:+.1f}"))
            slider.valueChanged.connect(lambda _v: self._update_preamp())
            self.sliders.append(slider)
            freq_text = f"{f}" if f < 1000 else f"{f // 1000}k"
            col.addWidget(value_label)
            col.addWidget(slider, 1, Qt.AlignmentFlag.AlignHCenter)
            col.addWidget(QLabel(freq_text), 0, Qt.AlignmentFlag.AlignHCenter)
            bands.addLayout(col)
        root.addLayout(bands, 1)

        self.preamp_label = QLabel()
        root.addWidget(self.preamp_label)
        root.addWidget(QLabel(t("eq_note")))

        bottom = QHBoxLayout()
        btn_apply = QPushButton(t("apply"))
        btn_apply.clicked.connect(self._apply)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(t("eq_save_as"))
        btn_save = QPushButton(t("save"))
        btn_save.clicked.connect(self._save_preset)
        btn_del = QPushButton(t("eq_delete"))
        btn_del.clicked.connect(self._delete_preset)
        bottom.addWidget(btn_apply)
        bottom.addWidget(self.name_edit, 1)
        bottom.addWidget(btn_save)
        bottom.addWidget(btn_del)
        root.addLayout(bottom)

    def reload(self):
        self.preset.clear()
        for p in self.win.db.list_eq_presets():
            label = p["name"] if p["is_builtin"] else f"{p['name']} *"
            self.preset.addItem(label, p["preset_id"])
        if self.preset.count():
            self._load_selected(0)

    def _bands(self):
        return make_bands([s.value() / 10 for s in self.sliders])

    def _update_preamp(self):
        self.preamp_label.setText(f"{t('eq_preamp')}: {auto_preamp(self._bands()):+.1f} dB")

    def _load_selected(self, index: int):
        preset = self.win.db.get_eq_preset(self.preset.itemData(index))
        if preset is None:
            return
        for slider, band in zip(self.sliders, preset["bands"]):
            slider.setValue(round(band["gain"] * 10))
        self._update_preamp()

    def _apply(self):
        bands = self._bands()
        try:
            path = self.win.backend.apply_eq(bands, auto_preamp(bands))
        except Unsupported:
            QMessageBox.information(self, "AudioHub", t("eq_unsupported"))
            return
        except (BackendError, ValueError) as e:
            QMessageBox.warning(self, "AudioHub", err_text(e))
            return
        QMessageBox.information(self, "AudioHub", t("eq_applied", path=path))

    def _save_preset(self):
        bands = self._bands()
        try:
            self.win.db.save_eq_preset(self.name_edit.text(), bands, auto_preamp(bands))
        except ValueError as e:
            QMessageBox.warning(self, "AudioHub", err_text(e))
            return
        self.name_edit.clear()
        self.reload()
        self.win.sets_tab.reload()

    def _delete_preset(self):
        preset_id = self.preset.currentData()
        if preset_id is None:
            return
        if not self.win.db.delete_eq_preset(preset_id):
            QMessageBox.warning(self, "AudioHub", t("eq_builtin_delete"))
            return
        self.reload()
        self.win.sets_tab.reload()


class SettingsTab(QWidget):
    def __init__(self, win: MainWindow):
        super().__init__()
        self.win = win
        root = QVBoxLayout(self)

        root.addWidget(QLabel(t("language")))
        self.lang = QComboBox()
        self.lang.addItem("日本語", "ja")
        self.lang.addItem("English", "en")
        self.lang.setCurrentIndex(max(self.lang.findData(win.config.language), 0))
        self.lang.activated.connect(self._set_language)
        root.addWidget(self.lang)

        self.tray_check = QCheckBox(t("close_to_tray"))
        self.tray_check.setChecked(win.config.close_to_tray)
        self.tray_check.toggled.connect(self._set_tray)
        root.addWidget(self.tray_check)

        for label, fn in ((t("export"), self._export), (t("import"), self._import),
                          (t("check_update"), self._check_update)):
            btn = QPushButton(label)
            btn.clicked.connect(fn)
            root.addWidget(btn)

        root.addStretch()
        root.addWidget(QLabel(f"AudioHub {__version__}  ·  {t('backend')}: {win.backend.name}"))

    def _set_language(self, index: int):
        self.win.config.language = self.lang.itemData(index)
        self.win.save_config()
        QMessageBox.information(self, "AudioHub", t("restart_required"))

    def _set_tray(self, checked: bool):
        self.win.config.close_to_tray = checked
        self.win.save_config()

    def _export(self):
        path, _ = QFileDialog.getSaveFileName(self, t("export"), "audiohub-backup.json", "JSON (*.json)")
        if not path:
            return
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self.win.db.export_backup(), fh, ensure_ascii=False, indent=2)
        self.win.notify(t("done"))

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(self, t("import"), "", "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as fh:
                self.win.db.import_backup(json.load(fh))
        except (OSError, ValueError, KeyError, TypeError) as e:
            QMessageBox.warning(self, "AudioHub", err_text(e))
            return
        self.win.sets_tab.reload()
        self.win.eq_tab.reload()
        self.win.refresh_devices()
        self.win.notify(t("done"))

    def _check_update(self):
        info = check_latest()
        if info is None:
            QMessageBox.information(self, "AudioHub", t("update_failed"))
        elif info["newer"]:
            QMessageBox.information(self, "AudioHub", t("update_available", version=info["version"], url=info["url"]))
        else:
            QMessageBox.information(self, "AudioHub", t("update_latest"))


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
    db = Database(os.path.join(data, "audiohub.db"))
    backend = create_backend()

    win = MainWindow(config, config_path, db, backend)
    server = start_server(win.show_window)  # 後から起動された時の前面化に使う
    win.show()
    code = app.exec()
    server.close()
    db.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
