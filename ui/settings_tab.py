"""設定タブ：テーマ・言語・起動時の復元・トレイ常駐・自動起動・バックアップ・更新確認・音声基盤のセットアップ。"""
import json
import sys

from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog, QLabel, QMessageBox,
                               QPushButton, QVBoxLayout, QWidget)

import autostart
from app_version import __version__
from i18n import t
from ui.common import err_text
from ui.theme import apply_theme
from updater import check_latest


class SettingsTab(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        root = QVBoxLayout(self)
        cfg = win.config

        root.addWidget(QLabel(t("theme")))
        self.theme = QComboBox()
        for key, value in (("theme_system", "system"), ("theme_light", "light"), ("theme_dark", "dark")):
            self.theme.addItem(t(key), value)
        self.theme.setCurrentIndex(max(self.theme.findData(cfg.theme), 0))
        self.theme.activated.connect(self._set_theme)
        root.addWidget(self.theme)

        root.addWidget(QLabel(t("language")))
        self.lang = QComboBox()
        self.lang.addItem("日本語", "ja")
        self.lang.addItem("English", "en")
        self.lang.setCurrentIndex(max(self.lang.findData(cfg.language), 0))
        self.lang.activated.connect(self._set_language)
        root.addWidget(self.lang)

        self.restore_check = QCheckBox(t("restore_on_start"))
        self.restore_check.setChecked(cfg.restore_on_start)
        self.restore_check.toggled.connect(lambda v: self._set("restore_on_start", v))
        root.addWidget(self.restore_check)
        self.tray_check = QCheckBox(t("close_to_tray"))
        self.tray_check.setChecked(cfg.close_to_tray)
        self.tray_check.toggled.connect(lambda v: self._set("close_to_tray", v))
        root.addWidget(self.tray_check)
        self.autostart_check = QCheckBox(t("autostart"))
        try:
            self.autostart_check.setChecked(autostart.is_enabled())
        except OSError:
            self.autostart_check.setEnabled(False)
        self.autostart_check.toggled.connect(self._set_autostart)
        root.addWidget(self.autostart_check)

        buttons = [(t("export"), self._export), (t("import"), self._import), (t("check_update"), self._check_update)]
        if sys.platform.startswith("linux"):
            buttons.insert(0, (t("setting_setup"), self.win.open_setup))
        for label, fn in buttons:
            btn = QPushButton(label)
            btn.clicked.connect(fn)
            root.addWidget(btn)

        root.addStretch()
        self.backend_label = QLabel()
        root.addWidget(self.backend_label)
        self.update_backend_label()

    def update_backend_label(self):
        self.backend_label.setText(f"AudioHub {__version__}  ·  {t('backend')}: {self.win.backend.name}")

    def _set(self, key, value):
        setattr(self.win.config, key, value)
        self.win.save_config()

    def _set_theme(self, index):
        self._set("theme", self.theme.itemData(index))
        apply_theme(QApplication.instance(), self.win.config.theme)

    def _set_language(self, index):
        self._set("language", self.lang.itemData(index))
        QMessageBox.information(self, "AudioHub", t("restart_required"))

    def _set_autostart(self, on):
        try:
            autostart.set_enabled(on)
        except OSError as e:
            QMessageBox.warning(self, "AudioHub", str(e))
            self.autostart_check.setChecked(autostart.is_enabled())

    def _export(self):
        path, _ = QFileDialog.getSaveFileName(self, t("export"), "audiohub-backup.json", "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(self.win.db.export_backup(), fh, ensure_ascii=False, indent=2)
        except OSError as e:
            QMessageBox.warning(self, "AudioHub", err_text(e))
            return
        self.win.notify(t("export_done"))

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
        self.win.reload_tabs()
        self.win.refresh_devices()
        self.win.notify(t("done"))

    def _check_update(self):
        # ネットワークに問い合わせるので、画面を止めずに別スレッドで行う
        info = self.win.busy_call(t("checking_update"), check_latest)
        if info is None:
            QMessageBox.information(self, "AudioHub", t("update_failed"))
        elif info["newer"]:
            QMessageBox.information(self, "AudioHub", t("update_available", version=info["version"], url=info["url"]))
        else:
            QMessageBox.information(self, "AudioHub", t("update_latest"))
