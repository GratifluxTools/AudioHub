"""ホットキーの書式チェック（画面に依存しない。テストからも使える）。
例: <ctrl>+<alt>+1 / <shift>+a / <f5>（pynput の書式）"""
import re

HOTKEY_RE = re.compile(r"^((<(ctrl|alt|shift|cmd)>)\+)*(<f\d{1,2}>|<[a-z]+>|[a-z0-9])$")


def valid_hotkey(combo: str) -> bool:
    return bool(HOTKEY_RE.match(combo.strip().lower()))
