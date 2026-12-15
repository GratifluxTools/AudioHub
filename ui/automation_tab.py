"""自動化タブ：デバイスの接続・切断でセットを切り替えるルールと、グローバルホットキー。
- ルールは文章どおりに並べる（機器・タイミング・適用するセット）。有効/無効は行のチェックで切り替える。
- ホットキーは、キーを実際に押して登録する（記法を覚える必要はない）。"""
import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QKeySequenceEdit, QLabel, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QVBoxLayout, QWidget)

from dsp_engine import OUT_EQ_SINK
from hotkeys import HotkeyManager
from hotkey_syntax import qt_sequence_to_pynput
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
        self.rules.itemChanged.connect(self._rule_checked)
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
        for label, w in ((t("rule_device_label"), self.trigger), (t("rule_event_label"), self.event),
                         (t("rule_target_label"), self.target)):
            row.addWidget(QLabel(label))
            row.addWidget(w, 1)
        row.addWidget(btn_add)
        row.addWidget(btn_del)
        root.addLayout(row)

        # ---- ホットキー ----
        root.addWidget(QLabel(f"<b>{t('hotkey_action')}</b>"))
        self.hotkeys = QListWidget()
        root.addWidget(self.hotkeys, 1)
        hrow = QHBoxLayout()
        self.key_edit = QKeySequenceEdit()
        self.action = QComboBox()
        for key, value in ACTIONS:
            self.action.addItem(t(key), value)
        self.action.activated.connect(lambda _i: self._refresh_hotkey_target())
        self.hotkey_target = QComboBox()
        btn_hk = QPushButton(t("hotkey_add"))
        btn_hk.clicked.connect(self._add_hotkey)
        btn_hk_del = QPushButton(t("remove"))
        btn_hk_del.clicked.connect(self._remove_hotkey)
        for label, w in ((t("hotkey_keys_label"), self.key_edit), (t("hotkey_action"), self.action),
                         (t("rule_target_label"), self.hotkey_target)):
            hrow.addWidget(QLabel(label))
            hrow.addWidget(w, 1)
        hrow.addWidget(btn_hk)
        hrow.addWidget(btn_hk_del)
        root.addLayout(hrow)
        self.hotkey_note = QLabel()
        self.hotkey_note.setWordWrap(True)
        root.addWidget(self.hotkey_note)
        self.reload()

    def reload(self):
        self.trigger.clear()
        for d in list(self.win.devices) + list(self.win.inputs):
            if d.device_id == OUT_EQ_SINK:
                continue
            self.trigger.addItem(self.win.display_name(d.device_id, d.name), d.device_id)
        self.target.clear()
        for s in self.win.db.list_sets():
            self.target.addItem(f"{t('tab_sets')}: {s['name']}", ("output", s["set_id"]))
        for s in self.win.db.list_input_sets():
            self.target.addItem(f"{t('tab_input')}: {s['name']}", ("input", s["set_id"]))
        self._refresh_rules()
        self._refresh_hotkeys()
        self._refresh_hotkey_target()
        notes = []
        if not HotkeyManager.available():
            notes.append(t("hotkey_unavailable"))
        if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
            notes.append(t("hotkey_wayland"))
        self.hotkey_note.setText(" ".join(notes))

    # ---------- ルール ----------
    def _refresh_rules(self):
        self.rules.blockSignals(True)
        self.rules.clear()
        names = {d.device_id: self.win.display_name(d.device_id, d.name)
                 for d in list(self.win.devices) + list(self.win.inputs)}
        sets = {("output", s["set_id"]): s["name"] for s in self.win.db.list_sets()}
        sets.update({("input", s["set_id"]): s["name"] for s in self.win.db.list_input_sets()})
        for r in self.win.db.list_rules():
            event = t("auto_connect") if r["event_type"] == "connect" else t("auto_disconnect")
            target = sets.get((r["target_kind"], r["target_set_id"]), t("err_not_found"))
            text = t("rule_text", device=names.get(r["trigger_device_id"], r["trigger_device_id"]),
                     event=event, target=target)
            item = QListWidgetItem(text)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if r["enabled"] else Qt.CheckState.Unchecked)
            item.setData(Qt.ItemDataRole.UserRole, r["rule_id"])
            self.rules.addItem(item)
        self.rules.blockSignals(False)

    def _rule_checked(self, item):
        rule_id = item.data(Qt.ItemDataRole.UserRole)
        self.win.db.set_rule_enabled(rule_id, item.checkState() == Qt.CheckState.Checked)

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

    # ---------- ホットキー ----------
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
        set_names = {s["set_id"]: s["name"] for s in self.win.db.list_sets()}
        keys = {v: k for k, v in ACTIONS}
        for combo, binding in self.win.config.hotkeys.items():
            action = t(keys.get(binding["action"], binding["action"]))
            target = ""
            if binding["action"] == "apply_set":
                target = f" → {set_names.get(binding.get('arg'), t('err_not_found'))}"
            shown = binding.get("label") or combo  # 登録時のキー表記を優先して見せる
            item = QListWidgetItem(f"{shown}  →  {action}{target}")
            item.setData(Qt.ItemDataRole.UserRole, combo)
            self.hotkeys.addItem(item)

    def _add_hotkey(self):
        label = self.key_edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        combo = qt_sequence_to_pynput(label)
        if not combo:
            QMessageBox.warning(self, "AudioHub", t("hotkey_invalid_qt"))
            return
        action = self.action.currentData()
        arg = self.hotkey_target.currentData() if action == "apply_set" else None
        if action == "apply_set" and arg is None:
            return
        self.win.config.hotkeys[combo] = {"action": action, "arg": arg, "label": label}
        self.win.save_config()
        self.key_edit.clear()
        self._refresh_hotkeys()
        self.win.restart_hotkeys()

    def _remove_hotkey(self):
        item = self.hotkeys.currentItem()
        if item is not None:
            self.win.config.hotkeys.pop(item.data(Qt.ItemDataRole.UserRole), None)
            self.win.save_config()
            self._refresh_hotkeys()
            self.win.restart_hotkeys()
