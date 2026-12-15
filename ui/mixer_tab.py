"""ミキサータブ：アプリごとの音量（%）・ミュート・出力先。
音量は連打をまとめて送る。出力先の切替はこの環境で使える時だけ有効にする。"""
from PySide6.QtWidgets import (QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout, QWidget)

from audio_backend.base import BackendError, Unsupported
from dsp_engine import OUT_EQ_SINK
from i18n import t
from ui.common import clear_layout, debounced, scroll_wrap, slider


class MixerTab(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        root = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addStretch()
        btn = QPushButton(t("refresh"))
        btn.clicked.connect(self.reload)
        top.addWidget(btn)
        root.addLayout(top)
        self.host = QWidget()
        self.grid = QGridLayout(self.host)
        root.addWidget(scroll_wrap(self.host), 1)

    def _targets(self):
        """(表示名, 出力名) の一覧。適用中のセットは、実際の経路（EQ 経由など）で表す。"""
        targets = [(self.win.display_name(d.device_id, d.name), d.device_id) for d in self.win.devices
                   if d.device_id != OUT_EQ_SINK]
        active = self.win.active_output_sink()
        if active is not None:
            targets.insert(0, (t("mixer_set_entry"), active))
        return targets

    def reload(self):
        clear_layout(self.grid)
        if not self.win.backend.supports_streams:
            self.grid.addWidget(QLabel(t("mixer_unavailable")), 0, 0)
            return
        try:
            streams = self.win.backend.list_streams()
        except (BackendError, Unsupported) as e:
            self.grid.addWidget(QLabel(str(e)), 0, 0)
            return
        if not streams:
            self.grid.addWidget(QLabel("—"), 0, 0)
            return
        targets = self._targets()
        movable = self.win.backend.supports_stream_move
        for row, s in enumerate(streams):
            self.grid.addWidget(QLabel(s.app_name), row, 0)
            vol_text = QLabel(f"{round(s.volume * 100)}%")
            vol = slider(0, 100, round(s.volume * 100), None, live=True)
            push = debounced(lambda v, sid=s.stream_id: self._run(self.win.backend.set_stream_volume, sid, v / 100),
                             parent=vol)
            vol.valueChanged.connect(lambda v, lab=vol_text: lab.setText(f"{v}%"))
            vol.valueChanged.connect(push)
            self.grid.addWidget(vol, row, 1)
            self.grid.addWidget(vol_text, row, 2)
            mute = QCheckBox(t("mute"))
            mute.setChecked(s.muted)
            mute.toggled.connect(lambda v, sid=s.stream_id: self._run(self.win.backend.set_stream_mute, sid, v))
            self.grid.addWidget(mute, row, 3)
            combo = QComboBox()
            values = [device_id for _name, device_id in targets]
            for name, device_id in targets:
                combo.addItem(name, device_id)
            if s.sink_id and s.sink_id not in values:  # 一覧に無い出力（EQ 経由など）も、そのまま表す
                combo.addItem(s.sink_id, s.sink_id)
            combo.setCurrentIndex(max(combo.findData(s.sink_id), 0))
            combo.setEnabled(movable)
            combo.setToolTip("" if movable else t("unsupported_here"))
            combo.activated.connect(lambda i, sid=s.stream_id, c=combo:
                                    self._run(self.win.backend.move_stream, sid, c.itemData(i)))
            self.grid.addWidget(combo, row, 4)
        self.grid.setRowStretch(len(streams), 1)

    def _run(self, fn, *args):
        self.win._try(fn, *args, refresh=False)
