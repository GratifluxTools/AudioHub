"""設定ファイル（config.json）とデータフォルダの場所を扱う。"""
import json
import os
import sys
from dataclasses import asdict, dataclass, field, fields

APP_DIR_NAME = "AudioHub"


def resource_path(*parts: str) -> str:
    """同梱ファイル（assets など）のパス。PyInstaller で固めた場合も見つかるようにする。"""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, *parts)


def data_dir() -> str:
    """設定と索引（SQLite）を置くフォルダ。環境変数 AUDIOHUB_DATA_DIR で上書きできる。"""
    base = os.environ.get("AUDIOHUB_DATA_DIR")
    if not base:
        if sys.platform == "win32":
            base = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), APP_DIR_NAME)
        else:
            base = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "audiohub")
    os.makedirs(base, exist_ok=True)
    return base


@dataclass
class Config:
    language: str = "ja"          # ja / en（反映は再起動後）
    theme: str = "system"         # system / light / dark
    close_to_tray: bool = True
    restore_on_start: bool = True
    hotkeys: dict = field(default_factory=dict)  # {"<ctrl>+<alt>+1": {"action": ..., "arg": ...}}

    @classmethod
    def load(cls, path: str) -> "Config":
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return cls()
        if not isinstance(data, dict):
            return cls()
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in names})

    def save(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(asdict(self), fh, ensure_ascii=False, indent=2)
