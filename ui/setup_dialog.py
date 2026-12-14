"""Linux の音声基盤の導入ダイアログ。おすすめを上に出し、サイズを見積もり、選んだものを pkexec で導入する。"""
from PySide6.QtCore import QProcess, QThread, Signal
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QRadioButton,
                               QButtonGroup, QVBoxLayout)

import linux_setup as ls
from tasks import keep_until_done
from i18n import t


class _SizeWorker(QThread):
    done = Signal(str, object)

    def __init__(self, jobs):
        super().__init__()
        self.jobs = jobs

    def run(self):
        for key, family, packages in self.jobs:
            self.done.emit(key, ls.estimate_sizes(family, packages))


class SetupDialog(QDialog):
    installed = Signal()

    def __init__(self, parent, family, running):
        super().__init__(parent)
        self.setWindowTitle(t("setup_title"))
        self.resize(640, 480)
        self.family = family
        self.recommended, reason = ls.recommend(running)
        self.proc = None
        self.radios = {}
        self.size_labels = {}

        root = QVBoxLayout(self)
        root.addWidget(QLabel(t("setup_reason", reason=reason)))
        if family is None:
            root.addWidget(QLabel(t("setup_unknown_distro")))

        self.group = QButtonGroup(self)
        for opt in ls.ordered_options(self.recommended):
            title = opt.title + (f"  ★ {t('setup_recommended')}" if opt.key == self.recommended else "")
            radio = QRadioButton(title)
            self.group.addButton(radio)
            self.radios[opt.key] = radio
            root.addWidget(radio)
            detail = QLabel(opt.description)
            detail.setWordWrap(True)
            detail.setContentsMargins(22, 0, 0, 0)
            root.addWidget(detail)
            size = QLabel(t("setup_checking") if family else "")
            size.setContentsMargins(22, 0, 0, 8)
            self.size_labels[opt.key] = size
            root.addWidget(size)
            if family:
                packages = ", ".join(opt.packages[family])
                pk = QLabel(packages)
                pk.setStyleSheet("color: gray;")
                pk.setWordWrap(True)
                pk.setContentsMargins(22, 0, 0, 8)
                root.addWidget(pk)
        self.radios[self.recommended].setChecked(True)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        root.addWidget(self.log, 1)

        buttons = QHBoxLayout()
        self.btn_install = QPushButton(t("setup_install"))
        self.btn_install.clicked.connect(self._install)
        self.btn_install.setEnabled(family is not None)
        btn_close = QPushButton("OK")
        btn_close.clicked.connect(self.reject)  # 導入中は閉じられない（reject 側で止める）
        buttons.addStretch()
        buttons.addWidget(self.btn_install)
        buttons.addWidget(btn_close)
        root.addLayout(buttons)

        if family:
            jobs = [(opt.key, family, opt.packages[family]) for opt in ls.SETUP_OPTIONS]
            self.worker = _SizeWorker(jobs)
            self.worker.done.connect(self._on_size)
            self.worker.start()

    def _on_size(self, key, sizes):
        if getattr(self, "_closed", False):
            return
        label = self.size_labels.get(key)
        if label is None:
            return
        if not sizes or sizes == (None, None):
            label.setText(t("size_unknown"))
            return
        download, installed = sizes
        label.setText(t("setup_size", dl=ls.format_bytes(download), inst=ls.format_bytes(installed)))

    def _selected(self):
        return next(o for o in ls.SETUP_OPTIONS if self.radios[o.key].isChecked())

    def _install(self):
        opt = self._selected()
        shell = ls.install_shell(self.family, opt.packages[self.family])
        argv = ls.elevated_argv(shell)
        if argv is None:
            self.log.appendPlainText(t("setup_no_pkexec") + "\n\n" + shell)
            return
        self.log.clear()
        self._set_busy(True)
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.finished.connect(self._finished)
        self.proc.start(argv[0], argv[1:])

    def _read(self):
        text = bytes(self.proc.readAllStandardOutput()).decode("utf-8", errors="replace").rstrip()
        if text:
            self.log.appendPlainText(text)

    def _finished(self, code, _status):
        self._set_busy(False)
        if code == 0:
            self.log.appendPlainText(t("setup_done"))
            self.installed.emit()
        else:
            self.log.appendPlainText(t("setup_failed", code=code))

    def reject(self):
        if self.proc is not None and self.proc.state() != QProcess.ProcessState.NotRunning:
            return  # 導入の途中で閉じると中途半端になるため、終わるまで閉じさせない
        self._stop_worker()
        super().reject()

    def done(self, result):
        self._stop_worker()
        super().done(result)

    def _stop_worker(self):
        # 計算が終わるまで待つと画面が固まるので、動いているスレッドは後始末の一覧に預ける。
        # 結果の受け取りは先に切る（閉じた後に、消えたラベルへ書き込まないように）
        self._closed = True  # 以後の結果は受け取らない（画面の部品はもう無いかもしれないため）
        worker = getattr(self, "worker", None)
        if worker is not None:
            keep_until_done(worker)

    def _set_busy(self, busy):
        self.btn_install.setEnabled(not busy and self.family is not None)
        for r in self.radios.values():
            r.setEnabled(not busy)
