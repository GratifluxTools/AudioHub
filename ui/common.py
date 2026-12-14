"""画面で共通に使う小さな部品。"""
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QScrollArea, QSlider, QWidget

from i18n import t


def err_text(exc) -> str:
    """例外を表示用の文言にする。理由コードは i18n の err_* に対応させる。"""
    key = f"err_{exc}"
    text = t(key)
    return str(exc) if text == key else text


def clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


def scroll_wrap(widget: QWidget) -> QScrollArea:
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(widget)
    return scroll


def slider(lo: int, hi: int, value: int, on_change=None, vertical=False, live=False) -> QSlider:
    s = QSlider(Qt.Orientation.Vertical if vertical else Qt.Orientation.Horizontal)
    s.setRange(lo, hi)
    s.setValue(value)
    s.setTracking(live)  # False のときは、つまみを離した時だけ反映する
    if on_change is not None:
        s.valueChanged.connect(on_change)
    return s


def debounced(fn, ms: int = 80, parent=None):
    """短い間に何度呼ばれても、最後の値で一回だけ fn を呼ぶ（スライダーの連打でコマンドを乱発しない）。
    parent を渡すと、そのウィジェットが破棄された時にタイマーも止まる。"""
    timer = QTimer(parent)
    timer.setSingleShot(True)
    timer.setInterval(ms)
    state = {}

    def fire():
        fn(*state.get("args", ()))

    timer.timeout.connect(fire)

    def call(*args):
        state["args"] = args
        timer.start()

    call.timer = timer  # 呼び出し側が持っている間は、タイマーを消されないように
    return call
