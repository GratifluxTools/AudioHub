"""出力タブ：デバイスごとの音量・バランス・ミュート・既定の出力・カスタム名。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QVBoxLayout, QWidget)

from i18n import t
from ui.common import clear_layout, scroll_wrap, slider


class OutputTab(QWidget):
    def __init__(self, win):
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
        grid.addWidget(QLabel(f"{d.name}  [{t('conn_' + d.connection_type)}]{badge}"), 0, 0, 1, 4)

        volume, balance = self.win.device_levels.get(d.device_id, (d.volume, d.balance))
        grid.addWidget(QLabel(t("volume")), 1, 0)
        grid.addWidget(slider(0, 100, round(volume * 100),
                              lambda v, did=d.device_id: self.win.set_device_levels(did, volume=v / 100)), 1, 1)
        mute = QCheckBox(t("mute"))
        mute.setChecked(d.muted)
        mute.toggled.connect(lambda v, did=d.device_id: self.win.set_device_mute(did, v))
        grid.addWidget(mute, 1, 2, 1, 2)

        grid.addWidget(QLabel(t("balance") + "  L ← → R"), 2, 0)
        grid.addWidget(slider(-100, 100, round(balance * 100),
                              lambda v, did=d.device_id: self.win.set_device_levels(did, balance=v / 100)), 2, 1, 1, 3)

        if not d.is_default:
            btn_default = QPushButton(t("set_default"))
            btn_default.clicked.connect(lambda _=False, did=d.device_id: self.win.set_default_device(did))
            grid.addWidget(btn_default, 3, 0)
        edit = QLineEdit(alias)
        edit.setPlaceholderText(t("alias"))
        btn_save = QPushButton(t("save"))
        btn_save.clicked.connect(lambda _=False, did=d.device_id, e=edit: self.win.set_alias(did, e.text()))
        row = QHBoxLayout()
        row.addWidget(edit, 1)
        row.addWidget(btn_save)
        grid.addLayout(row, 3, 1, 1, 3)
        return box
