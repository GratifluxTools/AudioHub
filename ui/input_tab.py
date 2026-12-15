"""入力タブ：マイクの入力セット。処理（ゲイン・ハイパス・ノイズ抑制・EQ）と、出力へのモニターを設定する。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSpinBox,
                               QVBoxLayout, QWidget)

from audio_backend.base import BackendError
from dsp_engine import find_ladspa_plugin, RNNOISE_FILE
from i18n import t
from routing import input_chain_name
from ui.common import debounced, err_text, slider


class InputTab(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.current_id = None

        root = QHBoxLayout(self)
        left = QVBoxLayout()
        self.list = QListWidget()
        self.list.currentItemChanged.connect(self._on_select)
        self.new_edit = QLineEdit()
        self.new_edit.setPlaceholderText(t("input_set_name"))
        btn_new = QPushButton(t("create"))
        btn_new.clicked.connect(self._create)
        btn_del = QPushButton(t("delete"))
        btn_del.clicked.connect(self._delete)
        left.addWidget(self.list)
        left.addWidget(self.new_edit)
        left.addWidget(btn_new)
        left.addWidget(btn_del)

        right = QVBoxLayout()
        self.hint = QLabel(t("input_guide"))
        self.hint.setWordWrap(True)
        right.addWidget(self.hint)
        form = QFormLayout()
        self.source = QComboBox()
        self.dsp = QCheckBox(t("dsp_enable"))
        self.gain = QDoubleSpinBox()
        self.gain.setRange(-20, 20)
        self.gain.setSingleStep(0.5)
        self.gain.setSuffix(" dB")
        self.highpass = QSpinBox()
        self.highpass.setRange(0, 500)
        self.highpass.setSuffix(" Hz")
        self.highpass.setSpecialValueText(t("off"))
        self.ns = QCheckBox(t("noise_suppression"))
        self.ns_note = QLabel()
        self.ns_note.setWordWrap(True)
        self.eq = QComboBox()
        self.monitor = QComboBox()
        self.latency = QSpinBox()
        self.latency.setRange(5, 300)
        self.latency.setSuffix(" ms")
        self.virtual_note = QLabel()
        self.virtual_note.setWordWrap(True)
        self.mic_volume = QLabel()
        self.mic_mute = QCheckBox(t("mute"))
        self.mic_mute.toggled.connect(self._mic_mute_changed)
        self.mic_slider = slider(0, 100, 100, None, live=True)
        self.mic_slider.valueChanged.connect(lambda v: self.mic_volume.setText(f"{v}%"))
        self.mic_slider.valueChanged.connect(debounced(lambda v: self._mic_volume_changed(v), parent=self))
        mic_row = QHBoxLayout()
        mic_row.addWidget(self.mic_slider, 1)
        mic_row.addWidget(self.mic_volume)
        mic_row.addWidget(self.mic_mute)
        form.addRow(t("input_source"), self.source)
        form.addRow(t("volume"), mic_row)
        form.addRow("", self.dsp)
        form.addRow(t("gain"), self.gain)
        form.addRow(t("highpass"), self.highpass)
        form.addRow("", self.ns)
        form.addRow("", self.ns_note)
        form.addRow(t("input_eq"), self.eq)
        form.addRow(t("monitor_target"), self.monitor)
        form.addRow(t("latency"), self.latency)
        right.addLayout(form)
        right.addWidget(self.virtual_note)
        right.addWidget(QLabel(t("input_note")))
        right.addStretch()
        buttons = QHBoxLayout()
        btn_save = QPushButton(t("save"))
        btn_save.clicked.connect(self._save)
        btn_apply = QPushButton(t("apply"))
        btn_apply.clicked.connect(self._apply)
        btn_stop = QPushButton(t("input_stop"))
        btn_stop.clicked.connect(self._stop)
        buttons.addWidget(btn_save)
        buttons.addWidget(btn_apply)
        buttons.addWidget(btn_stop)
        right.addLayout(buttons)

        root.addLayout(left, 1)
        root.addLayout(right, 2)
        self.dsp.toggled.connect(self._refresh_enabled)
        self.reload()

    def reload(self):
        """入力セットの一覧と、マイク・EQ・モニター先の選択肢を読み直す。"""
        self._fill_sources()
        self.eq.clear()
        self.eq.addItem(t("none"), None)
        for p in self.win.db.list_eq_presets():
            self.eq.addItem(p["name"], p["preset_id"])
        self.monitor.clear()
        self.monitor.addItem(t("monitor_none"), "")
        for d in self.win.devices:
            self.monitor.addItem(self.win.display_name(d.device_id, d.name), d.device_id)

        keep = self.current_id
        self.list.blockSignals(True)
        self.list.clear()
        for s in self.win.db.list_input_sets():
            item = QListWidgetItem(s["name"] + ("  ●" if s["is_active"] else ""))
            item.setData(Qt.ItemDataRole.UserRole, s["set_id"])
            self.list.addItem(item)
        row = -1
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.ItemDataRole.UserRole) == keep:
                row = i
        self.list.setCurrentRow(row)
        self.list.blockSignals(False)
        self.current_id = keep if row >= 0 else None

        supported = self.win.backend.supports_input_dsp
        self.dsp.setEnabled(supported)
        if not supported:
            self.ns_note.setText(t("ns_unsupported"))
        elif find_ladspa_plugin(RNNOISE_FILE):
            self.ns_note.setText(t("ns_ready"))
        else:
            self.ns_note.setText(t("ns_missing"))
        self._refresh_enabled()
        self._load()

    def _fill_sources(self):
        current = self.source.currentData()
        self.source.clear()
        self.source.addItem(t("none"), "")
        if not getattr(self, "_src_hooked", False):
            self.source.currentIndexChanged.connect(lambda _i: self._sync_mic_controls())
            self._src_hooked = True
        try:
            inputs = self.win.backend.list_inputs()
        except BackendError:
            inputs = []
        for d in inputs:
            self.source.addItem(self.win.display_name(d.device_id, d.name), d.device_id)
        index = self.source.findData(current)
        self.source.setCurrentIndex(max(index, 0))

    def _selected_source(self):
        return self.source.currentData() or None

    def _mic_volume_changed(self, value):
        src = self._selected_source()
        if src:
            self.win._try(self.win.backend.set_input_volume, src, value / 100, refresh=False)

    def _mic_mute_changed(self, muted):
        src = self._selected_source()
        if src:
            self.win._try(self.win.backend.set_input_mute, src, muted, refresh=False)

    def _refresh_enabled(self):
        on = self.dsp.isChecked() and self.dsp.isEnabled()
        for w in (self.gain, self.highpass, self.ns, self.eq):
            w.setEnabled(on)
        self.ns.setEnabled(on and self.win.backend.supports_input_dsp and bool(find_ladspa_plugin(RNNOISE_FILE)))
        name = input_chain_name(self.current_id or 0)
        self.virtual_note.setText(t("virtual_mic_hint", name=f"{name}_output") if on else "")

    def _on_select(self, current, _previous=None):
        self.current_id = current.data(Qt.ItemDataRole.UserRole) if current else None
        self._load()

    def _load(self):
        data = self.win.db.get_input_set(self.current_id) if self.current_id else None
        editable = [self.source, self.gain, self.highpass, self.ns, self.eq, self.monitor, self.latency]
        for w in editable:
            w.setEnabled(data is not None)
        self.hint.setVisible(data is None)
        self.monitor.setEnabled(data is not None and self.win.backend.supports_links)
        self.monitor.setToolTip("" if self.win.backend.supports_links else t("unsupported_here"))
        # 処理（DSP）は対応した環境でだけ押せる（未対応の OS では無効のまま）
        self.dsp.setEnabled(data is not None and self.win.backend.supports_input_dsp)
        if data is None:
            self.dsp.setChecked(False)
            self.virtual_note.setText("")
            return
        self.source.setCurrentIndex(max(self.source.findData(data["source_id"]), 0))
        self._sync_mic_controls()
        self.dsp.setChecked(data["dsp_enabled"])
        self.gain.setValue(data["gain_db"])
        self.highpass.setValue(int(data["highpass_hz"]))
        self.ns.setChecked(data["noise_suppression"])
        self.eq.setCurrentIndex(max(self.eq.findData(data["eq_preset_id"]), 0))
        self.monitor.setCurrentIndex(max(self.monitor.findData(data["monitor_target"]), 0))
        self.latency.setValue(data["latency_ms"])
        self._refresh_enabled()

    def _sync_mic_controls(self):
        """選んだマイクの音量・ミュートを表示する（操作は直接マイクへ送る）。"""
        src = self._selected_source()
        device = next((d for d in self.win.inputs if d.device_id == src), None)
        for w in (self.mic_slider, self.mic_mute):
            w.blockSignals(True)
        self.mic_slider.setValue(round(device.volume * 100) if device else 100)
        self.mic_mute.setChecked(bool(device and device.muted))
        self.mic_volume.setText(f"{self.mic_slider.value()}%")
        for w in (self.mic_slider, self.mic_mute):
            w.blockSignals(False)
        ok = device is not None and self.win.backend.supports_input_volume
        self.mic_slider.setEnabled(ok)
        self.mic_mute.setEnabled(ok)

    def _collect(self) -> dict:
        return {"source_id": self.source.currentData() or "",
                "dsp_enabled": self.dsp.isChecked(),
                "gain_db": self.gain.value(),
                "highpass_hz": float(self.highpass.value()),
                "noise_suppression": self.ns.isChecked(),
                "eq_preset_id": self.eq.currentData(),
                "monitor_target": self.monitor.currentData() or "",
                "latency_ms": self.latency.value()}

    def _save(self) -> bool:
        if not self.current_id:
            return False
        self.win.db.save_input_set(self.current_id, **self._collect())
        self.win.notify(t("saved"))
        return True

    def _apply(self):
        if self.current_id and self._save():
            self.win.apply_input_set_id(self.current_id)

    def _stop(self):
        if self.current_id:
            self.win.deactivate_input_set_id(self.current_id)

    def _create(self):
        try:
            self.current_id = self.win.db.create_input_set(self.new_edit.text())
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
        # 先に停止する。PipeWire の再起動を断られたら、削除しない（仮想マイクだけ残るのを防ぐ）
        if self.win.deactivate_input_set_id(self.current_id, quiet=True) is False:
            return
        self.win.db.delete_rules_for_set("input", self.current_id)
        self.win.db.delete_input_set(self.current_id)
        self.current_id = None
        self.reload()
        self.win.automation_tab.reload()
