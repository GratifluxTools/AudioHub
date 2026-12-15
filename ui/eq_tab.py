"""EQ タブ：10 バンド・31 バンドのグラフィック EQ と、パラメトリック EQ（周波数・ゲイン・Q を自由に設定）。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QTableWidget, QVBoxLayout, QWidget)

from dsp_engine import (BAND_FREQS, BAND_FREQS_31, DEFAULT_Q, Q_31, auto_preamp, detect_mode, make_bands,
                        resample_gains)
from i18n import t
from ui.common import clear_layout, err_text, scroll_wrap, slider

MODES = [("eq_mode_10", "10"), ("eq_mode_31", "31"), ("eq_mode_param", "param")]


class EqTab(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.sliders = []
        self._active_mode = "10"
        root = QVBoxLayout(self)

        top = QHBoxLayout()
        self.mode = QComboBox()
        for key, value in MODES:
            self.mode.addItem(t(key), value)
        self.mode.activated.connect(self._on_mode)
        self.preset = QComboBox()
        self.preset.activated.connect(self._load_selected)
        top.addWidget(QLabel(t("eq_preset")))
        top.addWidget(self.preset, 1)
        top.addWidget(self.mode)
        root.addLayout(top)
        self.banner = QLabel()
        self.banner.setWordWrap(True)
        self.active_label = QLabel()
        self.active_label.setWordWrap(True)
        root.addWidget(self.banner)
        root.addWidget(self.active_label)

        self.graphic_host = QWidget()
        self.bands_row = QHBoxLayout(self.graphic_host)
        self.graphic_scroll = scroll_wrap(self.graphic_host)  # 31 バンドは画面幅を超えるので横にスクロールする
        root.addWidget(self.graphic_scroll, 1)

        self.param = QTableWidget(0, 3)
        self.param.setHorizontalHeaderLabels([t("eq_freq"), t("eq_gain"), t("eq_q")])
        self.param.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        root.addWidget(self.param, 1)
        param_buttons = QHBoxLayout()
        btn_add = QPushButton(t("add"))
        btn_add.clicked.connect(lambda: self._add_param_row(1000, 0.0, DEFAULT_Q))
        btn_remove = QPushButton(t("remove"))
        btn_remove.clicked.connect(self._remove_param_row)
        param_buttons.addWidget(btn_add)
        param_buttons.addWidget(btn_remove)
        param_buttons.addStretch()
        self.param_host = QWidget()
        self.param_host.setLayout(param_buttons)
        root.addWidget(self.param_host)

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
        btn_clear = QPushButton(t("eq_clear"))
        btn_clear.clicked.connect(self._clear)
        for w in (btn_apply, self.name_edit, btn_save, btn_del, btn_clear):
            bottom.addWidget(w, 1 if w is self.name_edit else 0)
        root.addLayout(bottom)

        self._build_graphic(BAND_FREQS)
        self.reload()

    # ---------- 表示の切り替え ----------
    def _mode(self) -> str:
        """現在表示中のモード（コンボボックスを変えただけでは変わらない）。"""
        return self._active_mode

    def _mode_changed(self, _index=None):
        pass

    def _freqs(self):
        return BAND_FREQS_31 if self._mode() == "31" else BAND_FREQS

    def _build_graphic(self, freqs):
        clear_layout(self.bands_row)
        self.sliders = []
        for f in freqs:
            col = QVBoxLayout()
            value_label = QLabel("+0.0")
            value_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            s = slider(-120, 120, 0, vertical=True, live=True)
            s.valueChanged.connect(lambda v, lab=value_label: lab.setText(f"{v / 10:+.1f}"))
            s.valueChanged.connect(lambda _v: self._update_preamp())
            self.sliders.append(s)
            freq_text = f"{f:g}" if f < 1000 else f"{f / 1000:g}k"
            col.addWidget(value_label)
            col.addWidget(s, 1, Qt.AlignmentFlag.AlignHCenter)
            col.addWidget(QLabel(freq_text), 0, Qt.AlignmentFlag.AlignHCenter)
            self.bands_row.addLayout(col)

    def _on_mode(self, _index):
        bands = self._current_bands()          # 切り替え前の表示から読み取る
        self._active_mode = self.mode.currentData()
        self._apply_mode_view()
        self._show_bands(bands)

    def _apply_mode_view(self):
        param = self._mode() == "param"
        self.graphic_scroll.setVisible(not param)
        self.param.setVisible(param)
        self.param_host.setVisible(param)
        if not param:
            self._build_graphic(self._freqs())

    # ---------- バンドの読み書き ----------
    def _current_bands(self):
        if self._mode() == "param":
            bands = []
            for r in range(self.param.rowCount()):
                f = self.param.cellWidget(r, 0).value()
                g = self.param.cellWidget(r, 1).value()
                q = self.param.cellWidget(r, 2).value()
                bands.append({"freq": f, "q": q, "gain": g})
            return bands
        q = Q_31 if self._mode() == "31" else DEFAULT_Q
        return make_bands([s.value() / 10 for s in self.sliders], self._freqs(), q)

    def _show_bands(self, bands):
        if self._mode() == "param":
            self.param.setRowCount(0)
            for b in bands:
                self._add_param_row(b["freq"], b["gain"], b["q"])
        else:
            gains = resample_gains(bands, self._freqs())
            for s, g in zip(self.sliders, gains):
                s.setValue(round(g * 10))
        self._update_preamp()

    def _add_param_row(self, freq, gain, q):
        r = self.param.rowCount()
        self.param.insertRow(r)
        for col, (value, lo, hi, dec) in enumerate(((freq, 20, 20000, 1), (gain, -24, 24, 1), (q, 0.1, 10, 2))):
            spin = QDoubleSpinBox()
            spin.setRange(lo, hi)
            spin.setDecimals(dec)
            spin.setValue(value)
            spin.valueChanged.connect(lambda _v: self._update_preamp())
            self.param.setCellWidget(r, col, spin)
        self._update_preamp()

    def _remove_param_row(self):
        row = self.param.currentRow()
        if row >= 0:
            self.param.removeRow(row)
            self._update_preamp()

    def _update_preamp(self):
        try:
            value = auto_preamp(self._current_bands())
        except (ValueError, KeyError, TypeError):
            value = 0.0
        self.preamp_label.setText(f"{t('eq_preamp')}: {value:+.1f} dB")

    # ---------- プリセット ----------
    def _fill_presets(self, select_id=None):
        """プリセット一覧を作り直す。select_id を選んだ状態にする（適用・保存の後に Flat へ戻らないように）。"""
        self.preset.blockSignals(True)
        self.preset.clear()
        for p in self.win.db.list_eq_presets():
            label = p["name"] if p["is_builtin"] else f"{p['name']} *"
            self.preset.addItem(label, p["preset_id"])
        index = self.preset.findData(select_id) if select_id is not None else 0
        self.preset.setCurrentIndex(max(index, 0))
        self.preset.blockSignals(False)

    def reload(self):
        self._fill_presets()
        if self.preset.count():
            self._load_selected(0)
        self._update_active_label()
        self._apply_support()

    def _set_mode(self, value: str):
        self.mode.setCurrentIndex(max(self.mode.findData(value), 0))
        self._active_mode = value
        self._apply_mode_view()

    def _load_selected(self, index: int):
        preset = self.win.db.get_eq_preset(self.preset.itemData(index))
        if preset is None:
            return
        desired = detect_mode(preset["bands"])  # 標準配置でなければパラメトリックで表示する
        if desired != self._active_mode:
            self._set_mode(desired)
        self._show_bands(preset["bands"])

    def _update_active_label(self):
        active = self.win.db.active_set_id()
        data = self.win.db.get_set(active) if active is not None else None
        self.active_label.setText(t("eq_target", name=data["name"]) if data else t("eq_need_set_hint"))

    def _apply_support(self):
        """この環境で EQ が使えなければ、操作を止めて理由を出す。"""
        ok = self.win.backend.supports_eq
        self.banner.setText("" if ok else t("eq_unsupported_here"))
        for w in (self.mode, self.preset, self.graphic_scroll, self.param, self.name_edit):
            w.setEnabled(ok)
        for b in self.findChildren(QPushButton):
            b.setEnabled(ok)

    def _apply(self):
        """いまの設定を、有効な出力セットの EQ として適用する（再起動が要る時は確認する）。"""
        bands = self._current_bands()
        name = self.name_edit.text().strip()
        active = self.win.db.active_set_id()
        if not name:
            data = self.win.db.get_set(active) if active is not None else None
            name = f"{data['name']} EQ" if data else "EQ"
        try:
            preset_id = self.win.db.upsert_eq_preset(name, bands, auto_preamp(bands))
        except ValueError as e:
            QMessageBox.warning(self, "AudioHub", err_text(e))
            return
        self._fill_presets(preset_id)
        self.win.apply_eq_to_active_set(preset_id)
        self._update_active_label()

    def _clear(self):
        """このセットの EQ を外す。"""
        self.win.apply_eq_to_active_set(None)

    def _save_preset(self):
        bands = self._current_bands()
        try:
            new_id = self.win.db.upsert_eq_preset(self.name_edit.text(), bands, auto_preamp(bands))
        except ValueError as e:
            QMessageBox.warning(self, "AudioHub", err_text(e))
            return
        self.name_edit.clear()
        self._fill_presets(new_id)
        self.win.sets_tab.reload()
        self.win.input_tab.reload()  # 入力タブの EQ プリセット一覧も新しくする

    def _delete_preset(self):
        preset_id = self.preset.currentData()
        if preset_id is None:
            return
        if not self.win.db.delete_eq_preset(preset_id):
            QMessageBox.warning(self, "AudioHub", t("eq_builtin_delete"))
            return
        self.reload()
        self.win.sets_tab.reload()
        self.win.input_tab.reload()
