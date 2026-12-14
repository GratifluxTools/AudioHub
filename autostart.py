"""OS 起動時の自動起動。Linux は ~/.config/autostart、Windows はレジストリの Run キーを使う。"""
import os
import sys

APP = "AudioHub"
WIN_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    main = os.path.join(os.path.dirname(os.path.abspath(__file__)), "main.py")
    return f'"{sys.executable}" "{main}"'


def _desktop_path() -> str:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "autostart", "audiohub.desktop")


def is_enabled() -> bool:
    if sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, WIN_RUN_KEY) as key:
                winreg.QueryValueEx(key, APP)
            return True
        except OSError:
            return False
    return os.path.exists(_desktop_path())


def set_enabled(on: bool) -> None:
    if sys.platform == "win32":
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, WIN_RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if on:
                winreg.SetValueEx(key, APP, 0, winreg.REG_SZ, _command())
            else:
                try:
                    winreg.DeleteValue(key, APP)
                except OSError:
                    pass
        return
    path = _desktop_path()
    if on:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(f"[Desktop Entry]\nType=Application\nName={APP}\nExec={_command()}\n"
                     "X-GNOME-Autostart-enabled=true\n")
    elif os.path.exists(path):
        os.remove(path)
