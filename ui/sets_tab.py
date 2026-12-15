"""セットタブ：出力セットの作成・編集・適用。
- セットが選ばれていない時は、手順の案内を出す（何を押せばよいか分かるように）。
- 一覧は列の見出し付き。チェックを外した機器の欄は無効にする。
- この環境で使えない項目（複数台・遅延補正・既定の切替・EQ）は無効にし、理由を画面上部に出す。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QScrollArea, QSpinBox, QStackedWidget,
                               QVBoxLayout, QWidget)

import routing
from dsp_engine import OUT_EQ_SINK
from i18n import t
from routing import RoutingError
from ui.common import clear_layout, err_text, slider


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
        self.new_edit.returnPressed.connect(self._create)
        btn_new = QPushButton(t("create"))
        btn_new.clicked.connect(self._create)
        btn_del = QPushButton(t("delete"))
        btn_del.clicked.connect(self._delete)
        btn_refresh = QPushButton(t("refresh"))
        btn_refresh.clicked.connect(win.refresh_devices)
        for w in (self.set_list, self.new_edit, btn_new, btn_del, btn_refresh):
            left.addWidget(w)

        self.stack = QStackedWidget()
        guide = QWidget()
        gl = QVBoxLayout(guide)
        self.guide_label = QLabel()
        self.guide_label.setWordWrap(True)
        btn_start = QPushButton(t("sets_start_button"))
        btn_start.clicked.connect(self.new_edit.setFocus)
        gl.addWidget(self.guide_label)
        gl.addWidget(btn_start)
        gl.addStretch()

        editor = QWidget()
        el = QVBoxLayout(editor)
        self.note = QLabel()
        self.note.setWordWrap(True)
        el.addWidget(self.note)
        el.addWidget(QLabel(t("master")))
        mrow = QHBoxLayout()
        self.master = slider(0, 100, 100, None, live=True)
        self.master_label = QLabel("100%")
        self.master.valueChanged.connect(lambda v: self.master_label.setText(f"{v}%"))
        mrow.addWidget(self.master, 1)
        mrow.addWidget(self.master_label)
        el.addLayout(mrow)
        el.addWidget(QLabel(t("eq_preset")))
        self.preset = QComboBox()
        el.addWidget(self.preset)
        self.members_host = QWidget()
        self.members_grid = QGridLayout(self.members_host)
        self.members_grid.setColumnStretch(0, 1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.members_host)
        el.addWidget(scroll, 1)
        buttons = QHBoxLayout()
        btn_save = QPushButton(t("save"))
        btn_save.clicked.connect(self._save)
        btn_apply = QPushButton(t("apply_save"))
        btn_apply.clicked.connect(self._apply)
        buttons.addWidget(btn_save)
        buttons.addWidget(btn_apply)
        el.addLayout(buttons)

        self.stack.addWidget(guide)
        self.stack.addWidget(editor)
        right = QVBoxLayout()
        right.addWidget(self.stack)
        root.addLayout(left, 1)
        root.addLayout(right, 2)

    # ---------- 一覧 ----------
    def reload(self):
        keep = self.current_id
        self.set_list.blockSignals(True)
        self.set_list.clear()
        for s in self.win.db.list_sets():
            item = QListWidgetItem(s["name"] + ("  ✓" if s["is_active"] else ""))
            item.setData(Qt.ItemDataRole.UserRole, s["set_id"])
            self.set_list.addItem(item)
        row = -1
        for i in range(self.set_list.count()):
            if self.set_list.item(i).data(Qt.ItemDataRole.UserRole) == keep:
                row = i
        if row < 0 and self.set_list.count():
            row = 0  # 何も選んでいなければ先頭を選ぶ
        self.set_list.setCurrentRow(row)
        self.set_list.blockSignals(False)
        self.current_id = self.set_list.item(row).data(Qt.ItemDataRole.UserRole) if row >= 0 else None
        self.preset.clear()
        self.preset.addItem(t("none"), None)
        for p in self.win.db.list_eq_presets():
            self.preset.addItem(p["name"], p["preset_id"])
        self.preset.setEnabled(self.win.backend.supports_eq)
        self.preset.setToolTip("" if self.win.backend.supports_eq else t("unsupported_here"))
        self.reload_devices()

    def _on_select(self, current, _previous=None):
        self.current_id = current.data(Qt.ItemDataRole.UserRole) if current else None
        self.reload_devices()  # 未接続のメンバーの行も、選んだセットに合わせて作り直す

    # ---------- 機器ごとの行 ----------
    def reload_devices(self):
        b = self.win.backend
        notes = []
        if not b.supports_links:
            notes.append(t("sets_windows_note"))
        if not b.supports_set_default:
            notes.append(t("sets_default_note"))
        self.note.setText("\n".join(notes))
        self.note.setVisible(bool(notes))
        if self.current_id is None:
            self.guide_label.setText(t("sets_guide") if not self.win.db.list_sets() else t("sets_select_hint"))
            self.stack.setCurrentIndex(0)
            return
        self.stack.setCurrentIndex(1)

        clear_layout(self.members_grid)
        self.member_rows = {}
        for col, key in enumerate(("col_device", "col_volume", "col_balance", "col_delay", "col_mute")):
            self.members_grid.addWidget(QLabel(f"<b>{t(key)}</b>"), 0, col)
        entries = [(d.device_id, self.win.display_name(d.device_id, d.name), True)
                   for d in self.win.devices if d.device_id != OUT_EQ_SINK]
        connected = {e[0] for e in entries}
        data = self.win.db.get_set(self.current_id)
        for m in data["members"]:
            if m["device_id"] not in connected:
                entries.append((m["device_id"], f"[{t('disconnected')}] {self.win.display_name(m['device_id'])}", False))
        for i, (device_id, label, _online) in enumerate(entries, start=1):
            chk = QCheckBox(label)
            vol = QSpinBox()
            vol.setRange(0, 100)
            vol.setSuffix(" %")
            bal = QSpinBox()
            bal.setRange(-100, 100)
            bal.setPrefix("L/R ")
            delay = QSpinBox()
            delay.setRange(0, 2000)
            delay.setSuffix(" ms")
            mute = QCheckBox(t("mute"))
            for col, w in enumerate((chk, vol, bal, delay, mute)):
                self.members_grid.addWidget(w, i, col)
            chk.toggled.connect(lambda _on, did=device_id: self._row_state(did))
            self.member_rows[device_id] = (chk, vol, bal, delay, mute)
        self.members_grid.setRowStretch(len(entries) + 1, 1)
        self._load()

    def _row_state(self, device_id):
        """チェックを外した機器の欄は触れなくする。この環境で使えない項目も無効にする。"""
        b = self.win.backend
        chk, vol, bal, delay, mute = self.member_rows[device_id]
        on = chk.isChecked()
        vol.setEnabled(on)
        mute.setEnabled(on)
        bal.setEnabled(on and b.supports_balance)
        delay.setEnabled(on and b.supports_links)
        bal.setToolTip("" if b.supports_balance else t("unsupported_here"))
        delay.setToolTip("" if b.supports_links else t("unsupported_here"))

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
            self._row_state(device_id)

    def _save(self) -> bool:
        if not self.current_id:
            return False
        members = []
        for device_id, (chk, vol, bal, delay, mute) in self.member_rows.items():
            if chk.isChecked():
                members.append({"device_id": device_id, "volume": vol.value() / 100,
                                "balance": bal.value() / 100, "delay_ms": float(delay.value()),
                                "is_muted": mute.isChecked()})
        if len(members) > 1 and not self.win.backend.supports_links:
            QMessageBox.warning(self, "AudioHub", t("err_multi_unsupported"))
            return False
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

    # ---------- 作成・削除 ----------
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
