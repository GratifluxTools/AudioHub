"""セットタブ：出力セットの作成・編集・適用。
メンバーごとに音量・バランス・遅延補正・ミュートを設定する。未接続の機器も「未接続」として残す。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QSpinBox, QVBoxLayout, QWidget)

import routing
from dsp_engine import OUT_EQ_SINK
from i18n import t
from routing import RoutingError
from ui.common import clear_layout, err_text, scroll_wrap, slider


class SetsTab(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.current_id = None
        self.member_rows = {}  # device_id -> (チェック, 音量, バランス, 遅延, ミュート)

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
        btn_refresh = QPushButton(t("refresh"))
        btn_refresh.clicked.connect(win.refresh_devices)
        left.addWidget(self.set_list)
        left.addWidget(self.new_edit)
        left.addWidget(btn_new)
        left.addWidget(btn_del)
        left.addWidget(btn_refresh)

        right = QVBoxLayout()
        self.master = slider(0, 100, 100)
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
        self.master_label = QLabel("100%")
        self.master.valueChanged.connect(lambda v: self.master_label.setText(f"{v}%"))
        right.addWidget(self.master_label)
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
        keep = self.current_id
        self.set_list.blockSignals(True)  # 作り直しの途中で選択を失わないように
        self.set_list.clear()
        for s in self.win.db.list_sets():
            item = QListWidgetItem(s["name"] + ("  ✓" if s["is_active"] else ""))
            item.setData(Qt.ItemDataRole.UserRole, s["set_id"])
            self.set_list.addItem(item)
        row = -1
        for i in range(self.set_list.count()):
            if self.set_list.item(i).data(Qt.ItemDataRole.UserRole) == keep:
                row = i
        self.set_list.setCurrentRow(row)
        self.set_list.blockSignals(False)
        self.current_id = keep if row >= 0 else None
        self.preset.clear()
        self.preset.addItem(t("none"), None)
        for p in self.win.db.list_eq_presets():
            self.preset.addItem(p["name"], p["preset_id"])
        self.reload_devices()

    def reload_devices(self):
        """接続中の機器に加えて、このセットに入っているが未接続の機器も行として残す。"""
        clear_layout(self.members_layout)
        self.member_rows = {}
        entries = [(d.device_id, self.win.display_name(d.device_id, d.name), True)
                   for d in self.win.devices if d.device_id != OUT_EQ_SINK]
        connected = {e[0] for e in entries}
        data = self.win.db.get_set(self.current_id) if self.current_id else None
        for m in (data["members"] if data else []):
            if m["device_id"] not in connected:
                entries.append((m["device_id"], f"[{t('disconnected')}] {self.win.display_name(m['device_id'])}", False))
        for device_id, label, _online in entries:
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            chk = QCheckBox(label)
            vol = QSpinBox()
            vol.setRange(0, 100)
            vol.setSuffix(" %")
            vol.setToolTip(t("volume"))
            bal = QSpinBox()
            bal.setRange(-100, 100)
            bal.setPrefix("L/R ")
            bal.setToolTip(t("balance"))
            delay = QSpinBox()
            delay.setRange(0, 2000)
            delay.setSuffix(" ms")
            delay.setToolTip(t("delay_ms"))
            mute = QCheckBox(t("mute"))
            h.addWidget(chk, 1)
            for w in (vol, bal, delay, mute):
                h.addWidget(w)
            self.members_layout.addWidget(row)
            self.member_rows[device_id] = (chk, vol, bal, delay, mute)
        self._load()

    def _on_select(self, current, _previous=None):
        self.current_id = current.data(Qt.ItemDataRole.UserRole) if current else None
        self.reload_devices()  # 未接続のメンバーの行も、選んだセットに合わせて作り直す

    def _load(self):
        data = self.win.db.get_set(self.current_id) if self.current_id else None
        self.master.setValue(round(data["master_volume"] * 100) if data else 100)
        index = self.preset.findData(data["eq_preset_id"]) if data and data["eq_preset_id"] else -1
        self.preset.setCurrentIndex(max(index, 0))
        members = {m["device_id"]: m for m in data["members"]} if data else {}
        for device_id, (chk, vol, bal, delay, mute) in self.member_rows.items():
            m = members.get(device_id)
            chk.setChecked(m is not None)
            vol.setValue(round(m["volume"] * 100) if m else 100)
            bal.setValue(round(m["balance"] * 100) if m else 0)
            delay.setValue(int(m["delay_ms"]) if m else 0)
            mute.setChecked(bool(m["is_muted"]) if m else False)

    def _save(self) -> bool:
        if not self.current_id:
            return False
        members = []
        for device_id, (chk, vol, bal, delay, mute) in self.member_rows.items():
            if chk.isChecked():
                members.append({"device_id": device_id, "volume": vol.value() / 100,
                                "balance": bal.value() / 100, "delay_ms": float(delay.value()),
                                "is_muted": mute.isChecked()})
        try:
            routing.check_members(members, self.win.db.connection_types())
        except RoutingError as e:
            QMessageBox.warning(self, "AudioHub", err_text(e))
            return False
        self.win.db.save_set(self.current_id, self.master.value() / 100, self.preset.currentData(), members)
        self.win.notify(t("saved"))
        return True

    def _apply(self):
        if self.current_id and self._save():
            self.win.apply_set_id(self.current_id)

    def _create(self):
        try:
            self.current_id = self.win.db.create_set(self.new_edit.text())
        except ValueError as e:
            QMessageBox.warning(self, "AudioHub", err_text(e))
            return
        self.new_edit.clear()
        self.reload()
        self.win.automation_tab.reload()

    def _delete(self):
        if not self.current_id:
            return
        if QMessageBox.question(self, "AudioHub", t("confirm_delete_set")) != QMessageBox.StandardButton.Yes:
            return
        # このセットを指す自動切替ルールとホットキーも消す（残るとゴミになる）
        self.win.db.delete_rules_for_set("output", self.current_id)
        for combo, binding in list(self.win.config.hotkeys.items()):
            if binding.get("action") == "apply_set" and binding.get("arg") == self.current_id:
                self.win.config.hotkeys.pop(combo, None)
        self.win.save_config()
        self.win.restart_hotkeys()
        self.win.db.delete_set(self.current_id)
        self.current_id = None
        self.reload()
        self.win.automation_tab.reload()
