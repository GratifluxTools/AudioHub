"""ホットキーの書式（画面に依存しない。テストからも使える）。
- 修飾キー（ctrl / alt / shift / cmd）を1つ以上付ける。ただし F1〜F12 は単独でもよい。
- 例: <ctrl>+<alt>+1 / <shift>+a / <f5> / <ctrl>+<f5>（pynput の書式）
- Qt の表記（Ctrl+Alt+1 / F5）からの変換も行う（キー入力欄の値を使うため）。"""
import re

HOTKEY_RE = re.compile(r"^(?:<f(?:[1-9]|1[0-2])>|(?:<(?:ctrl|alt|shift|cmd)>\+)+"
                       r"(?:<f(?:[1-9]|1[0-2])>|<[a-z]+>|[a-z0-9]))$")
QT_MODIFIERS = {"ctrl": "<ctrl>", "alt": "<alt>", "shift": "<shift>", "meta": "<cmd>"}


def valid_hotkey(combo: str) -> bool:
    return bool(HOTKEY_RE.match(combo.strip().lower()))


def qt_sequence_to_pynput(text: str) -> str:
    """Qt の表記（例: "Ctrl+Alt+1", "F5"）を pynput の表記に変える。変換できなければ空文字。"""
    parts = [p.strip() for p in (text or "").split("+") if p.strip()]
    if not parts:
        return ""
    out = []
    for part in parts[:-1]:
        mod = QT_MODIFIERS.get(part.lower())
        if mod is None:
            return ""
        out.append(mod)
    key = parts[-1].lower()
    if re.fullmatch(r"f\d{1,2}", key):
        key = f"<{key}>"
    out.append(key)
    result = "+".join(out)
    return result if valid_hotkey(result) else ""
