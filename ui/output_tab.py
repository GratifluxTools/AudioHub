"""出力タブ：機器ごとの音量（%）・バランス（L/R）・ミュート・既定の出力・カスタム名。
既定の出力を一番上に出す。この環境で使えない操作は無効にし、理由を示す。"""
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


def ordered(devices):
    """既定の出力を先頭に。それ以外は OS の順のまま。"""
    return sorted(devices, key=lambda d: not d.is_default)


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
        for d in ordered(self.win.devices):
            if d.device_id == OUT_EQ_SINK:  # 出力 EQ の入口は内部用
                continue
            self.list_layout.addWidget(self._row(d))

    def _row(self, d) -> QGroupBox:
        b = self.win.backend
        name = self.win.display_name(d.device_id, d.name)
        box = QGroupBox(f"★ {name}" if d.is_default else name)
        grid = QGridLayout(box)
        badge = f"  ·  {t('is_default')}" if d.is_default else ""
        grid.addWidget(QLabel(f"{d.name}  [{t('conn_' + d.connection_type)}]{badge}"), 0, 0, 1, 4)
        no_volume = "" if b.supports_device_volume else t("unsupported_here")
        no_balance = "" if b.supports_balance else t("unsupported_here")

        # 音量
        vol_text = QLabel(f"{round(d.volume * 100)}%")
        vol = slider(0, 100, round(d.volume * 100), None, live=True)
        vol.setEnabled(b.supports_device_volume)
        vol.setToolTip(no_volume)
        push_vol = debounced(lambda v, did=d.device_id: self.win.set_device_levels(did, volume=v / 100), parent=box)
        vol.valueChanged.connect(lambda v, lab=vol_text: lab.setText(f"{v}%"))
        vol.valueChanged.connect(push_vol)
        grid.addWidget(QLabel(t("volume")), 1, 0)
        grid.addWidget(vol, 1, 1)
        grid.addWidget(vol_text, 1, 2)
        mute = QCheckBox(t("mute"))
        mute.setChecked(d.muted)
        mute.setEnabled(b.supports_device_volume)
        mute.setToolTip(no_volume)
        mute.toggled.connect(lambda v, did=d.device_id: self.win.set_device_mute(did, v))
        grid.addWidget(mute, 1, 3)

        # バランス（中央 0）
        bal_text = QLabel(balance_text(d.balance))
        bal = slider(-100, 100, round(d.balance * 100), None, live=True)
        bal.setEnabled(b.supports_balance)
        bal.setToolTip(no_balance)
        push_bal = debounced(lambda v, did=d.device_id: self.win.set_device_levels(did, balance=v / 100), parent=box)
        bal.valueChanged.connect(lambda v, lab=bal_text: lab.setText(balance_text(v / 100)))
        bal.valueChanged.connect(push_bal)
        reset = QPushButton(t("balance_reset"))
        reset.setEnabled(b.supports_balance)
        reset.clicked.connect(lambda _=False, s=bal: s.setValue(0))
        grid.addWidget(QLabel(t("balance") + "  L ← → R"), 2, 0)
        grid.addWidget(bal, 2, 1)
        grid.addWidget(bal_text, 2, 2)
        grid.addWidget(reset, 2, 3)

        # 既定の出力・カスタム名（Enter でも保存）
        row = QHBoxLayout()
        if not d.is_default:
            btn_default = QPushButton(t("set_default"))
            btn_default.setEnabled(b.supports_set_default)
            btn_default.setToolTip("" if b.supports_set_default else t("unsupported_here"))
            btn_default.clicked.connect(lambda _=False, did=d.device_id: self.win.set_default_device(did))
            row.addWidget(btn_default)
        edit = QLineEdit(self.win.aliases.get(d.device_id, ""))
        edit.setPlaceholderText(t("alias"))
        save = lambda _=False, did=d.device_id, e=edit: self.win.set_alias(did, e.text())  # noqa: E731
        edit.returnPressed.connect(save)
        btn_save = QPushButton(t("save"))
        btn_save.clicked.connect(save)
        row.addWidget(edit, 1)
        row.addWidget(btn_save)
        grid.addLayout(row, 3, 0, 1, 4)
        return box
