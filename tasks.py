"""時間のかかる処理を別スレッドで行う補助。
run_busy は、処理中も画面の描画を続けながら結果を待つ（例外はそのまま投げ直す）。"""
from PySide6.QtCore import QEventLoop, QThread, Qt
from PySide6.QtWidgets import QProgressDialog

_orphans = []  # 画面を閉じた後も動いているスレッドを、破棄されないように持っておく


class Task(QThread):
    def __init__(self, fn, *args):
        super().__init__()
        self.fn = fn
        self.args = args
        self.value = None
        self.error = None

    def run(self):
        try:
            self.value = self.fn(*self.args)
        except Exception as e:  # スレッド内の例外は呼び出し側で受け取る
            self.error = e


def run_busy(parent, text, fn, *args):
    dlg = QProgressDialog(text, None, 0, 0, parent)
    dlg.setWindowModality(Qt.WindowModality.ApplicationModal)
    dlg.setMinimumDuration(0)
    dlg.setCancelButton(None)
    task = Task(fn, *args)
    loop = QEventLoop()
    task.finished.connect(loop.quit)
    dlg.show()
    task.start()
    loop.exec()
    dlg.close()
    if task.error is not None:
        raise task.error
    return task.value


def keep_until_done(thread: QThread):
    """画面を閉じても、動いているスレッドは後で安全に終わらせる。"""
    if thread.isRunning():
        _orphans.append(thread)
