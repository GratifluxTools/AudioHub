"""ホットキーの書式チェック（画面に依存しない。テストからも使える）。
- 修飾キー（ctrl / alt / shift / cmd）を1つ以上付ける。ただし F1〜F12 は単独でもよい。
- 例: <ctrl>+<alt>+1 / <shift>+a / <f5> / <ctrl>+<f5>（pynput の書式）"""
import re

HOTKEY_RE = re.compile(r"^(?:<f\d{1,2}>|(?:<(?:ctrl|alt|shift|cmd)>\+)+(?:<f\d{1,2}>|<[a-z]+>|[a-z0-9]))$")


def valid_hotkey(combo: str) -> bool:
    return bool(HOTKEY_RE.match(combo.strip().lower()))
