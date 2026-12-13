"""ミキサータブ：アプリごとの音量・ミュート・出力先（Linux の PulseAudio 互換環境のみ）。"""
from PySide6.QtWidgets import (QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout, QWidget)

from audio_backend.base import BackendError, Unsupported
from i18n import t
from ui.common import clear_layout, scroll_wrap, slider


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
        outputs = [(d.name, d.device_id) for d in self.win.devices]
        for row, s in enumerate(streams):
            self.grid.addWidget(QLabel(s.app_name), row, 0)
            self.grid.addWidget(slider(0, 100, round(s.volume * 100),
                                       lambda v, sid=s.stream_id: self._run(self.win.backend.set_stream_volume,
                                                                            sid, v / 100)), row, 1)
            mute = QCheckBox(t("mute"))
            mute.setChecked(s.muted)
            mute.toggled.connect(lambda v, sid=s.stream_id: self._run(self.win.backend.set_stream_mute, sid, v))
            self.grid.addWidget(mute, row, 2)
            combo = QComboBox()
            for name, device_id in outputs:
                combo.addItem(name, device_id)
            index = combo.findData(s.sink_id)
            combo.setCurrentIndex(max(index, 0))
            combo.activated.connect(lambda i, sid=s.stream_id, c=combo:
                                    self._run(self.win.backend.move_stream, sid, c.itemData(i)))
            self.grid.addWidget(combo, row, 3)
        self.grid.setRowStretch(len(streams), 1)

    def _run(self, fn, *args):
        self.win._try(fn, *args, refresh=False)
