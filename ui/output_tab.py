"""出力タブ：デバイスごとの音量（%）・バランス（L/R）・ミュート・既定の出力・カスタム名。
表示は OS から読んだ値。スライダーは動かしている間の連打をまとめて送る。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QVBoxLayout, QWidget)

from dsp_engine import OUT_EQ_SINK
from i18n import t
from ui.common import clear_layout, debounced, scroll_wrap, slider


def balance_text(b: float) -> str:
    if abs(b) < 0.005:
        return t("balance_center")
    return f"{'L' if b < 0 else 'R'} {abs(round(b * 100))}%"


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
        for d in self.win.devices:
            if d.device_id == OUT_EQ_SINK:  # 出力 EQ の入口は内部用（既定の出力を切り替えると経由する）
                continue
            self.list_layout.addWidget(self._row(d))

    def _row(self, d) -> QGroupBox:
        box = QGroupBox(self.win.display_name(d.device_id, d.name))
        grid = QGridLayout(box)
        badge = f"  ·  {t('is_default')}" if d.is_default else ""
        grid.addWidget(QLabel(f"{d.name}  [{t('conn_' + d.connection_type)}]{badge}"), 0, 0, 1, 4)

        # 音量
        vol_text = QLabel(f"{round(d.volume * 100)}%")
        vol = slider(0, 100, round(d.volume * 100), None, live=True)
        push_vol = debounced(lambda v, did=d.device_id: self.win.set_device_levels(did, volume=v / 100), parent=self)
        vol.valueChanged.connect(lambda v, lab=vol_text: lab.setText(f"{v}%"))
        vol.valueChanged.connect(push_vol)
        grid.addWidget(QLabel(t("volume")), 1, 0)
        grid.addWidget(vol, 1, 1)
        grid.addWidget(vol_text, 1, 2)
        mute = QCheckBox(t("mute"))
        mute.setChecked(d.muted)
        mute.toggled.connect(lambda v, did=d.device_id: self.win.set_device_mute(did, v))
        grid.addWidget(mute, 1, 3)

        # バランス（中央 0）
        bal_text = QLabel(balance_text(d.balance))
        bal = slider(-100, 100, round(d.balance * 100), None, live=True)
        push_bal = debounced(lambda v, did=d.device_id: self.win.set_device_levels(did, balance=v / 100), parent=self)
        bal.valueChanged.connect(lambda v, lab=bal_text: lab.setText(balance_text(v / 100)))
        bal.valueChanged.connect(push_bal)
        reset = QPushButton(t("balance_reset"))
        reset.clicked.connect(lambda _=False, s=bal: s.setValue(0))
        grid.addWidget(QLabel(t("balance") + "  L ← → R"), 2, 0)
        grid.addWidget(bal, 2, 1)
        grid.addWidget(bal_text, 2, 2)
        grid.addWidget(reset, 2, 3)

        if not d.is_default:
            btn_default = QPushButton(t("set_default"))
            btn_default.clicked.connect(lambda _=False, did=d.device_id: self.win.set_default_device(did))
            grid.addWidget(btn_default, 3, 0)
        edit = QLineEdit(self.win.aliases.get(d.device_id, ""))
        edit.setPlaceholderText(t("alias"))
        btn_save = QPushButton(t("save"))
        btn_save.clicked.connect(lambda _=False, did=d.device_id, e=edit: self.win.set_alias(did, e.text()))
        row = QHBoxLayout()
        row.addWidget(edit, 1)
        row.addWidget(btn_save)
        grid.addLayout(row, 3, 1, 1, 3)
        return box
