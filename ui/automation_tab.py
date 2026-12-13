"""自動化タブ：デバイスの接続・切断でセットを切り替えるルールと、グローバルホットキー。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QPushButton, QVBoxLayout, QWidget)

from hotkeys import HotkeyManager
from i18n import t

ACTIONS = [("act_apply_set", "apply_set"), ("act_mute_input", "mute_input"), ("act_mute_output", "mute_output")]


class AutomationTab(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        root = QVBoxLayout(self)

        # ---- 自動切替ルール ----
        root.addWidget(QLabel(f"<b>{t('tab_automation')}</b>"))
        self.rules = QListWidget()
        root.addWidget(self.rules, 1)
        row = QHBoxLayout()
        self.trigger = QComboBox()
        self.event = QComboBox()
        self.event.addItem(t("auto_connect"), "connect")
        self.event.addItem(t("auto_disconnect"), "disconnect")
        self.target = QComboBox()
        btn_add = QPushButton(t("auto_add"))
        btn_add.clicked.connect(self._add_rule)
        btn_del = QPushButton(t("remove"))
        btn_del.clicked.connect(self._remove_rule)
        row.addWidget(self.trigger, 2)
        row.addWidget(self.event, 1)
        row.addWidget(self.target, 2)
        row.addWidget(btn_add)
        row.addWidget(btn_del)
        root.addLayout(row)

        # ---- ホットキー ----
        root.addWidget(QLabel(f"<b>{t('hotkey_action')}</b>"))
        self.hotkeys = QListWidget()
        root.addWidget(self.hotkeys, 1)
        hrow = QHBoxLayout()
        self.combo = QLineEdit()
        self.combo.setPlaceholderText(t("hotkey_combo"))
        self.action = QComboBox()
        for key, value in ACTIONS:
            self.action.addItem(t(key), value)
        self.action.activated.connect(lambda _i: self._refresh_hotkey_target())
        self.hotkey_target = QComboBox()
        btn_hk = QPushButton(t("hotkey_add"))
        btn_hk.clicked.connect(self._add_hotkey)
        btn_hk_del = QPushButton(t("remove"))
        btn_hk_del.clicked.connect(self._remove_hotkey)
        hrow.addWidget(self.combo, 2)
        hrow.addWidget(self.action, 2)
        hrow.addWidget(self.hotkey_target, 2)
        hrow.addWidget(btn_hk)
        hrow.addWidget(btn_hk_del)
        root.addLayout(hrow)
        self.hotkey_note = QLabel()
        self.hotkey_note.setWordWrap(True)
        root.addWidget(self.hotkey_note)
        self.reload()

    def reload(self):
        self.trigger.clear()
        for d in self.win.devices:
            self.trigger.addItem(d.name, d.device_id)
        for d in self.win.inputs:
            self.trigger.addItem(d.name, d.device_id)
        self.target.clear()
        for s in self.win.db.list_sets():
            self.target.addItem(f"{t('tab_sets')}: {s['name']}", ("output", s["set_id"]))
        for s in self.win.db.list_input_sets():
            self.target.addItem(f"{t('tab_input')}: {s['name']}", ("input", s["set_id"]))
        self._refresh_rules()
        self._refresh_hotkeys()
        self._refresh_hotkey_target()
        self.hotkey_note.setText("" if HotkeyManager.available() else t("hotkey_unavailable"))

    def _refresh_rules(self):
        self.rules.clear()
        names = {d.device_id: d.name for d in list(self.win.devices) + list(self.win.inputs)}
        sets = {("output", s["set_id"]): s["name"] for s in self.win.db.list_sets()}
        sets.update({("input", s["set_id"]): s["name"] for s in self.win.db.list_input_sets()})
        for r in self.win.db.list_rules():
            event = t("auto_connect") if r["event_type"] == "connect" else t("auto_disconnect")
            target = sets.get((r["target_kind"], r["target_set_id"]), "?")
            item = QListWidgetItem(f"{names.get(r['trigger_device_id'], r['trigger_device_id'])}  {event}  →  {target}")
            item.setData(Qt.ItemDataRole.UserRole, r["rule_id"])
            self.rules.addItem(item)

    def _add_rule(self):
        target = self.target.currentData()
        device = self.trigger.currentData()
        if not target or not device:
            return
        self.win.db.add_rule(device, self.event.currentData(), target[0], target[1])
        self._refresh_rules()

    def _remove_rule(self):
        item = self.rules.currentItem()
        if item is not None:
            self.win.db.delete_rule(item.data(Qt.ItemDataRole.UserRole))
            self._refresh_rules()

    def _refresh_hotkey_target(self):
        self.hotkey_target.clear()
        if self.action.currentData() == "apply_set":
            for s in self.win.db.list_sets():
                self.hotkey_target.addItem(s["name"], s["set_id"])
            self.hotkey_target.setEnabled(True)
        else:
            self.hotkey_target.addItem("—", None)
            self.hotkey_target.setEnabled(False)

    def _refresh_hotkeys(self):
        self.hotkeys.clear()
        for combo, binding in self.win.config.hotkeys.items():
            label = dict((v, k) for k, v in ACTIONS).get(binding["action"], binding["action"])
            item = QListWidgetItem(f"{combo}  →  {t(label)}")
            item.setData(Qt.ItemDataRole.UserRole, combo)
            self.hotkeys.addItem(item)

    def _add_hotkey(self):
        combo = self.combo.text().strip()
        if not combo:
            return
        action = self.action.currentData()
        arg = self.hotkey_target.currentData() if action == "apply_set" else None
        if action == "apply_set" and arg is None:
            return
        self.win.config.hotkeys[combo] = {"action": action, "arg": arg}
        self.win.save_config()
        self.combo.clear()
        self._refresh_hotkeys()
        self.win.restart_hotkeys()

    def _remove_hotkey(self):
        item = self.hotkeys.currentItem()
        if item is not None:
            self.win.config.hotkeys.pop(item.data(Qt.ItemDataRole.UserRole), None)
            self.win.save_config()
            self._refresh_hotkeys()
            self.win.restart_hotkeys()
