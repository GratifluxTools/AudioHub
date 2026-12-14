"""グローバルホットキー。pynput が使える環境でだけ有効になる（無ければ設定画面で案内する）。
pynput は別スレッドで動くため、結果は Qt のシグナルで画面のスレッドへ渡す。"""
from PySide6.QtCore import QObject, Signal


class HotkeyManager(QObject):
    triggered = Signal(str, object)  # (アクション, 引数)

    def __init__(self):
        super().__init__()
        self._listener = None

    @staticmethod
    def available() -> bool:
        try:
            from importlib.util import find_spec
            if find_spec("pynput") is None:
                return False
            import pynput
            return pynput is not None
        except Exception:  # Linux の Wayland などでは import 時に失敗することがある
            return False

    def start(self, bindings: dict) -> list:
        """bindings: {"<ctrl>+<alt>+1": {"action": "apply_set", "arg": 3}, ...}
        書式の誤ったものは登録せず、その一覧を返す（有効なものだけ動かす）。"""
        from hotkey_syntax import valid_hotkey
        self.stop()
        invalid = [c for c in bindings if not valid_hotkey(c)]
        valid = {c: b for c, b in bindings.items() if c not in invalid}
        if not valid:
            return invalid
        from pynput import keyboard

        def make(action, arg):
            return lambda: self.triggered.emit(action, arg)

        mapping = {combo: make(b["action"], b.get("arg")) for combo, b in valid.items()}
        self._listener = keyboard.GlobalHotKeys(mapping)
        self._listener.start()
        return invalid

    def stop(self) -> None:
        if self._listener is not None:
            self._listener.stop()
            self._listener = None
